"""Tests for Unified Batch Results Roster, Grouped Deliveries, and Multi-Sheet Excel Export."""

from __future__ import annotations

import io
import uuid
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from attempts.models import Answer, Attempt, AttemptStatus, GradingSource
from papers.models import Delivery, DeliveryMode, DeliveryStatus, Paper, PaperVersion, VersionStatus
from schools.models import ClassSection, School
from users.capability_defaults import grant_student_defaults, grant_teacher_defaults
from users.models import User


class BatchRosterTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="Batch Test Academy")
        self.teacher = User.objects.create_user(username="br_t", password="pw", school=self.school, role="Teacher")
        grant_teacher_defaults(self.teacher)
        self.cls = ClassSection.objects.create(school=self.school, standard=10, section="A", class_teacher=self.teacher)
        self.s1 = User.objects.create_user(username="br_s1", first_name="Aarav", password="pw", school=self.school, role="Student", class_section=self.cls)
        self.s2 = User.objects.create_user(username="br_s2", first_name="Diya", password="pw", school=self.school, role="Student", class_section=self.cls)
        grant_student_defaults(self.s1)
        grant_student_defaults(self.s2)

        self.paper = Paper.objects.create(title="Tiered Science Exam", created_by=self.teacher, school=self.school, subjects=["Science"])
        sample_q = [{"question_id": 1, "question_type": "LONG_ANSWER", "marks": 10, "question_text": "Explain."}]
        self.v_t1 = PaperVersion.objects.create(
            paper=self.paper, version_label="T1-S1", proficiency_tier=1, variant_index=1,
            total_marks=Decimal("10.00"), status=VersionStatus.FINALIZED, question_snapshot=sample_q,
        )
        self.v_t5 = PaperVersion.objects.create(
            paper=self.paper, version_label="T5-S2", proficiency_tier=5, variant_index=2,
            total_marks=Decimal("10.00"), status=VersionStatus.FINALIZED, question_snapshot=sample_q,
        )
        self.batch_id = uuid.uuid4()
        self.d1 = Delivery.objects.create(
            paper_version=self.v_t1, mode=DeliveryMode.ONLINE, status=DeliveryStatus.ACTIVE,
            created_by=self.teacher, target_class=self.cls, batch_id=self.batch_id,
        )
        self.d1.assigned_students.add(self.s1)
        self.d2 = Delivery.objects.create(
            paper_version=self.v_t5, mode=DeliveryMode.ONLINE, status=DeliveryStatus.ACTIVE,
            created_by=self.teacher, target_class=self.cls, batch_id=self.batch_id,
        )
        self.d2.assigned_students.add(self.s2)

        att = Attempt.objects.create(
            delivery=self.d1, student=self.s1, status=AttemptStatus.EVALUATED,
            score=Decimal("8.00"), max_score=Decimal("10.00"), started_at=timezone.now(), submitted_at=timezone.now(),
        )
        Answer.objects.create(
            attempt=att, question_id=1, question_snapshot={"question_type": "LONG_ANSWER", "marks": 10},
            student_response="Answer", marks_awarded=Decimal("8.00"), grading_source=GradingSource.AI_NEEDS_REVIEW,
        )

    def test_grouped_deliveries_returns_single_card_per_batch(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get("/api/deliveries/grouped/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 1)
        card = res.data[0]
        self.assertEqual(card["batch_id"], str(self.batch_id))
        self.assertEqual(card["delivery_count"], 2)
        self.assertEqual(card["total_students_assigned"], 2)
        self.assertEqual(card["needs_review_count"], 1)
        self.assertTrue(card["is_tiered"])

    def test_batch_results_uses_friendly_labels_and_filters(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get(f"/api/deliveries/batch/{self.batch_id}/results/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["summary"]["total_students_assigned"], 2)
        self.assertEqual(res.data["summary"]["needs_review_count"], 1)
        self.assertEqual(len(res.data["groups"]), 2)
        labels = [g["label"] for g in res.data["groups"]]
        # Friendly labels, NEVER raw T1 / T5
        self.assertNotIn("T1", labels)
        self.assertNotIn("T5", labels)
        self.assertIn("Starter", labels)

        # Filter needs_review=1 returns only Aarav
        rev = self.client.get(f"/api/deliveries/batch/{self.batch_id}/results/?needs_review=1")
        self.assertEqual(len(rev.data["rows"]), 1)
        self.assertEqual(rev.data["rows"][0]["student_username"], "br_s1")

    def test_batch_gradebook_xlsx_has_master_plus_track_sheets(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get(f"/api/deliveries/batch/{self.batch_id}/export-gradebook/")
        self.assertEqual(res.status_code, 200)
        wb = load_workbook(io.BytesIO(res.content))
        self.assertGreaterEqual(len(wb.sheetnames), 3)  # Master Summary + 2 tracks
        self.assertEqual(wb.sheetnames[0], "Master Summary")
