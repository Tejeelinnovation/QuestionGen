"""
Non-blocking, deduplicated notification helpers.

Design rules:
  - Super Admins NEVER receive in-app notifications.
  - Notification creation must never crash or roll back the caller's business transaction.
  - Duplicate unread alerts for the same (recipient, event_type, target_type, target_id)
    update the existing row's message/timestamp instead of spamming the user.
"""

from __future__ import annotations

import logging
from typing import Iterable, Optional

from django.db.models import Q
from django.utils import timezone

from core.models import Notification, NotificationCategory

logger = logging.getLogger(__name__)


def _is_super_admin(user) -> bool:
    if user is None:
        return True
    if getattr(user, "is_superuser", False):
        return True
    role = (getattr(user, "role", "") or "").strip().lower()
    if role in ("super admin", "super_admin"):
        return True
    try:
        return user.has_capability("CREATE_SCHOOL")
    except Exception:
        return False


def notify_user(
    recipient,
    *,
    title: str,
    message: str = "",
    category: str = NotificationCategory.SYSTEM,
    event_type: str = "system.info",
    action_url: str = "",
    target_type: str = "",
    target_id: str | int = "",
) -> Optional[Notification]:
    """Create (or refresh unread duplicate) notification for a non-Super-Admin user."""
    if recipient is None or _is_super_admin(recipient):
        return None
    try:
        tid = str(target_id) if target_id not in (None, "") else ""
        if target_type and tid:
            existing = Notification.objects.filter(
                recipient=recipient,
                event_type=event_type,
                target_type=target_type,
                target_id=tid,
                is_read=False,
            ).first()
            if existing:
                existing.title = title[:160]
                existing.message = message
                existing.action_url = action_url[:255]
                existing.save(update_fields=["title", "message", "action_url", "updated_at"])
                return existing

        return Notification.objects.create(
            recipient=recipient,
            category=category,
            event_type=event_type,
            title=title[:160],
            message=message,
            action_url=action_url[:255],
            target_type=target_type[:50],
            target_id=tid[:64],
        )
    except Exception as exc:
        logger.warning("notify_user failed (%s): %s", event_type, exc)
        return None


def notify_users(
    recipients: Iterable,
    *,
    title: str,
    message: str = "",
    category: str = NotificationCategory.SYSTEM,
    event_type: str = "system.info",
    action_url: str = "",
    target_type: str = "",
    target_id: str | int = "",
) -> int:
    count = 0
    seen_ids: set[int] = set()
    for user in recipients:
        uid = getattr(user, "id", None)
        if uid is None or uid in seen_ids:
            continue
        seen_ids.add(uid)
        if notify_user(
            user,
            title=title,
            message=message,
            category=category,
            event_type=event_type,
            action_url=action_url,
            target_type=target_type,
            target_id=target_id,
        ) is not None:
            count += 1
    return count


def auto_mark_read_for_target(
    user,
    *,
    target_type: str = "",
    target_id: str | int = "",
    action_url: str = "",
) -> int:
    """
    Mark matching unread notifications as read when the user directly visits
    the related page or entity without clicking the bell icon first.
    """
    if user is None or _is_super_admin(user):
        return 0
    q = Q()
    tid = str(target_id) if target_id not in (None, "") else ""
    if target_type and tid:
        q |= Q(target_type=target_type, target_id=tid)
    elif target_type:
        q |= Q(target_type=target_type)
    if action_url:
        q |= Q(action_url=action_url)
    if not q:
        return 0
    return Notification.objects.filter(recipient=user, is_read=False).filter(q).update(
        is_read=True,
        read_at=timezone.now(),
    )
