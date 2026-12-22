"""
REST API endpoints for the in-app Notification Center.
Super Admins do not use the notification panel and always get an empty list / 0 unread.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Notification
from core.notifications import _is_super_admin, auto_mark_read_for_target


class NotificationSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source="get_category_display", read_only=True)

    class Meta:
        model = Notification
        fields = [
            "id",
            "category",
            "category_display",
            "event_type",
            "title",
            "message",
            "action_url",
            "target_type",
            "target_id",
            "is_read",
            "read_at",
            "created_at",
        ]


def _unread_count(user) -> int:
    if _is_super_admin(user):
        return 0
    return Notification.objects.filter(recipient=user, is_read=False).count()


class NotificationListView(APIView):
    """
    GET /api/notifications/?tab=all|unread&limit=30
    Returns unread count + recent notifications (read history retained for 30 days).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if _is_super_admin(user):
            return Response({"unread_count": 0, "notifications": []}, status=status.HTTP_200_OK)

        tab = (request.query_params.get("tab") or "all").strip().lower()
        try:
            limit = max(1, min(100, int(request.query_params.get("limit") or 30)))
        except (TypeError, ValueError):
            limit = 30

        cutoff = timezone.now() - timedelta(days=30)
        qs = Notification.objects.filter(recipient=user).filter(
            Q(is_read=False) | Q(read_at__gte=cutoff) | Q(created_at__gte=cutoff)
        )
        if tab == "unread":
            qs = qs.filter(is_read=False)

        items = qs[:limit]
        return Response(
            {
                "unread_count": _unread_count(user),
                "notifications": NotificationSerializer(items, many=True).data,
            },
            status=status.HTTP_200_OK,
        )


class NotificationUnreadCountView(APIView):
    """GET /api/notifications/unread-count/ — lightweight polling endpoint."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"unread_count": _unread_count(request.user)}, status=status.HTTP_200_OK)


class NotificationMarkReadView(APIView):
    """POST /api/notifications/<id>/read/"""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk: int):
        notif = Notification.objects.filter(pk=pk, recipient=request.user).first()
        if not notif:
            return Response({"detail": "Notification not found."}, status=status.HTTP_404_NOT_FOUND)
        if not notif.is_read:
            notif.is_read = True
            notif.read_at = timezone.now()
            notif.save(update_fields=["is_read", "read_at", "updated_at"])
        return Response({"unread_count": _unread_count(request.user)}, status=status.HTTP_200_OK)


class NotificationMarkAllReadView(APIView):
    """POST /api/notifications/mark-all-read/"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _is_super_admin(request.user):
            Notification.objects.filter(recipient=request.user, is_read=False).update(
                is_read=True,
                read_at=timezone.now(),
            )
        return Response({"unread_count": 0}, status=status.HTTP_200_OK)


class NotificationAutoReadView(APIView):
    """
    POST /api/notifications/auto-read/
    Body: { target_type?, target_id?, action_url? }
    Automatically clears matching unread notifications when user directly visits
    the related page without opening the bell panel first.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        marked = auto_mark_read_for_target(
            request.user,
            target_type=str(data.get("target_type") or "").strip(),
            target_id=str(data.get("target_id") or "").strip(),
            action_url=str(data.get("action_url") or "").strip(),
        )
        return Response(
            {"marked_read": marked, "unread_count": _unread_count(request.user)},
            status=status.HTTP_200_OK,
        )
