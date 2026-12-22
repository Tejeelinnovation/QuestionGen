from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from content.models import (
    BankSource,
    Book,
    Chapter,
    Difficulty,
    LearnerLevel,
    Question,
    QuestionType,
    Topic,
    ValidationStatus,
)
from papers.models import Delivery, Paper, PaperVersion, VersionStatus
from schools.models import ClassSection, School
from users.capability_defaults import grant_student_defaults, grant_teacher_defaults
from users.models import TierRequest, TierRequestStatus, TierRequestType, User

# Minimal valid 1x1 PNG bytes
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


class CustomEvaluationPaperTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="Horizon High", validation_workflow_enabled=False)

        self.teacher = User.objects.create_user(
            username="teacher_h", password="pw", school=self.school, role="Teacher", primary_subject="Mathematics"
        )
        grant_teacher_defaults(self.teacher)

        self.class_10 = ClassSection.objects.create(
            school=self.school, standard=10, section="A", class_teacher=self.teacher
        )
        self.student = User.objects.create_user(
            username="stu_h", password="pw", school=self.school, role="Student", class_section=self.class_10, proficiency_tier=3
        )
        grant_student_defaults(self.student)

        self.book = Book.objects.create(title="Math 10", subject="Mathematics", grade="10")
        self.chapter = Chapter.objects.create(book=self.book, title="Triangles", chapter_order=1)
        self.topic = Topic.objects.create(chapter=self.chapter, name="Similarity")

        self.q_easy = Question.objects.create(
            topic=self.topic,
            question_text="Two triangles with equal angles are called?",
            question_type=QuestionType.SHORT_ANSWER,
            marks=Decimal("1.00"),
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            bank_source=BankSource.GLOBAL,
            correct_answer="Similar",
            validation_status=ValidationStatus.APPROVED,
        )
        # Existing tier-8 paper version snapshot
        p8 = Paper.objects.create(
            title="Tier 8 Geometry",
            created_by=self.teacher,
            school=self.school,
            chapter=self.chapter,
            subjects=["Mathematics"],
        )
        PaperVersion.objects.create(
            paper=p8,
            version_label="T8-S1",
            proficiency_tier=8,
            question_snapshot=[
                {
                    "id": 777,
                    "question_text": "Prove the ratio of areas of similar triangles.",
                    "question_type": "LONG_ANSWER",
                    "marks": 5,
                    "difficulty": "HARD",
                }
            ],
            total_marks=Decimal("5.00"),
            status=VersionStatus.FINALIZED,
        )

    def test_custom_diagram_upload_local_fallback_and_validation(self):
        self.client.force_authenticate(user=self.teacher)
        img = SimpleUploadedFile("tri.png", PNG_1X1, content_type="image/png")

        with patch("papers.custom_eval_api.GoogleDriveClient.is_configured", return_value=False):
            res = self.client.post(
                "/api/papers/custom-diagram-upload/",
                {"file": img, "subject": "Mathematics"},
                format="multipart",
            )
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.data["figure_id"].startswith("custom_diag_"))
        self.assertEqual(res.data["storage"], "local")
        self.assertIn("/api/papers/diagram-asset/", res.data["image_url"])

        # Bad mime type rejected
        bad = SimpleUploadedFile("note.txt", b"hello", content_type="text/plain")
        res_bad = self.client.post("/api/papers/custom-diagram-upload/", {"file": bad}, format="multipart")
        self.assertEqual(res_bad.status_code, 400)

    def test_all_tier_question_browser_mixes_bank_and_paper_versions(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get("/api/papers/all-tier-questions/?subject=Mathematics")
        self.assertEqual(res.status_code, 200)
        sources = {item["source"] for item in res.data["questions"]}
        self.assertIn("BANK", sources)
        self.assertIn("PAPER_VERSION", sources)
        tiers = {item["proficiency_tier"] for item in res.data["questions"]}
        self.assertIn(8, tiers)

        # Student forbidden
        self.client.force_authenticate(user=self.student)
        stu_res = self.client.get("/api/papers/all-tier-questions/")
        self.assertEqual(stu_res.status_code, 403)

    def test_custom_evaluation_paper_mixes_tiers_saves_to_bank_and_attaches_request(self):
        req = TierRequest.objects.create(
            student=self.student,
            school=self.school,
            class_section=self.class_10,
            subject="Mathematics",
            subject_key="mathematics",
            request_type=TierRequestType.HIGHER_TIER_CHALLENGE,
            status=TierRequestStatus.PENDING,
            current_tier=3,
            requested_tier=7,
            assigned_teacher=self.teacher,
            routing_source="CLASS_TEACHER",
        )

        self.client.force_authenticate(user=self.teacher)
        res = self.client.post(
            "/api/papers/custom-evaluation-paper/",
            {
                "title": "Challenge Eval — Math",
                "instructions": "Attempt all questions carefully.",
                "subject": "Mathematics",
                "chapter_id": self.chapter.id,
                "duration_minutes": 45,
                "target_tier": 7,
                "bank_questions": [
                    {
                        "question_id": self.q_easy.id,
                        "question_text": self.q_easy.question_text,
                        "question_type": "SHORT_ANSWER",
                        "marks": 1,
                        "difficulty": "EASY",
                        "proficiency_tier": 2,
                        "source": "BANK",
                    },
                    {
                        "question_id": 777,
                        "question_text": "Prove the ratio of areas of similar triangles.",
                        "question_type": "LONG_ANSWER",
                        "marks": 5,
                        "difficulty": "HARD",
                        "proficiency_tier": 8,
                        "source": "PAPER_VERSION",
                    },
                ],
                "custom_questions": [
                    {
                        "question_text": "Identify the labeled angle from the diagram.",
                        "question_type": "DIAGRAM_BASED",
                        "marks": 4,
                        "difficulty": "MEDIUM",
                        "figure_id": "custom_diag_abc123",
                        "image_caption": "Triangle ABC",
                        "correct_answer": "60 degrees",
                        "topic_id": self.topic.id,
                        "save_to_bank": True,
                    },
                    {
                        "question_text": "True or False: All congruent triangles are similar.",
                        "question_type": "TRUE_FALSE",
                        "marks": 2,
                        "difficulty": "EASY",
                        "correct_answer": "True",
                        "save_to_bank": False,
                    },
                ],
                "finalize": True,
                "deliver_to_student_id": self.student.id,
                "tier_request_id": req.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["question_count"], 4)
        self.assertEqual(res.data["total_marks"], 12.0)
        self.assertEqual(len(res.data["saved_bank_question_ids"]), 1)
        self.assertIsNotNone(res.data["delivery_id"])
        self.assertEqual(res.data["tier_request_status"], "IN_EVALUATION")

        # Bank question saved with TEACHER source and APPROVED (validation disabled school)
        saved_q = Question.objects.get(pk=res.data["saved_bank_question_ids"][0])
        self.assertEqual(saved_q.bank_source, BankSource.TEACHER)
        self.assertEqual(saved_q.validation_status, ValidationStatus.APPROVED)

        # Request updated & delivery linked
        req.refresh_from_db()
        self.assertEqual(req.status, TierRequestStatus.IN_EVALUATION)
        self.assertTrue(req.evaluation_deliveries.filter(pk=res.data["delivery_id"]).exists())

        # Student assigned to the delivery
        delivery = Delivery.objects.get(pk=res.data["delivery_id"])
        self.assertTrue(delivery.assigned_students.filter(pk=self.student.id).exists())
