from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from attempts.models import Attempt
from papers.models import Delivery, DeliveryMode, DeliveryStatus, Paper, PaperVersion, VersionStatus
from papers.publishing import PaperPublishingService
from schools.models import ClassSection, School
from users.capability_defaults import grant_student_defaults, grant_teacher_defaults
from users.models import User


class ExamSectionsAndOverviewApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="Section Test School")
        self.teacher = User.objects.create_user(
            username="sec_teacher", password="pw", school=self.school, role="Teacher", primary_subject="Science"
        )
        grant_teacher_defaults(self.teacher)
        self.cls = ClassSection.objects.create(
            school=self.school, standard=10, section="A", class_teacher=self.teacher
        )
        self.student = User.objects.create_user(
            username="sec_student", password="pw", school=self.school, role="Student", class_section=self.cls
        )
        grant_student_defaults(self.student)
        self.other_student = User.objects.create_user(
            username="sec_other", password="pw", school=self.school, role="Student", class_section=self.cls
        )
        grant_student_defaults(self.other_student)

        self.paper = Paper.objects.create(
            title="Gujarati Science Paper",
            instructions="",  # Blank -> should return clean default exam instructions
            created_by=self.teacher,
            school=self.school,
            subjects=["Science"],
            duration_minutes=90,
            specifications={"output_language": "gu"},
        )
        self.version = PaperVersion.objects.create(
            paper=self.paper,
            version_label="A",
            total_marks=Decimal("7.00"),
            status=VersionStatus.FINALIZED,
            constraints_used={"output_language": "gu"},
            question_snapshot=[
                {
                    "question_id": 1,
                    "question_text": "વેગનો એકમ શું છે?",
                    "question_text_en": "What is the unit of velocity?",
                    "question_type": "MCQ",
                    "marks": 1,
                    "options": {"A": "મી/સે", "B": "કિગ્રા"},
                    "options_en": {"A": "m/s", "B": "kg"},
                    "correct_answer": "A",
                    "diagram": {"image_url": "/media/diagrams/vel.png", "title": "Velocity Graph"},
                },
                {
                    "question_id": 2,
                    "question_text": "ન્યૂટનનો બીજો નિયમ લખો.",
                    "question_text_en": "State Newton's second law.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 2,
                    "correct_answer": "F = ma",
                },
                {
                    "question_id": 3,
                    "question_text": "ઉતાર પરથી પ્રશ્નનો જવાબ આપો.",
                    "question_text_en": "Answer based on the passage.",
                    "question_type": "LONG_ANSWER",
                    "marks": 4,
                    "case_study_passage": "એક કાર 20 m/s ની ઝડપે ચાલે છે.",
                    "correct_answer": "Detailed answer",
                },
            ],
        )
        self.delivery = Delivery.objects.create(
            paper_version=self.version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=self.teacher,
            target_class=self.cls,
        )
        self.delivery.assigned_students.add(self.student)

    def test_exam_overview_does_not_start_attempt_or_timer(self):
        self.client.force_authenticate(user=self.other_student)
        denied = self.client.get(f"/api/deliveries/{self.delivery.id}/exam-overview/")
        self.assertEqual(denied.status_code, 403)

        self.client.force_authenticate(user=self.student)
        res = self.client.get(f"/api/deliveries/{self.delivery.id}/exam-overview/")
        self.assertEqual(res.status_code, 200)
        # MUST NOT create Attempt row (timer must not start before student clicks Start Exam)
        self.assertEqual(Attempt.objects.count(), 0)

        data = res.data
        self.assertIsNone(data["existing_attempt_status"])
        self.assertTrue(data["default_instructions_used"])
        self.assertIn("Mark for Review", data["instructions"])
        self.assertEqual(data["output_language"], "gu")
        self.assertEqual(data["total_questions"], 3)
        self.assertEqual(data["total_marks"], 7.0)

        # Sections MUST match PaperPublishingService.compile_sections exactly
        pub_sections = PaperPublishingService().compile_sections(self.version)
        self.assertEqual(len(data["sections"]), len(pub_sections))
        self.assertEqual(
            [s["section_code"] for s in data["sections"]],
            [s.section_code for s in pub_sections],
        )
        # Bilingual Gujarati title included
        self.assertIn("વિભાગ A", data["sections"][0]["title"])

    def test_start_and_result_serializers_include_sections_diagrams_and_passages(self):
        self.client.force_authenticate(user=self.student)
        start_res = self.client.get(f"/api/deliveries/{self.delivery.id}/start/")
        self.assertEqual(start_res.status_code, 200)
        sdata = start_res.data
        self.assertEqual(len(sdata["sections"]), 3)
        self.assertTrue(sdata["default_instructions_used"])
        self.assertEqual(sdata["output_language"], "gu")

        q_by_id = {q["question_id"]: q for q in sdata["questions"]}
        self.assertEqual(q_by_id[1]["diagram"]["image_url"], "/media/diagrams/vel.png")
        self.assertEqual(q_by_id[1]["section_code"], "A")
        self.assertEqual(q_by_id[3]["case_study_passage"], "એક કાર 20 m/s ની ઝડપે ચાલે છે.")
        # Security: correct_answer must NEVER leak during live sitting
        self.assertNotIn("correct_answer", q_by_id[1])
        self.assertNotIn("correct_answer_en", q_by_id[1])

        # Overview now reports existing IN_PROGRESS attempt so refresh skips pre-exam screen
        ov_res = self.client.get(f"/api/deliveries/{self.delivery.id}/exam-overview/")
        self.assertEqual(ov_res.status_code, 200)
        self.assertEqual(ov_res.data["existing_attempt_status"], "IN_PROGRESS")
        self.assertEqual(ov_res.data["existing_attempt_id"], sdata["attempt_id"])

        # Submit attempt, then verify teacher grading endpoint exposes instructions + sections
        attempt_id = sdata["attempt_id"]
        sub_res = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(sub_res.status_code, 200)
        self.client.force_authenticate(user=self.teacher)
        tres = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(tres.status_code, 200)
        self.assertEqual(len(tres.data["sections"]), 3)
        self.assertTrue(tres.data["instructions"])
        ta_by_id = {a["question_id"]: a for a in tres.data["answers"]}
        self.assertEqual(ta_by_id[1]["section_code"], "A")
        self.assertEqual(ta_by_id[3]["section_code"], tres.data["sections"][2]["section_code"])
