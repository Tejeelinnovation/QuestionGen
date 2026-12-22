"""
Serializers and API views for per-subject student tiers and approval-based
tier upgrade / downgrade review / higher-tier challenge requests.
"""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from attempts.models import Attempt, AttemptStatus
from attempts.progression import (
    apply_tier_request_decision,
    record_manual_tier_change,
)
from core.audit import log_action
from core.models import NotificationCategory
from core.notifications import notify_user
from papers.models import Delivery, DeliveryMode, DeliveryStatus, PaperVersion, VersionStatus
from users.models import (
    CapabilityName,
    StudentSubjectTier,
    TierChangeDirection,
    TierRequest,
    TierRequestStatus,
    TierRequestType,
    User,
)
from schools.models import ClassSubjectTeacher
from users.tier_routing import (
    extract_paper_single_subject,
    get_or_create_student_subject_tier,
    normalize_subject_key,
    resolve_teacher_for_student_subject,
)
from users.tiers import get_proficiency_label, parse_proficiency_tier


def _is_school_admin_or_super(user: User) -> bool:
    return (
        user.is_superuser
        or user.has_capability(CapabilityName.CREATE_SCHOOL)
        or user.has_capability(CapabilityName.CREATE_SCHOOL_ADMIN)
        or user.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
    )


def _is_teacher_like(user: User) -> bool:
    return (
        _is_school_admin_or_super(user)
        or user.has_capability(CapabilityName.CREATE_PAPER)
        or user.has_capability(CapabilityName.ASSIGN_TEST)
        or user.has_capability(CapabilityName.CREATE_STUDENT)
    )


def _is_teacher_only(user: User) -> bool:
    if user.is_superuser or user.has_capability(CapabilityName.CREATE_SCHOOL):
        return False
    if user.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS):
        return False
    return (
        user.role_label == "Teacher"
        and (
            user.has_capability(CapabilityName.CREATE_PAPER)
            or user.has_capability(CapabilityName.ASSIGN_TEST)
            or user.has_capability(CapabilityName.CREATE_STUDENT)
        )
    )


def _can_manage_request(caller: User, req: TierRequest) -> bool:
    """Strict authorization check: only the assigned teacher or class teacher can manage."""
    if not _is_teacher_only(caller):
        return False
    if req.assigned_teacher_id == caller.id:
        return True
    if req.class_section_id and req.class_section.class_teacher_id == caller.id:
        return True
    return False


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------

class StudentSubjectTierSerializer(serializers.ModelSerializer):
    label = serializers.SerializerMethodField()
    next_label = serializers.SerializerMethodField()
    in_cooldown = serializers.SerializerMethodField()
    assigned_teacher_name = serializers.SerializerMethodField()
    active_request_id = serializers.SerializerMethodField()
    active_request_status = serializers.SerializerMethodField()
    active_request_type = serializers.SerializerMethodField()

    class Meta:
        model = StudentSubjectTier
        fields = [
            "id",
            "student",
            "subject",
            "subject_key",
            "proficiency_tier",
            "label",
            "next_label",
            "tier_locked",
            "tier_streak_up",
            "tier_streak_down",
            "tier_exams_since_change",
            "tier_support_flag",
            "eligible_for_upgrade",
            "eligible_upgrade_reason",
            "eligible_for_downgrade",
            "eligible_downgrade_reason",
            "cooldown_until",
            "in_cooldown",
            "assigned_teacher_name",
            "active_request_id",
            "active_request_status",
            "active_request_type",
            "tier_last_changed_at",
            "updated_at",
        ]

    def get_label(self, obj: StudentSubjectTier) -> str:
        return get_proficiency_label(obj.proficiency_tier)

    def get_next_label(self, obj: StudentSubjectTier) -> str | None:
        if obj.proficiency_tier >= 10:
            return None
        return get_proficiency_label(obj.proficiency_tier + 1)

    def get_in_cooldown(self, obj: StudentSubjectTier) -> bool:
        return bool(obj.cooldown_until and obj.cooldown_until > timezone.now())

    def get_assigned_teacher_name(self, obj: StudentSubjectTier) -> str | None:
        teacher, _ = resolve_teacher_for_student_subject(obj.student, obj.subject)
        if not teacher:
            return None
        return teacher.get_full_name() or teacher.username

    def _get_active_req(self, obj: StudentSubjectTier) -> TierRequest | None:
        cache = self.context.setdefault("_active_req_map", {})
        key = (obj.student_id, obj.subject_key)
        if key not in cache:
            cache[key] = (
                TierRequest.objects.filter(
                    student_id=obj.student_id,
                    subject_key=obj.subject_key,
                    status__in=[TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION],
                )
                .order_by("-created_at", "-id")
                .first()
            )
        return cache[key]

    def get_active_request_id(self, obj: StudentSubjectTier) -> int | None:
        req = self._get_active_req(obj)
        return req.id if req else None

    def get_active_request_status(self, obj: StudentSubjectTier) -> str | None:
        req = self._get_active_req(obj)
        return req.status if req else None

    def get_active_request_type(self, obj: StudentSubjectTier) -> str | None:
        req = self._get_active_req(obj)
        return req.request_type if req else None


