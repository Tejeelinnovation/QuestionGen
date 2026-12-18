"""
Views for the users app.

Endpoints
---------
POST   /api/auth/login/                     → LoginView
POST   /api/auth/logout/                    → LogoutView
GET    /api/auth/me/                        → MeView
GET    /api/users/                          → UserViewSet.list
POST   /api/users/                          → UserViewSet.create
PATCH  /api/users/{id}/                     → UserViewSet.partial_update
POST   /api/users/{id}/permissions/         → UserViewSet.grant_permission
DELETE /api/users/{id}/permissions/{cap}/   → UserViewSet.revoke_permission
"""

from __future__ import annotations

import logging
from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from core.audit import log_action
from core.pagination import StandardPageNumberPagination
from core.throttles import AuthRateThrottle

logger = logging.getLogger(__name__)
from schools.models import ClassSection
from .demo_service import consume_demo_ticket, generate_demo_ticket
from .models import Capability, CapabilityName, TierProgressionLog, User, UserCapability
from .permissions import (
    HasCapability,
    IsWithinCreatedByScope,
    IsWithinSchoolScope,
    ScopedUserQuerysetMixin,
)
from .serializers import (
    BulkTierUpdateSerializer,
    CapabilityGrantSerializer,
    ChangePasswordSerializer,
    CreateUserSerializer,
    LoginSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    TierProgressionLogSerializer,
    UpdateUserSerializer,
    UserSerializer,
)
from .tiers import list_proficiency_tiers


# ---------------------------------------------------------------------------
# Auth views
# ---------------------------------------------------------------------------

