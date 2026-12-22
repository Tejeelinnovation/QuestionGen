from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Notification, NotificationCategory
from core.notifications import notify_user
from schools.models import School
from users.capability_defaults import (
    grant_student_defaults,
    grant_super_admin_defaults,
    grant_teacher_defaults,
)
from users.models import User


class NotificationCenterTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="Oak Valley")

        self.super_admin = User.objects.create_user(
            username="sa_notif", password="pw", role="Super Admin"
        )
        grant_super_admin_defaults(self.super_admin)

        self.teacher = User.objects.create_user(
            username="t_notif", password="pw", school=self.school, role="Teacher"
        )
        grant_teacher_defaults(self.teacher)

        self.student = User.objects.create_user(
            username="s_notif", password="pw", school=self.school, role="Student"
        )
        grant_student_defaults(self.student)

    def test_super_admin_never_receives_notifications(self):
        res = notify_user(
            self.super_admin,
            title="Should not exist",
            message="Super Admin excluded",
            category=NotificationCategory.SYSTEM,
            event_type="system.test",
        )
        self.assertIsNone(res)
        self.assertEqual(Notification.objects.filter(recipient=self.super_admin).count(), 0)

        self.client.force_authenticate(user=self.super_admin)
        api_res = self.client.get("/api/notifications/")
        self.assertEqual(api_res.status_code, 200)
        self.assertEqual(api_res.data["unread_count"], 0)
        self.assertEqual(api_res.data["notifications"], [])

    def test_deduplication_and_auto_read_by_target(self):
        n1 = notify_user(
            self.teacher,
            title="New Request",
            message="First message",
            category=NotificationCategory.REQUEST,
            event_type="tier_request.created",
            action_url="/tier-requests",
            target_type="tier_request",
            target_id=42,
        )
        n2 = notify_user(
            self.teacher,
            title="New Request Updated",
            message="Updated message",
            category=NotificationCategory.REQUEST,
            event_type="tier_request.created",
            action_url="/tier-requests",
            target_type="tier_request",
            target_id=42,
        )
        self.assertEqual(n1.id, n2.id)
        self.assertEqual(Notification.objects.filter(recipient=self.teacher).count(), 1)

        # Direct navigation to /tier-requests auto-clears matching unread notification
        self.client.force_authenticate(user=self.teacher)
        cnt_before = self.client.get("/api/notifications/unread-count/")
        self.assertEqual(cnt_before.data["unread_count"], 1)

        auto_res = self.client.post(
            "/api/notifications/auto-read/",
            {"target_type": "tier_request", "action_url": "/tier-requests"},
            format="json",
        )
        self.assertEqual(auto_res.status_code, 200)
        self.assertEqual(auto_res.data["marked_read"], 1)
        self.assertEqual(auto_res.data["unread_count"], 0)

    def test_mark_read_and_mark_all_read(self):
        n_a = notify_user(
            self.student,
            title="Exam A",
            category=NotificationCategory.EXAM,
            event_type="delivery.assigned",
            action_url="/deliveries/1/attempt",
            target_type="delivery",
            target_id=1,
        )
        notify_user(
            self.student,
            title="Exam B",
            category=NotificationCategory.EXAM,
            event_type="delivery.assigned",
            action_url="/deliveries/2/attempt",
            target_type="delivery",
            target_id=2,
        )
        self.client.force_authenticate(user=self.student)

        res_one = self.client.post(f"/api/notifications/{n_a.id}/read/")
        self.assertEqual(res_one.data["unread_count"], 1)

        res_all = self.client.post("/api/notifications/mark-all-read/")
        self.assertEqual(res_all.data["unread_count"], 0)

        # All tab still retains recent read history
        hist = self.client.get("/api/notifications/?tab=all")
        self.assertEqual(len(hist.data["notifications"]), 2)
        unread = self.client.get("/api/notifications/?tab=unread")
        self.assertEqual(len(unread.data["notifications"]), 0)
