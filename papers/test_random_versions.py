"""Tests for Random Versions creation (shuffle + MCQ option remap) and even random delivery."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from papers.models import Delivery, Paper, PaperVersion, VersionStatus
from schools.models import ClassSection, School
from users.capability_defaults import grant_student_defaults, grant_teacher_defaults
from users.models import User


class RandomVersionsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="RV Test School")
        self.teacher = User.objects.create_user(username="rv_t", password="pw", school=self.school, role="Teacher")
        grant_teacher_defaults(self.teacher)
        self.cls = ClassSection.objects.create(school=self.school, standard=10, section="A", class_teacher=self.teacher)
        self.students = []
        for i in range(12):
            st = User.objects.create_user(username=f"rv_s{i}", password="pw", school=self.school, role="Student", class_section=self.cls)
            grant_student_defaults(st)
            self.students.append(st)

        self.paper = Paper.objects.create(title="Physics Unit Test", created_by=self.teacher, school=self.school, subjects=["Physics"])
        self.base_ver = PaperVersion.objects.create(
            paper=self.paper,
            version_label="Base",
            total_marks=Decimal("4.00"),
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {"question_id": 1, "question_type": "MCQ", "marks": 2, "question_text": "Unit of force?", "options": {"A": "Newton", "B": "Joule", "C": "Watt", "D": "Pascal"}, "correct_answer": "A"},
                {"question_id": 2, "question_type": "MCQ", "marks": 2, "question_text": "Unit of energy?", "options": {"A": "Volt", "B": "Joule", "C": "Ohm", "D": "Ampere"}, "correct_answer": "B"},
            ],
        )

    def test_create_shuffled_versions_preserves_correct_answer_text(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.post(
            f"/api/papers/{self.paper.id}/create-random-versions/",
            {"source_version_id": self.base_ver.id, "count": 4, "shuffle_options": True, "auto_finalize": True},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["count"], 4)
        labels = [v["version_label"] for v in res.data["versions"]]
        self.assertEqual(labels, ["Set A", "Set B", "Set C", "Set D"])

        # Every shuffled version MUST still map Q1->Newton and Q2->Joule
        expected_text = {1: "Newton", 2: "Joule"}
        for v_info in res.data["versions"]:
            ver = PaperVersion.objects.get(pk=v_info["id"])
            for q in ver.question_snapshot:
                key = q["correct_answer"]
                self.assertEqual(q["options"][key], expected_text[q["question_id"]])

    def test_deliver_random_versions_distributes_evenly_under_one_batch(self):
        self.client.force_authenticate(user=self.teacher)
        c_res = self.client.post(
            f"/api/papers/{self.paper.id}/create-random-versions/",
            {"source_version_id": self.base_ver.id, "count": 4, "auto_finalize": True},
            format="json",
        )
        v_ids = [v["id"] for v in c_res.data["versions"]]
        d_res = self.client.post(
            f"/api/papers/{self.paper.id}/deliver-random-versions/",
            {"class_section_id": self.cls.id, "version_ids": v_ids, "mode": "ONLINE"},
            format="json",
        )
        self.assertEqual(d_res.status_code, 201)
        self.assertEqual(d_res.data["total_students_assigned"], 12)
        self.assertEqual(d_res.data["version_count"], 4)
        for item in d_res.data["deliveries"]:
            self.assertEqual(item["assigned_count"], 3)  # 12 / 4 = 3 evenly!
        batch_id = d_res.data["batch_id"]
        self.assertEqual(Delivery.objects.filter(batch_id=batch_id).count(), 4)

    def test_create_paraphrased_random_versions_and_fallback(self):
        self.client.force_authenticate(user=self.teacher)
        fake_bundles = [
            {
                "variant_index": 1,
                "questions": [
                    {"question_id": 1, "question_type": "MCQ", "marks": 2, "question_text": "Which SI unit measures force?", "options": {"A": "Newton", "B": "Joule", "C": "Watt", "D": "Pascal"}, "correct_answer": "A"},
                    {"question_id": 2, "question_type": "MCQ", "marks": 2, "question_text": "Which SI unit measures energy?", "options": {"A": "Volt", "B": "Joule", "C": "Ohm", "D": "Ampere"}, "correct_answer": "B"},
                ],
            },
            {
                "variant_index": 2,
                "questions": [
                    {"question_id": 1, "question_type": "MCQ", "marks": 2, "question_text": "Name the SI unit for force.", "options": {"A": "Newton", "B": "Joule", "C": "Watt", "D": "Pascal"}, "correct_answer": "A"},
                    {"question_id": 2, "question_type": "MCQ", "marks": 2, "question_text": "Name the SI unit for energy.", "options": {"A": "Volt", "B": "Joule", "C": "Ohm", "D": "Ampere"}, "correct_answer": "B"},
                ],
            },
        ]
        with patch("generation.services.tier_variant_engine.ParaphraseAndInversionService.generate_question_variants_map", return_value={}), \
             patch("generation.services.tier_variant_engine.VariantPaperBuilder.build_paper_variants", return_value=fake_bundles):
            res = self.client.post(
                f"/api/papers/{self.paper.id}/create-random-versions/",
                {"source_version_id": self.base_ver.id, "count": 2, "method": "paraphrased", "auto_finalize": True},
                format="json",
            )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["method"], "paraphrased")
        self.assertFalse(res.data["paraphrase_fallback"])
        self.assertEqual(res.data["count"], 2)

        # Fallback test when AI paraphraser raises
        paper2 = Paper.objects.create(title="Fallback Test", created_by=self.teacher, school=self.school, subjects=["Physics"])
        base2 = PaperVersion.objects.create(
            paper=paper2, version_label="Base", total_marks=Decimal("4.00"),
            status=VersionStatus.FINALIZED, question_snapshot=self.base_ver.question_snapshot,
        )
        with patch(
            "generation.services.tier_variant_engine.ParaphraseAndInversionService.generate_question_variants_map",
            side_effect=RuntimeError("AI unavailable"),
        ):
            fb = self.client.post(
                f"/api/papers/{paper2.id}/create-random-versions/",
                {"source_version_id": base2.id, "count": 2, "method": "paraphrased", "auto_finalize": True},
                format="json",
            )
        self.assertEqual(fb.status_code, 201)
        self.assertTrue(fb.data["paraphrase_fallback"])
        self.assertEqual(fb.data["method"], "shuffle")
        self.assertEqual(fb.data["count"], 2)