class LoginView(APIView):
    """
    POST /api/auth/login/

    Body: { "username": "...", "password": "..." }
    Response: { "access": "...", "refresh": "..." }
    """

    permission_classes = []  # Public endpoint
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data["user"]
        refresh = RefreshToken.for_user(user)

        log_action(user, "user.login", user, metadata={"username": user.username})

        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            },
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    """
    POST /api/auth/logout/

    Blacklists the provided refresh token (requires token_blacklist app).
    Body: { "refresh": "<refresh_token>" }
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh")
        if not refresh_token:
            return Response(
                {"detail": "refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            token = RefreshToken(refresh_token)
            token.blacklist()
        except TokenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        log_action(request.user, "user.logout", request.user)
        return Response({"detail": "Successfully logged out."}, status=status.HTTP_200_OK)


class MeView(APIView):
    """
    GET   /api/auth/me/  → Returns user profile and capabilities.
    PATCH /api/auth/me/  → Self-update user profile (restricts sensitive fields).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = UserSerializer(request.user, context={"request": request})
        return Response(serializer.data)

    def patch(self, request):
        user = request.user
        restricted_fields = {
            "gr_number",
            "class_section",
            "roll_number",
            "proficiency_tier",
            "email",
            "mobile_number",
            "role",
            "school",
            "capabilities",
            "is_superuser",
            "is_staff",
            "is_active",
        }

        # Check if user tried to alter locked administrative fields
        attempted_restricted = [f for f in restricted_fields if f in request.data]
        if not user.is_superuser and attempted_restricted:
            return Response(
                {
                    "detail": f"Editing locked administrative fields ({', '.join(attempted_restricted)}) is not permitted. Please contact your school administrator.",
                    "restricted_fields": attempted_restricted,
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        allowed_fields = {"first_name", "last_name"}
        if user.role in ["TEACHER", "HOD", "Teacher"]:
            allowed_fields.add("primary_subject")

        updated_keys = []
        for key, value in request.data.items():
            if key in allowed_fields:
                setattr(user, key, value)
                updated_keys.append(key)

        user.save()

        # Allow School Admin to update their School's Education Board and Default Curriculum
        is_school_admin = (
            user.role in ["School Admin", "school_admin"]
            or user.role_label == "School Admin"
            or (hasattr(user, "school") and user.school and user.has_capability("VIEW_SCHOOL_WIDE_CONTROLS"))
        )
        if (is_school_admin or user.is_superuser) and user.school:
            updated_school = False
            current_config = dict(user.school.config or {})
            if "school_board" in request.data or "board" in request.data:
                new_board = request.data.get("school_board", request.data.get("board", ""))
                current_config["board"] = (new_board or "").strip()
                updated_school = True
                updated_keys.append("school_board")
            if "school_curriculum" in request.data or "curriculum" in request.data:
                new_curriculum = request.data.get("school_curriculum", request.data.get("curriculum", ""))
                current_config["curriculum"] = (new_curriculum or "").strip()
                updated_school = True
                updated_keys.append("school_curriculum")
            if "school_institution_type" in request.data or "institution_type" in request.data:
                raw_inst = str(
                    request.data.get("school_institution_type", request.data.get("institution_type", ""))
                ).strip().upper()
                if raw_inst in {"SCHOOL", "COLLEGE", "COACHING", "HYBRID"}:
                    user.school.institution_type = raw_inst
                    user.school.save(update_fields=["institution_type"])
                    updated_keys.append("school_institution_type")
            if updated_school:
                user.school.config = current_config
                user.school.save(update_fields=["config"])
                log_action(
                    user,
                    "school.config_updated",
                    user.school,
                    metadata={"board": current_config.get("board"), "curriculum": current_config.get("curriculum")},
                )

        log_action(user, "user.profile_updated", user, metadata={"updated_fields": updated_keys})
        serializer = UserSerializer(user, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class ChangePasswordView(APIView):
    """
    POST /api/auth/change-password/

    Allows authenticated user to change their account password.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        if not user.check_password(serializer.validated_data["current_password"]):
            return Response(
                {
                    "current_password": "The current password entered is incorrect.",
                    "detail": "The current password entered is incorrect.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(serializer.validated_data["new_password"])
        user.save()
        log_action(user, "user.password_changed", user)

        return Response(
            {"detail": "Your password has been changed successfully."},
            status=status.HTTP_200_OK,
        )


def dispatch_system_email(subject: str, message: str, recipient_email: str) -> bool:
    """
    Sends email via the Vercel HTTPS Bridge to bypass cloud SMTP restrictions (like Render's
    firewall on ports 25, 465, 587), falling back to standard Django send_mail.
    """
    import json
    import urllib.request
    import urllib.error

    email_user = getattr(settings, "EMAIL_HOST_USER", "")
    email_pass = getattr(settings, "EMAIL_HOST_PASSWORD", "")
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", email_user)

    # In test environments (or when in-memory locmem backend is active), use Django's send_mail directly
    email_backend = getattr(settings, "EMAIL_BACKEND", "")
    if "locmem" in email_backend or getattr(settings, "TESTING", False):
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=from_email,
                recipient_list=[recipient_email],
                fail_silently=False,
            )
            return True
        except Exception as exc:
            logger.error("Failed test send_mail for %s: %s", recipient_email, exc)
            return False

    frontend_url = getattr(settings, "FRONTEND_URL", "").rstrip("/")
    bridge_candidates = []
    if frontend_url and "localhost" not in frontend_url:
        bridge_candidates.append(f"{frontend_url}/api/send-email")
    if "https://question-gen-alpha.vercel.app/api/send-email" not in bridge_candidates:
        bridge_candidates.append("https://question-gen-alpha.vercel.app/api/send-email")

    for bridge_url in bridge_candidates:
        try:
            payload = json.dumps({
                "to": recipient_email,
                "subject": subject,
                "message": message,
                "user": email_user,
                "pass": email_pass,
            }).encode("utf-8")

            req = urllib.request.Request(
                bridge_url,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "Django-QuestionGen"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
                if resp.status == 200 and resp_data.get("success"):
                    logger.info("Email successfully sent via Vercel Bridge (%s) to %s", bridge_url, recipient_email)
                    return True
                else:
                    logger.warning("Vercel Bridge (%s) returned unexpected response: %s", bridge_url, resp_data)
        except Exception as bridge_err:
            logger.warning("Could not reach Vercel Bridge (%s): %s", bridge_url, bridge_err)

    # Fallback to local Django send_mail (works for local development or direct SMTP)
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=from_email,
            recipient_list=[recipient_email],
            fail_silently=False,
        )
        logger.info("Email successfully sent via Django send_mail fallback to %s", recipient_email)
        return True
    except Exception as exc:
        logger.error("Failed standard send_mail fallback for %s: %s", recipient_email, exc)
        return False


class PasswordResetRequestView(APIView):
    """
    POST /api/auth/password-reset/request/

    Generates signed, secure password reset token for account recovery and dispatches an email.
    """

    permission_classes = []
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        identifier = serializer.validated_data["identifier"].strip()

        # Detect whether the identifier is an email address or a username
        if "@" in identifier:
            user = User.objects.filter(email__iexact=identifier, is_active=True).first()
            if not user:
                return Response(
                    {"detail": "No active account found with this email address."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            user = User.objects.filter(username__iexact=identifier, is_active=True).first()
            if not user:
                return Response(
                    {"detail": "No active account found with this username."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # User found — generate token and send reset email
        token = default_token_generator.make_token(user)
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        # Determine frontend URL dynamically from the client's Origin/Referer header
        origin = request.headers.get("Origin") or request.headers.get("Referer")
        if origin and "http" in origin:
            from urllib.parse import urlparse
            parsed = urlparse(origin)
            frontend_url = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        else:
            frontend_url = getattr(settings, "FRONTEND_URL", "https://question-gen-alpha.vercel.app").rstrip("/")

        reset_url = f"{frontend_url}/reset-password?uid={uid}&token={token}"
        log_action(user, "user.password_reset_requested", user)

        subject = "Reset Your Password - Question Generation System"
        message = (
            f"Hello {user.get_full_name() or user.username},\n\n"
            "We received a request to reset the password for your account.\n\n"
            f"Click the link below to set a new password:\n{reset_url}\n\n"
            "If you did not request a password reset, please ignore this email. Your password will remain unchanged.\n"
            "This link is valid for 24 hours.\n\n"
            "Best regards,\nQuestion Generation System Team"
        )

        sent = dispatch_system_email(
            subject=subject,
            message=message,
            recipient_email=user.email,
        )
        if not sent:
            return Response(
                {"detail": "Failed to send the reset email. Please try again later."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {"detail": "Password reset instructions have been sent to your registered email address."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    """
    POST /api/auth/password-reset/confirm/

    Confirms password reset using cryptographic token.
    """

    permission_classes = []

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        uid_str = serializer.validated_data["uid"]
        token = serializer.validated_data["token"]
        new_password = serializer.validated_data["new_password"]

        try:
            user_id = force_str(urlsafe_base64_decode(uid_str))
            user = User.objects.get(pk=user_id, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return Response(
                {"detail": "Invalid or expired password reset link."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not default_token_generator.check_token(user, token):
            return Response(
                {"detail": "Invalid or expired password reset token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(new_password)
        user.save()
        log_action(user, "user.password_reset_confirmed", user)

        return Response(
            {"detail": "Your password has been reset successfully. You may now log in."},
            status=status.HTTP_200_OK,
        )


class DemoTicketGenerateView(APIView):
    """
    POST /api/auth/demo-ticket/
    Body: { "role": "teacher" | "student" | "school_admin" | "qbm" }

    Generates an ephemeral, single-use signed ticket for Super Admins
    to launch isolated demo personas in independent tabs without session collision.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        is_super_admin = (
            user.is_superuser
            or user.has_capability("CREATE_SCHOOL")
            or getattr(user, "role_label", None) == "Super Admin"
        )
        if not is_super_admin:
            return Response(
                {"detail": "Only Super Administrators can provision demo launch tickets."},
                status=status.HTTP_403_FORBIDDEN,
            )

        role = request.data.get("role", "teacher").lower().strip()
        if role not in ["teacher", "student", "school_admin", "qbm", "deo", "validator", "dual"]:
            return Response(
                {"detail": f"Unsupported demo persona '{role}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            ticket, username, target_url = generate_demo_ticket(role)
            log_action(user, "demo.ticket_generated", user, metadata={"role": role, "demo_user": username})
            return Response(
                {
                    "ticket": ticket,
                    "role": role,
                    "username": username,
                    "target_url": target_url,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as exc:
            logger.exception("Failed to generate demo session ticket: %s", exc)
            return Response(
                {"detail": f"Failed to generate demo session ticket: {str(exc)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class DemoTicketConsumeView(APIView):
    """
    POST /api/auth/demo-consume/
    Body: { "ticket": "<signed_ticket>" }

    Exchanges a valid signed demo ticket for fresh JWT tokens.
    Public endpoint, isolated from AuthRateThrottle to allow fluid presentations.
    """

    permission_classes = []

    def post(self, request):
        ticket = request.data.get("ticket")
        if not ticket:
            return Response(
                {"detail": "Demo ticket is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            demo_user, redirect_url = consume_demo_ticket(ticket)
            refresh = RefreshToken.for_user(demo_user)
            log_action(demo_user, "demo.session_launched", demo_user, metadata={"username": demo_user.username})
            return Response(
                {
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                    "redirect_url": redirect_url,
                },
                status=status.HTTP_200_OK,
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as exc:
            logger.exception("Error activating demo session: %s", exc)
            return Response(
                {"detail": f"Error activating demo session: {str(exc)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# ---------------------------------------------------------------------------
# User ViewSet
# ---------------------------------------------------------------------------

class UserViewSet(ScopedUserQuerysetMixin, viewsets.GenericViewSet):
    """
    Handles user listing, creation, partial update, and capability management.

    Scope enforcement is applied at queryset level (ScopedUserQuerysetMixin)
    and at object level (IsWithinSchoolScope / IsWithinCreatedByScope).
    """

    serializer_class = UserSerializer
    pagination_class = StandardPageNumberPagination

    def get_queryset(self):
        return self.get_scoped_queryset()

    def get_permissions(self):
        """
        Return appropriate permissions based on the current action.
        """
        if self.action in ("list", "stats"):
            return [IsAuthenticated()]

        if self.action == "create":
            # Permission class is dynamically selected in the create method
            # based on the requested profile, so we only require authentication here.
            return [IsAuthenticated()]

        if self.action == "retrieve":
            return [IsAuthenticated(), IsWithinSchoolScope()]

        if self.action == "partial_update":
            return [IsAuthenticated(), IsWithinSchoolScope(), IsWithinCreatedByScope()]

        if self.action in ("grant_permission", "revoke_permission"):
            return [IsAuthenticated()]

        return [IsAuthenticated()]

    # ------------------------------------------------------------------
    # list — GET /api/users/
    # ------------------------------------------------------------------

    def list(self, request):
        """Return users within the caller's scope with filtering, search, and pagination."""
        queryset = self.get_queryset()

        role = request.query_params.get("role")
        if role and role.upper() != "ALL":
            role_norm = role.strip().lower()
            if role_norm in ("super admin", "super_admin"):
                queryset = queryset.filter(
                    Q(role__in=["Super Admin", "super_admin"])
                    | Q(user_capabilities__capability__name=CapabilityName.CREATE_SCHOOL)
                )
            elif role_norm in ("school admin", "school_admin"):
                queryset = queryset.filter(
                    Q(role__in=["School Admin", "school_admin"])
                    | (
                        Q(user_capabilities__capability__name=CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
                        & Q(school__isnull=False)
                    )
                )
            elif role_norm in ("teacher",):
                queryset = queryset.filter(
                    Q(role__in=["Teacher", "teacher"])
                    | (
                        Q(user_capabilities__capability__name=CapabilityName.CREATE_STUDENT)
                        & Q(school__isnull=False)
                        & ~Q(user_capabilities__capability__name=CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
                    )
                )
            elif role_norm in ("student",):
                queryset = queryset.filter(
                    Q(role__in=["Student", "student"])
                    | Q(user_capabilities__capability__name=CapabilityName.ATTEMPT_TEST)
                )
            elif role_norm in ("deo", "data entry operator"):
                queryset = queryset.filter(
                    Q(role__in=["Data Entry Operator", "DEO & Validator", "deo"])
                    | Q(user_capabilities__capability__name=CapabilityName.DATA_ENTRY_OPERATOR)
                )
            elif role_norm in ("validator",):
                queryset = queryset.filter(
                    Q(role__in=["Validator", "DEO & Validator", "validator"])
                    | Q(user_capabilities__capability__name=CapabilityName.VALIDATOR)
                )

        search = request.query_params.get("search")
        if search and search.strip():
            s = search.strip()
            queryset = queryset.filter(
                Q(username__icontains=s)
                | Q(first_name__icontains=s)
                | Q(last_name__icontains=s)
                | Q(email__icontains=s)
                | Q(school__name__icontains=s)
            )

        queryset = queryset.distinct().order_by("-date_joined", "id")

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = UserSerializer(page, many=True, context={"request": request})
            return self.get_paginated_response(serializer.data)

        serializer = UserSerializer(queryset, many=True, context={"request": request})
        return Response(serializer.data)

    # ------------------------------------------------------------------
    # stats — GET /api/users/stats/
    # ------------------------------------------------------------------

    @action(detail=False, methods=["get"], url_path="stats")
    def stats(self, request):
        """Return user counts broken down by role within the caller's scope with short-lived cache."""
        user = request.user
        if user.school_id is None:
            cache_key = "user_stats_global"
        elif user.has_capability("VIEW_SCHOOL_WIDE_CONTROLS"):
            cache_key = f"user_stats_school_{user.school_id}"
        elif user.has_capability("CREATE_STUDENT"):
            cache_key = f"user_stats_teacher_{user.id}_{user.school_id}"
        else:
            cache_key = f"user_stats_user_{user.id}"

        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        queryset = self.get_scoped_queryset()
        users = list(queryset)
        counts = {
            "total": len(users),
            "super_admin": sum(1 for u in users if u.role_label == "Super Admin"),
            "school_admin": sum(1 for u in users if u.role_label == "School Admin"),
            "teacher": sum(1 for u in users if u.role_label == "Teacher"),
            "student": sum(1 for u in users if u.role_label == "Student"),
            "qbm": sum(1 for u in users if u.role_label == "Question Bank Manager"),
            "deo": sum(1 for u in users if u.role_label in ("Data Entry Operator", "DEO & Validator")),
            "validator": sum(1 for u in users if u.role_label in ("Validator", "DEO & Validator")),
        }
        cache.set(cache_key, counts, timeout=60)
        return Response(counts)

    # ------------------------------------------------------------------
    # create — POST /api/users/
    # ------------------------------------------------------------------

    # Mapping: requested profile → required capability the CALLER must have
    _PROFILE_TO_REQUIRED_CAP = {
        "school_admin": CapabilityName.CREATE_SCHOOL_ADMIN,
        "teacher": CapabilityName.CREATE_TEACHER,
        "student": CapabilityName.CREATE_STUDENT,
        "qbm": CapabilityName.CREATE_SCHOOL,
        "deo": CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS,
        "validator": CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS,
        "deo_validator": CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS,
    }

    def create(self, request):
        """
        Create a new user, enforcing capability gating.

        The caller must have the CREATE_* capability that matches the
        requested profile.  School Admins and Teachers are further
        constrained to create within their own school.
        """
        profile = request.data.get("profile")
        if profile == "school_admin":
            return Response(
                {
                    "detail": (
                        "School Admins cannot be created separately. "
                        "They must be created together when registering a School."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        required_cap = self._PROFILE_TO_REQUIRED_CAP.get(profile)

        if not required_cap:
            return Response(
                {"detail": f"Invalid or missing 'profile'. Choose from: {list(self._PROFILE_TO_REQUIRED_CAP)}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Super Admin cannot directly create teachers
        if profile == "teacher":
            if request.user.school_id is None or not request.user.has_capability(CapabilityName.CREATE_TEACHER):
                return Response(
                    {
                        "detail": "Super Admins cannot directly create teachers. Teacher creation belongs to the School / Coaching Class."
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Only Super Admins can create QBM accounts
        if profile == "qbm":
            if request.user.school_id is not None or not request.user.has_capability(CapabilityName.CREATE_SCHOOL):
                return Response(
                    {"detail": "Only Super Admins can provision Question Bank Manager accounts."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Capability gate — enforced server-side regardless of UI.
        is_super = request.user.is_superuser or (
            request.user.school_id is None and request.user.has_capability(CapabilityName.CREATE_SCHOOL)
        )
        if not is_super and not request.user.has_capability(required_cap):
            return Response(
                {"detail": f"You do not have the '{required_cap}' capability required to create this user type."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # School scope gate: non-Super-Admins can only create users in their own school.
        payload = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
        if request.user.school_id is not None:
            incoming_school = payload.get("school")
            if str(incoming_school) != str(request.user.school_id):
                return Response(
                    {"detail": "You can only create users within your own school."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Class-Teacher enrollment gate: a Teacher (without VIEW_SCHOOL_WIDE_CONTROLS)
        # can only enroll students into a ClassSection where they are the Class Teacher.
        if (
            profile == "student"
            and not is_super
            and request.user.school_id is not None
            and not request.user.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
        ):
            managed_ids = list(
                ClassSection.objects.filter(
                    school_id=request.user.school_id,
                    class_teacher=request.user,
                ).values_list("id", flat=True)
            )
            if not managed_ids:
                return Response(
                    {"detail": "Only a Class Teacher or School Admin can enroll students."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            raw_cls = payload.get("class_section")
            if raw_cls in (None, ""):
                if len(managed_ids) == 1:
                    payload["class_section"] = managed_ids[0]
                else:
                    return Response(
                        {"class_section": "Please select one of your assigned classes."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                try:
                    cls_id = int(raw_cls)
                except (TypeError, ValueError):
                    return Response(
                        {"class_section": "Invalid class section identifier."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if cls_id not in managed_ids:
                    return Response(
                        {"detail": "As a Class Teacher, you can only enroll students into your own assigned class."},
                        status=status.HTTP_403_FORBIDDEN,
                    )

        serializer = CreateUserSerializer(data=payload, context={"request": request})
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            user = serializer.save(created_by=request.user)
            log_action(
                request.user,
                "user.created",
                user,
                metadata={
                    "username": user.username,
                    "profile": profile,
                    "school_id": user.school_id,
                },
            )

        return Response(
            UserSerializer(user, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    # ------------------------------------------------------------------
    # retrieve — GET /api/users/{id}/
    # ------------------------------------------------------------------

    def retrieve(self, request, pk=None):
        """Retrieve a scoped user profile (read-only within school scope)."""
        user = self._get_scoped_user(request, pk)
        if isinstance(user, Response):
            return user
        perm = IsWithinSchoolScope()
        if not perm.has_object_permission(request, self, user):
            return Response({"detail": perm.message}, status=status.HTTP_403_FORBIDDEN)
        return Response(UserSerializer(user, context={"request": request}).data)

    # ------------------------------------------------------------------
    # partial_update — PATCH /api/users/{id}/
    # ------------------------------------------------------------------

    def partial_update(self, request, pk=None):
        """Update safe fields (email, name, is_active) on a scoped user."""
        user = self.get_queryset().filter(pk=pk).first()
        if user is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        # Object-level scope checks.
        for perm in [IsWithinSchoolScope(), IsWithinCreatedByScope()]:
            if not perm.has_object_permission(request, self, user):
                return Response({"detail": perm.message}, status=status.HTTP_403_FORBIDDEN)

        # Teachers cannot move a student out of their assigned class.
        is_school_wide = (
            request.user.is_superuser
            or request.user.school_id is None
            or request.user.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
        )
        if not is_school_wide and "class_section" in request.data and user.role == "Student":
            managed_ids = list(
                ClassSection.objects.filter(
                    school_id=request.user.school_id,
                    class_teacher=request.user,
                ).values_list("id", flat=True)
            )
            raw_cls = request.data.get("class_section")
            try:
                target_cls_id = int(raw_cls) if raw_cls not in (None, "") else None
            except (TypeError, ValueError):
                target_cls_id = -1
            if target_cls_id is None or target_cls_id not in managed_ids:
                return Response(
                    {"detail": "As a Class Teacher, you cannot move a student outside your assigned class."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        serializer = UpdateUserSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        old_tier = int(user.proficiency_tier or 1)
        validated = dict(serializer.validated_data)
        requested_tier = validated.pop("proficiency_tier", None)

        for attr, value in validated.items():
            setattr(user, attr, value)
        user.save()

        if requested_tier is not None and int(requested_tier) != old_tier:
            from attempts.progression import record_manual_tier_change

            record_manual_tier_change(
                student=user,
                new_tier=int(requested_tier),
                changed_by=request.user,
            )

        log_action(
            request.user,
            "user.updated",
            user,
            metadata={"changed_fields": list(serializer.validated_data.keys())},
        )
        user.refresh_from_db()
        return Response(UserSerializer(user, context={"request": request}).data)

    # ------------------------------------------------------------------
    # tiers — GET /api/users/tiers/
    # ------------------------------------------------------------------

    @action(detail=False, methods=["get"], url_path="tiers")
    def tiers(self, request):
        """Return ordered 1..10 proficiency tier definitions."""
        return Response({"tiers": list_proficiency_tiers()}, status=status.HTTP_200_OK)

    # ------------------------------------------------------------------
    # bulk_tier — POST /api/users/bulk-tier/
    # ------------------------------------------------------------------

    @action(detail=False, methods=["post"], url_path="bulk-tier")
    def bulk_tier(self, request):
        """
        Assign a proficiency tier (1..10) to multiple scoped students at once.
        Accessible only to users with CREATE_STUDENT, CREATE_SCHOOL_ADMIN, CREATE_SCHOOL,
        or VIEW_SCHOOL_WIDE_CONTROLS capability.
        """
        caller = request.user
        allowed = (
            caller.is_superuser
            or caller.has_capability(CapabilityName.CREATE_SCHOOL)
            or caller.has_capability(CapabilityName.CREATE_SCHOOL_ADMIN)
            or caller.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
            or caller.has_capability(CapabilityName.CREATE_STUDENT)
        )
        if not allowed:
            return Response(
                {"detail": "You do not have permission to assign student proficiency tiers."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = BulkTierUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student_ids = list(dict.fromkeys(serializer.validated_data["student_ids"]))
        new_tier = serializer.validated_data["proficiency_tier"]

        scoped_qs = self.get_queryset().filter(pk__in=student_ids)
        targets = list(scoped_qs)
        if len(targets) != len(student_ids):
            return Response(
                {"detail": "One or more students are outside your scope or do not exist."},
                status=status.HTTP_404_NOT_FOUND,
            )

        for target in targets:
            for perm in [IsWithinSchoolScope(), IsWithinCreatedByScope()]:
                if not perm.has_object_permission(request, self, target):
                    return Response({"detail": perm.message}, status=status.HTTP_403_FORBIDDEN)
            if target.role_label != "Student":
                return Response(
                    {"detail": f"User '@{target.username}' is not a Student."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        from django.db import transaction
        from attempts.progression import record_manual_tier_change

        with transaction.atomic():
            for t in targets:
                record_manual_tier_change(
                    student=t,
                    new_tier=new_tier,
                    changed_by=caller,
                    reason=f"Class/group tier updated by {caller.username}.",
                )

        log_action(
            caller,
            "user.bulk_tier_updated",
            caller.school or targets[0],
            metadata={
                "student_ids": [t.pk for t in targets],
                "proficiency_tier": new_tier,
                "count": len(targets),
            },
        )
        updated_qs = self.get_queryset().filter(pk__in=[t.pk for t in targets])
        return Response(
            {
                "updated_count": len(targets),
                "proficiency_tier": new_tier,
                "users": UserSerializer(updated_qs, many=True, context={"request": request}).data,
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------------------
    # toggle_tier_lock — POST /api/users/{id}/toggle-tier-lock/
    # ------------------------------------------------------------------

    @action(detail=True, methods=["post"], url_path="toggle-tier-lock")
    def toggle_tier_lock(self, request, pk=None):
        """
        Pause or resume automated tier progression for a scoped student.
        Optional body: {"tier_locked": true|false}. Defaults to toggling current state.
        """
        caller = request.user
        allowed = (
            caller.is_superuser
            or caller.has_capability(CapabilityName.CREATE_SCHOOL)
            or caller.has_capability(CapabilityName.CREATE_SCHOOL_ADMIN)
            or caller.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
            or caller.has_capability(CapabilityName.CREATE_STUDENT)
        )
        if not allowed:
            return Response(
                {"detail": "You do not have permission to lock or unlock student progression."},
                status=status.HTTP_403_FORBIDDEN,
            )

        target = self._get_scoped_user(request, pk)
        if isinstance(target, Response):
            return target
        for perm in [IsWithinSchoolScope(), IsWithinCreatedByScope()]:
            if not perm.has_object_permission(request, self, target):
                return Response({"detail": perm.message}, status=status.HTTP_403_FORBIDDEN)

        if target.role_label != "Student":
            return Response(
                {"detail": f"User '@{target.username}' is not a Student."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_lock = request.data.get("tier_locked") if isinstance(request.data, dict) else None
        if raw_lock is None:
            new_lock = not bool(target.tier_locked)
        else:
            new_lock = bool(raw_lock)

        target.tier_locked = new_lock
        target.save(update_fields=["tier_locked"])
        log_action(
            caller,
            "user.tier_lock_toggled",
            target,
            metadata={"student_id": target.id, "tier_locked": new_lock},
        )
        return Response(UserSerializer(target, context={"request": request}).data, status=status.HTTP_200_OK)

    # ------------------------------------------------------------------
    # progression_history — GET /api/users/{id}/progression-history/
    # ------------------------------------------------------------------

    @action(detail=True, methods=["get"], url_path="progression-history")
    def progression_history(self, request, pk=None):
        """
        Return full automated/manual tier progression logs and recent evaluated attempts
        for a student. Accessible to the student themselves or scoped teachers/admins.
        """
        caller = request.user
        is_self = str(caller.id) == str(pk)
        if is_self:
            target = caller
        else:
            target = self._get_scoped_user(request, pk)
            if isinstance(target, Response):
                return target
            perm = IsWithinSchoolScope()
            if not perm.has_object_permission(request, self, target):
                return Response({"detail": perm.message}, status=status.HTTP_403_FORBIDDEN)

        from attempts.models import Attempt, AttemptStatus
        from attempts.progression import compute_rolling_weighted_average

        logs = TierProgressionLog.objects.filter(student=target).select_related(
            "changed_by",
            "trigger_attempt__delivery__paper_version__paper",
        )[:25]

        recent_attempts = (
            Attempt.objects.filter(student=target, status=AttemptStatus.EVALUATED)
            .select_related("delivery__paper_version__paper")
            .order_by("-submitted_at", "-id")[:10]
        )
        attempts_payload = []
        for att in recent_attempts:
            max_s = float(att.max_score or 0)
            sc = float(att.score or 0)
            pct = round((sc / max_s) * 100.0, 1) if max_s > 0 else 0.0
            attempts_payload.append({
                "id": att.id,
                "paper_title": getattr(getattr(att.delivery.paper_version, "paper", None), "title", ""),
                "version_label": getattr(att.delivery.paper_version, "version_label", ""),
                "version_tier": getattr(att.delivery.paper_version, "proficiency_tier", None),
                "score": sc,
                "max_score": max_s,
                "percentage": pct,
                "warning_count": att.warning_count,
                "submitted_at": att.submitted_at.isoformat() if att.submitted_at else None,
                "progression_outcome": att.progression_outcome or {},
            })

        rolling_avg = compute_rolling_weighted_average(
            target,
            max_attempts=min(5, max(1, target.tier_exams_since_change or 1)),
        )

        return Response(
            {
                "student": UserSerializer(target, context={"request": request}).data,
                "rolling_average": rolling_avg,
                "logs": TierProgressionLogSerializer(logs, many=True).data,
                "recent_attempts": attempts_payload,
            },
            status=status.HTTP_200_OK,
        )

    # Role-based scope boundaries: maps each role to its strictly allowed capability set.
    ROLE_ALLOWED_CAPABILITIES = {
        "Super Admin": [cap.value for cap in CapabilityName if cap != CapabilityName.CREATE_TEACHER],
        "School Admin": [
            CapabilityName.CREATE_TEACHER,
            CapabilityName.CREATE_STUDENT,
            CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
        "Teacher": [
            CapabilityName.CREATE_STUDENT,
            CapabilityName.GENERATE_SELECT_QUESTIONS,
            CapabilityName.CREATE_PAPER,
            CapabilityName.ASSIGN_TEST,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
        "Data Entry Operator": [
            CapabilityName.DATA_ENTRY_OPERATOR,
            CapabilityName.GENERATE_SELECT_QUESTIONS,
            CapabilityName.VALIDATOR,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
        "Validator": [
            CapabilityName.VALIDATOR,
            CapabilityName.GENERATE_SELECT_QUESTIONS,
            CapabilityName.DATA_ENTRY_OPERATOR,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
        "DEO & Validator": [
            CapabilityName.DATA_ENTRY_OPERATOR,
            CapabilityName.VALIDATOR,
            CapabilityName.GENERATE_SELECT_QUESTIONS,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
        "Student": [
            CapabilityName.ATTEMPT_TEST,
            CapabilityName.VIEW_OWN_RESULT,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
        "Question Bank Manager": [
            CapabilityName.INGEST_GLOBAL_QUESTIONS,
            CapabilityName.GENERATE_SELECT_QUESTIONS,
            CapabilityName.UPLOAD_STUDY_MATERIAL,
        ],
    }

    def _check_permission_management_allowed(self, request_user, target_user) -> Response | None:
        """
        Enforce caller hierarchy for modifying capabilities:
        - Super Admin: can modify School Admin, Teacher, Student, DEO, Validator.
        - School Admin: can modify Teacher, Student, DEO, and Validator within their own school.
        - Teacher and Student: cannot modify permissions for anyone.
        """
        is_super_admin = (
            request_user.is_superuser
            or request_user.has_capability("CREATE_SCHOOL")
            or request_user.has_capability("CREATE_SCHOOL_ADMIN")
        )
        if is_super_admin:
            return None

        is_school_admin = (
            request_user.has_capability("VIEW_SCHOOL_WIDE_CONTROLS")
            and request_user.school_id is not None
        )
        if is_school_admin:
            if target_user.school_id != request_user.school_id:
                return Response(
                    {"detail": "You can only manage permissions for users in your own school."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if target_user.role_label not in (
                "Teacher",
                "Student",
                "Data Entry Operator",
                "Validator",
                "DEO & Validator",
            ):
                return Response(
                    {"detail": "School Admins can only manage permissions for faculty, staff, and students in their school."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return None

        return Response(
            {"detail": "You do not have permission to manage user capabilities."},
            status=status.HTTP_403_FORBIDDEN,
        )

    # ------------------------------------------------------------------
    # grant_permission — POST /api/users/{id}/permissions/
    # ------------------------------------------------------------------

    @action(detail=True, methods=["post"], url_path="permissions")
    def grant_permission(self, request, pk=None):
        """
        Grant a capability to a user, enforcing role scope boundaries:
        - Super Admin can grant to School Admin (3 caps), Teacher (6 caps), Student (2 caps), DEO/Validator.
        - School Admin can grant to Teacher, Student, DEO, Validator within their school.
        - Out-of-scope capabilities are strictly rejected with 400 Bad Request.
        """
        target_user = self._get_scoped_user(request, pk)
        if isinstance(target_user, Response):
            return target_user

        auth_error = self._check_permission_management_allowed(request.user, target_user)
        if auth_error is not None:
            return auth_error

        serializer = CapabilityGrantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        cap_name = serializer.validated_data["capability_name"]
        target_role = target_user.role_label
        allowed_caps = self.ROLE_ALLOWED_CAPABILITIES.get(target_role, [])

        if cap_name not in allowed_caps:
            return Response(
                {
                    "detail": (
                        f"Capability '{cap_name}' is out of scope for role '{target_role}'. "
                        f"Allowed capabilities for {target_role}: {allowed_caps}."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validation workflow capability gating:
        # Cannot grant DEO or Validator if organization does not have validation workflow enabled.
        if cap_name in (CapabilityName.DATA_ENTRY_OPERATOR, CapabilityName.VALIDATOR):
            if target_user.school and not getattr(target_user.school, "validation_workflow_enabled", False):
                return Response(
                    {
                        "detail": (
                            "Validation workflow is not enabled for this organization. "
                            "Super Admin must enable validation workflow for the School / Coaching Class first."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Question Bank capability gating:
        # Teacher cannot be granted GENERATE_SELECT_QUESTIONS if organization does not have it enabled.
        if cap_name == CapabilityName.GENERATE_SELECT_QUESTIONS and target_role == "Teacher":
            if not target_user.school or not getattr(target_user.school, "question_bank_enabled", False):
                return Response(
                    {
                        "detail": (
                            "Question Bank capability is not enabled for this organization. "
                            "Super Admin must enable Question Bank capability for the School / Coaching Class first."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        cap = Capability.objects.get(name=cap_name)

        uc, created = UserCapability.objects.get_or_create(
            user=target_user,
            capability=cap,
            defaults={"granted_by": request.user},
        )

        if created:
            log_action(
                request.user,
                "capability.granted",
                target_user,
                metadata={"capability": cap_name, "target_user_id": target_user.pk},
            )
            return Response(
                {"detail": f"'{cap_name}' granted to {target_user.username}."},
                status=status.HTTP_201_CREATED,
            )

        return Response(
            {"detail": f"'{cap_name}' was already granted to {target_user.username}."},
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------------------
    # revoke_permission — DELETE /api/users/{id}/permissions/{capability}/
    # ------------------------------------------------------------------

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"permissions/(?P<capability>[A-Z_]+)",
    )
    def revoke_permission(self, request, pk=None, capability=None):
        """
        Revoke a capability from a user, enforcing role scope boundaries.
        """
        target_user = self._get_scoped_user(request, pk)
        if isinstance(target_user, Response):
            return target_user

        auth_error = self._check_permission_management_allowed(request.user, target_user)
        if auth_error is not None:
            return auth_error

        target_role = target_user.role_label
        allowed_caps = self.ROLE_ALLOWED_CAPABILITIES.get(target_role, [])

        if capability not in allowed_caps:
            return Response(
                {
                    "detail": (
                        f"Capability '{capability}' is out of scope for role '{target_role}'. "
                        f"Allowed capabilities for {target_role}: {allowed_caps}."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        deleted_count, _ = UserCapability.objects.filter(
            user=target_user,
            capability__name=capability,
        ).delete()

        if deleted_count == 0:
            return Response(
                {"detail": f"'{capability}' was not granted to {target_user.username}."},
                status=status.HTTP_404_NOT_FOUND,
            )

        log_action(
            request.user,
            "capability.revoked",
            target_user,
            metadata={"capability": capability, "target_user_id": target_user.pk},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_scoped_user(self, request, pk) -> "User | Response":
        """Retrieve a User from within the caller's scope or return 404."""
        user = self.get_queryset().filter(pk=pk).first()
        if user is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return user


# ---------------------------------------------------------------------------
# Cache Invalidation Signals for User Statistics
# ---------------------------------------------------------------------------

def invalidate_user_stats(user: User):
    cache.delete("user_stats_global")
    if getattr(user, "school_id", None):
        cache.delete(f"user_stats_school_{user.school_id}")
    if getattr(user, "created_by_id", None):
        cache.delete(f"user_stats_teacher_{user.created_by_id}_{user.school_id}")
    if getattr(user, "id", None):
        cache.delete(f"user_stats_user_{user.id}")


@receiver([post_save, post_delete], sender=User)
def _on_user_saved_or_deleted(sender, instance, **kwargs):
    invalidate_user_stats(instance)


@receiver([post_save, post_delete], sender=UserCapability)
def _on_capability_saved_or_deleted(sender, instance, **kwargs):
    if getattr(instance, "user_id", None):
        try:
            invalidate_user_stats(instance.user)
        except Exception:
            cache.delete("user_stats_global")