class TierRequestEvaluationDeliverySerializer(serializers.Serializer):
    delivery_id = serializers.IntegerField()
    paper_id = serializers.IntegerField()
    paper_title = serializers.CharField()
    version_id = serializers.IntegerField()
    version_label = serializers.CharField()
    version_tier = serializers.IntegerField(allow_null=True)
    version_tier_label = serializers.CharField(allow_null=True)
    mode = serializers.CharField()
    status = serializers.CharField()
    attempt_id = serializers.IntegerField(allow_null=True)
    attempt_status = serializers.CharField(allow_null=True)
    score = serializers.FloatField(allow_null=True)
    max_score = serializers.FloatField(allow_null=True)
    percentage = serializers.FloatField(allow_null=True)


class TierRequestSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    student_username = serializers.CharField(source="student.username", read_only=True)
    class_name = serializers.SerializerMethodField()
    assigned_teacher_name = serializers.SerializerMethodField()
    decided_by_name = serializers.SerializerMethodField()
    current_label = serializers.SerializerMethodField()
    requested_label = serializers.SerializerMethodField()
    decision_label = serializers.SerializerMethodField()
    request_type_display = serializers.CharField(source="get_request_type_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    evaluation_exams = serializers.SerializerMethodField()
    has_evaluated_challenge_exam = serializers.SerializerMethodField()
    can_approve = serializers.SerializerMethodField()
    source_paper_has_target_version = serializers.SerializerMethodField()

    class Meta:
        model = TierRequest
        fields = [
            "id",
            "student",
            "student_name",
            "student_username",
            "school",
            "class_section",
            "class_name",
            "subject",
            "subject_key",
            "request_type",
            "request_type_display",
            "status",
            "status_display",
            "current_tier",
            "current_label",
            "requested_tier",
            "requested_label",
            "assigned_teacher",
            "assigned_teacher_name",
            "routing_source",
            "student_note",
            "eligibility_snapshot",
            "teacher_decision_tier",
            "decision_label",
            "teacher_comment",
            "decided_by",
            "decided_by_name",
            "decided_at",
            "cooldown_days",
            "cooldown_until",
            "evaluation_exams",
            "has_evaluated_challenge_exam",
            "can_approve",
            "source_paper_has_target_version",
            "created_at",
            "updated_at",
        ]

    def get_student_name(self, obj: TierRequest) -> str:
        return obj.student.get_full_name() or obj.student.username

    def get_class_name(self, obj: TierRequest) -> str | None:
        return obj.class_section.name if obj.class_section_id else None

    def get_assigned_teacher_name(self, obj: TierRequest) -> str | None:
        if not obj.assigned_teacher_id:
            return None
        return obj.assigned_teacher.get_full_name() or obj.assigned_teacher.username

    def get_decided_by_name(self, obj: TierRequest) -> str | None:
        if not obj.decided_by_id:
            return None
        return obj.decided_by.get_full_name() or obj.decided_by.username

    def get_current_label(self, obj: TierRequest) -> str:
        return get_proficiency_label(obj.current_tier)

    def get_requested_label(self, obj: TierRequest) -> str:
        return get_proficiency_label(obj.requested_tier)

    def get_decision_label(self, obj: TierRequest) -> str | None:
        if obj.teacher_decision_tier is None:
            return None
        return get_proficiency_label(obj.teacher_decision_tier)

    def get_evaluation_exams(self, obj: TierRequest) -> list[dict]:
        deliveries = obj.evaluation_deliveries.select_related(
            "paper_version", "paper_version__paper"
        ).all()
        if not deliveries:
            return []
        attempts_by_delivery = {
            a.delivery_id: a
            for a in Attempt.objects.filter(
                student_id=obj.student_id,
                delivery_id__in=[d.id for d in deliveries],
            )
        }
        items = []
        for d in deliveries:
            ver = d.paper_version
            att = attempts_by_delivery.get(d.id)
            score = float(att.score) if att and att.score is not None else None
            max_s = float(att.max_score) if att and att.max_score is not None else None
            pct = round((score / max_s) * 100.0, 1) if (score is not None and max_s and max_s > 0) else None
            v_tier = getattr(ver, "proficiency_tier", None)
            items.append(
                {
                    "delivery_id": d.id,
                    "paper_id": ver.paper_id,
                    "paper_title": ver.paper.title,
                    "version_id": ver.id,
                    "version_label": ver.version_label,
                    "version_tier": v_tier,
                    "version_tier_label": get_proficiency_label(v_tier) if v_tier else None,
                    "mode": d.mode,
                    "status": d.status,
                    "attempt_id": att.id if att else None,
                    "attempt_status": att.status if att else None,
                    "score": score,
                    "max_score": max_s,
                    "percentage": pct,
                }
            )
        return items

    def _find_matching_source_version(self, obj: TierRequest) -> PaperVersion | None:
        source_exam = (obj.eligibility_snapshot or {}).get("source_exam") or {}
        delivery_id = source_exam.get("delivery_id")
        if not delivery_id:
            return None
        source_delivery = (
            Delivery.objects.select_related("paper_version")
            .filter(pk=delivery_id)
            .first()
        )
        if not source_delivery:
            return None
        return (
            PaperVersion.objects.filter(
                paper_id=source_delivery.paper_version.paper_id,
                proficiency_tier=obj.requested_tier,
                status=VersionStatus.FINALIZED,
            )
            .order_by("id")
            .first()
        )

    def get_has_evaluated_challenge_exam(self, obj: TierRequest) -> bool:
        deliveries = list(obj.evaluation_deliveries.values_list("id", flat=True))
        if not deliveries:
            return False
        return Attempt.objects.filter(
            student_id=obj.student_id,
            delivery_id__in=deliveries,
            status=AttemptStatus.EVALUATED,
        ).exists()

    def get_can_approve(self, obj: TierRequest) -> bool:
        if obj.status not in (TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION):
            return False
        if obj.request_type == TierRequestType.HIGHER_TIER_CHALLENGE:
            return self.get_has_evaluated_challenge_exam(obj)
        return True

    def get_source_paper_has_target_version(self, obj: TierRequest) -> bool:
        if obj.request_type != TierRequestType.HIGHER_TIER_CHALLENGE:
            return False
        return self._find_matching_source_version(obj) is not None


class TierRequestCreateSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=120)
    request_type = serializers.ChoiceField(
        choices=[
            TierRequestType.UPGRADE_ELIGIBLE,
            TierRequestType.HIGHER_TIER_CHALLENGE,
        ]
    )
    requested_tier = serializers.IntegerField(min_value=1, max_value=10, required=False)
    requested_label = serializers.CharField(max_length=40, required=False, allow_blank=True)
    source_attempt_id = serializers.IntegerField(required=False, allow_null=True)
    student_note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        raw_tier = attrs.get("requested_tier")
        raw_label = attrs.get("requested_label")
        if raw_tier is None and raw_label:
            parsed = parse_proficiency_tier(raw_label)
            if parsed is None:
                raise serializers.ValidationError({"requested_label": "Invalid tier label."})
            attrs["requested_tier"] = parsed
        return attrs


class TierRequestDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["APPROVE", "REJECT"])
    target_tier = serializers.IntegerField(min_value=1, max_value=10, required=False)
    comment = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    cooldown_days = serializers.IntegerField(min_value=0, max_value=365, required=False, default=0)


class TierRequestAttachDeliverySerializer(serializers.Serializer):
    delivery_id = serializers.IntegerField()


class SubjectTierAssignSerializer(serializers.Serializer):
    student_id = serializers.IntegerField()
    subject = serializers.CharField(max_length=120)
    proficiency_tier = serializers.IntegerField(min_value=1, max_value=10)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

class StudentSubjectTierListView(APIView):
    """
    GET /api/users/my-subject-tiers/
    Students see their own per-subject tiers (friendly labels, eligibility, cooldown).
    Teachers/Admins may pass ?student_id=<id> for a scoped student.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        caller = request.user
        student_id = request.query_params.get("student_id")
        if student_id and str(student_id) != str(caller.id):
            if not _is_teacher_like(caller):
                return Response(
                    {"detail": "You do not have permission to view another student's subject tiers."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            qs_users = User.objects.filter(pk=student_id)
            if not (caller.is_superuser or caller.has_capability(CapabilityName.CREATE_SCHOOL)):
                qs_users = qs_users.filter(school_id=caller.school_id)
            target = qs_users.first()
            if not target:
                return Response({"detail": "Student not found."}, status=status.HTTP_404_NOT_FOUND)
        else:
            target = caller

        tiers = StudentSubjectTier.objects.filter(student=target).select_related(
            "student", "student__class_section"
        )
        serializer = StudentSubjectTierSerializer(tiers, many=True, context={"request": request})
        return Response({"subject_tiers": serializer.data}, status=status.HTTP_200_OK)


class SubjectTierAssignView(APIView):
    """
    POST /api/users/subject-tiers/assign/
    Manually assign a student's proficiency tier for a specific subject.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        caller = request.user
        if not _is_teacher_like(caller):
            return Response(
                {"detail": "You do not have permission to update subject tiers."},
                status=status.HTTP_403_FORBIDDEN,
            )
        ser = SubjectTierAssignSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        student_id = ser.validated_data["student_id"]
        subject = ser.validated_data["subject"].strip()
        new_tier = ser.validated_data["proficiency_tier"]
        reason = ser.validated_data.get("reason", "")

        qs_users = User.objects.filter(pk=student_id)
        if not (caller.is_superuser or caller.has_capability(CapabilityName.CREATE_SCHOOL)):
            qs_users = qs_users.filter(school_id=caller.school_id)
        student = qs_users.first()
        if not student:
            return Response({"detail": "Student not found in your scope."}, status=status.HTTP_404_NOT_FOUND)

        record_manual_tier_change(
            student=student,
            new_tier=new_tier,
            changed_by=caller,
            reason=reason or f"Updated {subject} tier manually by {caller.username}.",
            subject=subject,
            direction=TierChangeDirection.TEACHER_MANUAL,
        )
        subj_tier = get_or_create_student_subject_tier(student, subject)
        return Response(
            StudentSubjectTierSerializer(subj_tier, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


def _collect_student_eligible_subjects(student: User) -> list[dict]:
    """
    Return subjects where:
      1. The student's class has an assigned ClassSubjectTeacher (if any exist for the class), AND
      2. The student has at least one SUBMITTED or EVALUATED attempt on a single-subject exam.
    """
    class_section = getattr(student, "class_section", None)
    assigned_map: dict[str, tuple[str, User]] = {}
    if class_section is not None:
        for cst in (
            ClassSubjectTeacher.objects.filter(class_section=class_section)
            .select_related("teacher")
            .order_by("subject")
        ):
            k = normalize_subject_key(cst.subject)
            if k:
                assigned_map[k] = (cst.subject, cst.teacher)

    attempts = (
        Attempt.objects.filter(
            student=student,
            status__in=[AttemptStatus.SUBMITTED, AttemptStatus.EVALUATED],
        )
        .select_related(
            "delivery",
            "delivery__created_by",
            "delivery__paper_version",
            "delivery__paper_version__paper",
            "delivery__paper_version__paper__chapter",
            "delivery__paper_version__paper__chapter__book",
        )
        .order_by("-submitted_at", "-id")
    )

    by_subject: dict[str, dict] = {}
    now = timezone.now()
    for att in attempts:
        paper = att.delivery.paper_version.paper
        subj_display = extract_paper_single_subject(paper)
        if not subj_display:
            continue
        subj_key = normalize_subject_key(subj_display)
        if not subj_key:
            continue
        # Only include subjects assigned by School Admin when mappings exist for the class
        if assigned_map and subj_key not in assigned_map:
            continue

        bucket = by_subject.get(subj_key)
        if bucket is None:
            st = get_or_create_student_subject_tier(student, assigned_map[subj_key][0] if subj_key in assigned_map else subj_display)
            teacher_obj = assigned_map[subj_key][1] if subj_key in assigned_map else att.delivery.created_by
            teacher_name = (
                (teacher_obj.get_full_name() or teacher_obj.username) if teacher_obj else None
            )
            bucket = {
                "subject": st.subject,
                "subject_key": subj_key,
                "current_tier": st.proficiency_tier,
                "current_label": get_proficiency_label(st.proficiency_tier),
                "in_cooldown": bool(st.cooldown_until and st.cooldown_until > now),
                "cooldown_until": st.cooldown_until.isoformat() if st.cooldown_until else None,
                "assigned_teacher_name": teacher_name,
                "completed_exams": [],
            }
            by_subject[subj_key] = bucket

        ver = att.delivery.paper_version
        bucket["completed_exams"].append(
            {
                "attempt_id": att.id,
                "delivery_id": att.delivery_id,
                "paper_title": paper.title,
                "version_label": ver.version_label,
                "status": att.status,
                "score": float(att.score) if att.score is not None else None,
                "max_score": float(att.max_score) if att.max_score is not None else None,
                "submitted_at": att.submitted_at.isoformat() if att.submitted_at else None,
            }
        )

    return list(by_subject.values())


class TierRequestEligibleSubjectsView(APIView):
    """
    GET /api/users/tier-requests/eligible-subjects/
    Returns only subjects assigned to the student's class where the student has
    at least one completed (SUBMITTED or EVALUATED) single-subject exam.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        subjects = _collect_student_eligible_subjects(request.user)
        return Response({"subjects": subjects}, status=status.HTTP_200_OK)


class TierRequestListCreateView(APIView):
    """
    GET  /api/users/tier-requests/
         Students: own requests.
         Teachers: ONLY requests assigned to them (class+subject) OR for classes
                   where they are class_teacher.
         School Admin: all in their school.
         Super Admin: all.
    POST /api/users/tier-requests/
         Student submits an UPGRADE_ELIGIBLE or HIGHER_TIER_CHALLENGE request.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        caller = request.user
        base_qs = TierRequest.objects.select_related(
            "student",
            "class_section",
            "assigned_teacher",
            "decided_by",
        ).prefetch_related(
            "evaluation_deliveries__paper_version__paper",
        )

        if _is_teacher_only(caller):
            qs = base_qs.filter(
                Q(assigned_teacher=caller) | Q(class_section__class_teacher=caller)
            ).distinct()
        elif _is_school_admin_or_super(caller):
            return Response(
                {"detail": "Track requests are managed exclusively by assigned teachers."},
                status=status.HTTP_403_FORBIDDEN,
            )
        else:
            qs = base_qs.filter(student=caller)

        status_filter = (request.query_params.get("status") or "").strip().upper()
        if status_filter:
            qs = qs.filter(status=status_filter)

        req_type = (request.query_params.get("request_type") or "").strip().upper()
        if req_type:
            qs = qs.filter(request_type=req_type)

        subject_filter = (request.query_params.get("subject") or "").strip()
        if subject_filter:
            qs = qs.filter(subject_key=normalize_subject_key(subject_filter))

        return Response(
            {"requests": TierRequestSerializer(qs, many=True, context={"request": request}).data},
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        student = request.user
        ser = TierRequestCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        subject_display = ser.validated_data["subject"].strip()
        subject_key = normalize_subject_key(subject_display)
        if not subject_key:
            return Response({"detail": "A valid subject is required."}, status=status.HTTP_400_BAD_REQUEST)

        req_type = ser.validated_data["request_type"]
        student_note = ser.validated_data.get("student_note", "")

        subj_tier = get_or_create_student_subject_tier(student, subject_display)
        current_tier = subj_tier.proficiency_tier

        # Enforce custom rejection cooldown
        now = timezone.now()
        if subj_tier.cooldown_until and subj_tier.cooldown_until > now:
            return Response(
                {
                    "detail": "You are currently in a cooldown period before submitting another request for this subject.",
                    "cooldown_until": subj_tier.cooldown_until.isoformat(),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Prevent duplicate open request for same student + subject
        existing_open = TierRequest.objects.filter(
            student=student,
            subject_key=subject_key,
            request_type__in=[
                TierRequestType.UPGRADE_ELIGIBLE,
                TierRequestType.HIGHER_TIER_CHALLENGE,
            ],
            status__in=[TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION],
        ).first()
        if existing_open:
            return Response(
                {
                    "detail": "You already have an active request for this subject.",
                    "request_id": existing_open.id,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Enforce: student can ONLY request for a subject where an exam was conducted & completed
        eligible_subjects = _collect_student_eligible_subjects(student)
        eligible_match = next(
            (item for item in eligible_subjects if item["subject_key"] == subject_key),
            None,
        )
        if not eligible_match or not eligible_match["completed_exams"]:
            return Response(
                {
                    "detail": (
                        f"Complete an assigned exam in {subj_tier.subject} first before "
                        "submitting a track upgrade or challenge request."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        source_attempt_id = ser.validated_data.get("source_attempt_id")
        if source_attempt_id:
            source_exam = next(
                (ex for ex in eligible_match["completed_exams"] if ex["attempt_id"] == source_attempt_id),
                None,
            )
            if not source_exam:
                return Response(
                    {"detail": "Selected exam does not belong to this subject or is not yet completed."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            source_exam = eligible_match["completed_exams"][0]

        if req_type == TierRequestType.UPGRADE_ELIGIBLE:
            if not subj_tier.eligible_for_upgrade:
                return Response(
                    {"detail": f"You are not yet eligible for an automatic upgrade request in {subj_tier.subject}. You can submit a Higher-Tier Challenge request instead."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            requested_tier = min(10, current_tier + 1)
            snapshot = {
                "streak_up": subj_tier.tier_streak_up,
                "exams_since_change": subj_tier.tier_exams_since_change,
                "reason": subj_tier.eligible_upgrade_reason,
                "source_exam": source_exam,
            }
        else:
            requested_tier = ser.validated_data.get("requested_tier")
            if requested_tier is None:
                return Response(
                    {"detail": "Please select a target level to challenge."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if requested_tier <= current_tier:
                return Response(
                    {"detail": "Challenge level must be higher than your current level."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            snapshot = {
                "streak_up": subj_tier.tier_streak_up,
                "exams_since_change": subj_tier.tier_exams_since_change,
                "initiated_by_student": True,
                "source_exam": source_exam,
            }

        teacher, routing_source = resolve_teacher_for_student_subject(student, subj_tier.subject)

        req = TierRequest.objects.create(
            student=student,
            school=student.school,
            class_section=student.class_section,
            subject=subj_tier.subject,
            subject_key=subject_key,
            request_type=req_type,
            status=TierRequestStatus.PENDING,
            current_tier=current_tier,
            requested_tier=requested_tier,
            assigned_teacher=teacher,
            routing_source=routing_source,
            student_note=student_note,
            eligibility_snapshot=snapshot,
        )
        log_action(
            user=student,
            action="user.tier_request_created",
            target=req,
            metadata={
                "subject": req.subject,
                "request_type": req.request_type,
                "current_tier": current_tier,
                "requested_tier": requested_tier,
                "assigned_teacher_id": teacher.id if teacher else None,
                "routing_source": routing_source,
            },
        )
        if teacher is not None:
            notify_user(
                teacher,
                title=f"New {req.get_request_type_display()}: {req.subject}",
                message=(
                    f"{student.get_full_name() or student.username} requested "
                    f"{get_proficiency_label(current_tier)} → {get_proficiency_label(requested_tier)}."
                ),
                category=NotificationCategory.REQUEST,
                event_type="tier_request.created",
                action_url="/tier-requests",
                target_type="tier_request",
                target_id=req.id,
            )
        return Response(
            TierRequestSerializer(req, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class TierRequestDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        req = (
            TierRequest.objects.select_related(
                "student", "class_section", "assigned_teacher", "decided_by"
            )
            .prefetch_related("evaluation_deliveries__paper_version__paper")
            .filter(pk=pk)
            .first()
        )
        if not req:
            return Response({"detail": "Tier request not found."}, status=status.HTTP_404_NOT_FOUND)
        if req.student_id != request.user.id and not _can_manage_request(request.user, req):
            return Response({"detail": "Forbidden."}, status=status.HTTP_403_FORBIDDEN)
        return Response(
            TierRequestSerializer(req, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


class TierRequestDecideView(APIView):
    """
    POST /api/users/tier-requests/<id>/decide/
    Teacher approves (choosing ANY tier 1..10) or rejects (choosing custom cooldown_days).
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk: int):
        req = TierRequest.objects.select_related("student", "class_section").filter(pk=pk).first()
        if not req:
            return Response({"detail": "Tier request not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _can_manage_request(request.user, req):
            return Response(
                {"detail": "You are not authorized to decide this tier request."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if req.status not in (TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION):
            return Response(
                {"detail": f"Request is already {req.get_status_display()}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ser = TierRequestDecisionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        # Strict gate: HIGHER_TIER_CHALLENGE cannot be APPROVED until at least one
        # attached evaluation/challenge exam has been GRADED (EVALUATED).
        if (
            ser.validated_data["decision"] == "APPROVE"
            and req.request_type == TierRequestType.HIGHER_TIER_CHALLENGE
        ):
            delivery_ids = list(req.evaluation_deliveries.values_list("id", flat=True))
            has_evaluated = bool(
                delivery_ids
                and Attempt.objects.filter(
                    student_id=req.student_id,
                    delivery_id__in=delivery_ids,
                    status=AttemptStatus.EVALUATED,
                ).exists()
            )
            if not has_evaluated:
                return Response(
                    {
                        "detail": (
                            "A higher-tier challenge request cannot be approved until the student "
                            "completes an assigned challenge exam and it has been graded."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        updated = apply_tier_request_decision(
            tier_request=req,
            decided_by=request.user,
            decision=ser.validated_data["decision"],
            target_tier=ser.validated_data.get("target_tier"),
            comment=ser.validated_data.get("comment", ""),
            cooldown_days=ser.validated_data.get("cooldown_days", 0),
        )
        return Response(
            TierRequestSerializer(updated, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


class TierRequestAllowExamView(APIView):
    """
    POST /api/users/tier-requests/<id>/allow-exam/
    For a HIGHER_TIER_CHALLENGE request:
      - If the source paper has a FINALIZED PaperVersion matching requested_tier,
        auto-creates an online Delivery for the student, attaches it, and sets IN_EVALUATION.
      - Otherwise returns { needs_custom_paper: true } so the teacher opens the Custom Eval Builder.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk: int):
        req = TierRequest.objects.select_related("student", "class_section").filter(pk=pk).first()
        if not req:
            return Response({"detail": "Tier request not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _can_manage_request(request.user, req):
            return Response(
                {"detail": "You are not authorized to allow exams for this request."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if req.request_type != TierRequestType.HIGHER_TIER_CHALLENGE:
            return Response(
                {"detail": "Only higher-tier challenge requests use the challenge exam step."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if req.status not in (TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION):
            return Response(
                {"detail": f"Request is already {req.get_status_display()}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        source_exam = (req.eligibility_snapshot or {}).get("source_exam") or {}
        source_delivery_id = source_exam.get("delivery_id")
        target_version = None
        if source_delivery_id:
            source_delivery = (
                Delivery.objects.select_related("paper_version")
                .filter(pk=source_delivery_id)
                .first()
            )
            if source_delivery:
                target_version = (
                    PaperVersion.objects.filter(
                        paper_id=source_delivery.paper_version.paper_id,
                        proficiency_tier=req.requested_tier,
                        status=VersionStatus.FINALIZED,
                    )
                    .order_by("id")
                    .first()
                )

        if target_version is None:
            return Response(
                {
                    "needs_custom_paper": True,
                    "detail": (
                        f"No finalized Tier {req.requested_tier} version exists on the original paper. "
                        "Create a customized evaluation paper to challenge this student."
                    ),
                },
                status=status.HTTP_200_OK,
            )

        delivery = Delivery.objects.create(
            paper_version=target_version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=request.user,
            target_class=req.class_section,
        )
        delivery.assigned_students.add(req.student)
        req.evaluation_deliveries.add(delivery)
        if req.status == TierRequestStatus.PENDING:
            req.status = TierRequestStatus.IN_EVALUATION
            req.save(update_fields=["status", "updated_at"])

        log_action(
            user=request.user,
            action="user.tier_request_challenge_exam_allowed",
            target=req,
            metadata={
                "delivery_id": delivery.id,
                "paper_version_id": target_version.id,
                "requested_tier": req.requested_tier,
                "student_id": req.student_id,
            },
        )
        notify_user(
            req.student,
            title=f"Challenge Exam Assigned — {req.subject}",
            message=(
                f"Your teacher approved your request to take the "
                f"{get_proficiency_label(req.requested_tier)} challenge exam. Start when ready!"
            ),
            category=NotificationCategory.EXAM,
            event_type="tier_request.challenge_exam_allowed",
            action_url=f"/deliveries/{delivery.id}/attempt",
            target_type="delivery",
            target_id=delivery.id,
        )
        return Response(
            {
                "needs_custom_paper": False,
                "delivery_id": delivery.id,
                "request": TierRequestSerializer(req, context={"request": request}).data,
            },
            status=status.HTTP_200_OK,
        )


class TierRequestAttachDeliveryView(APIView):
    """
    POST /api/users/tier-requests/<id>/attach-delivery/
    Attach one or more evaluation/challenge exam deliveries to a TierRequest and
    mark it IN_EVALUATION.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk: int):
        req = TierRequest.objects.select_related("student", "class_section").filter(pk=pk).first()
        if not req:
            return Response({"detail": "Tier request not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _can_manage_request(request.user, req):
            return Response(
                {"detail": "You are not authorized to assign evaluation exams to this request."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if req.status not in (TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION):
            return Response(
                {"detail": f"Cannot attach exams to a {req.get_status_display()} request."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ser = TierRequestAttachDeliverySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        delivery = Delivery.objects.filter(pk=ser.validated_data["delivery_id"]).first()
        if not delivery:
            return Response({"detail": "Delivery not found."}, status=status.HTTP_404_NOT_FOUND)

        req.evaluation_deliveries.add(delivery)
        if req.status == TierRequestStatus.PENDING:
            req.status = TierRequestStatus.IN_EVALUATION
            req.save(update_fields=["status", "updated_at"])

        log_action(
            user=request.user,
            action="user.tier_request_exam_attached",
            target=req,
            metadata={"delivery_id": delivery.id, "student_id": req.student_id},
        )
        notify_user(
            req.student,
            title=f"Evaluation Exam Assigned — {req.subject}",
            message="Your teacher assigned an evaluation exam for your track request.",
            category=NotificationCategory.EXAM,
            event_type="tier_request.exam_attached",
            action_url=f"/deliveries/{delivery.id}/attempt",
            target_type="delivery",
            target_id=delivery.id,
        )
        return Response(
            TierRequestSerializer(req, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


class TierRequestCancelView(APIView):
    """
    POST /api/users/tier-requests/<id>/cancel/
    Student cancels their own pending/in-evaluation request.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk: int):
        req = TierRequest.objects.filter(pk=pk, student=request.user).first()
        if not req:
            return Response({"detail": "Tier request not found."}, status=status.HTTP_404_NOT_FOUND)
        if req.status not in (TierRequestStatus.PENDING, TierRequestStatus.IN_EVALUATION):
            return Response(
                {"detail": f"Cannot cancel a {req.get_status_display()} request."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        req.status = TierRequestStatus.CANCELLED
        req.save(update_fields=["status", "updated_at"])
        log_action(
            user=request.user,
            action="user.tier_request_cancelled",
            target=req,
            metadata={"subject": req.subject},
        )
        if req.assigned_teacher is not None:
            notify_user(
                req.assigned_teacher,
                title=f"Track Request Cancelled — {req.subject}",
                message=f"{request.user.get_full_name() or request.user.username} cancelled their track request.",
                category=NotificationCategory.REQUEST,
                event_type="tier_request.cancelled",
                action_url="/tier-requests",
                target_type="tier_request",
                target_id=req.id,
            )
        return Response(
            TierRequestSerializer(req, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )
