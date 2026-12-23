"""
Tests for the attempts app.

Covers:
1. Student starts attempt for assigned ONLINE delivery (creates Attempt + blank answers, logs audit)
2. Attempt start is idempotent (resuming returns existing attempt, no duplicate)
3. PRINT mode delivery rejects attempt start (400)
4. Unassigned student cannot start attempt (403)
5. Time window enforcement (available_from / available_until)
6. Incremental answer saving (PATCH student_response while IN_PROGRESS)
7. Other student cannot modify answers (403)
8. Cannot modify answers on submitted attempt (400)
9. Double submit protection (400 on second submit)
10. Auto-grading of MCQ questions (correct vs incorrect)
11. Short/long answers remain pending manual review (status SUBMITTED)
12. Pure MCQ paper becomes EVALUATED directly on submit
13. Student result view scoping (student sees own, cannot see others)
14. Teacher result view scoping (teacher sees delivery they created, other teacher cannot)
15. Delivery roster results endpoint (teacher view, student 403)
16. Teacher manual grading (updates score, transitions to EVALUATED, logs audit)
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from content.models import Book, Chapter, Difficulty, LearnerLevel, Question, QuestionType, Topic
from core.models import AuditLog
from papers.models import Delivery, DeliveryMode, DeliveryStatus, Paper, PaperVersion, VersionStatus
from schools.models import School
from users.capability_defaults import (
    grant_school_admin_defaults,
    grant_student_defaults,
    grant_super_admin_defaults,
    grant_teacher_defaults,
)
from users.models import User
from .models import Answer, Attempt, AttemptStatus


class AttemptsWorkflowTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        # Create schools
        cls.school_a = School.objects.create(name="St. Jude Academy")

        # Create Admins & Teachers
        cls.super_admin = User.objects.create_user(
            username="super_admin", password="password123", email="sa@system.org"
        )
        grant_super_admin_defaults(cls.super_admin)

        cls.school_admin = User.objects.create_user(
            username="school_admin", password="password123", email="admin@stjude.org", school=cls.school_a
        )
        grant_school_admin_defaults(cls.school_admin, granted_by=cls.super_admin)

        cls.teacher_1 = User.objects.create_user(
            username="teacher_1",
            password="password123",
            email="teacher1@stjude.org",
            school=cls.school_a,
            created_by=cls.school_admin,
        )
        grant_teacher_defaults(cls.teacher_1, granted_by=cls.school_admin)

        cls.teacher_2 = User.objects.create_user(
            username="teacher_2",
            password="password123",
            email="teacher2@stjude.org",
            school=cls.school_a,
            created_by=cls.school_admin,
        )
        grant_teacher_defaults(cls.teacher_2, granted_by=cls.school_admin)

        # Students
        cls.student_1 = User.objects.create_user(
            username="student_1",
            password="password123",
            email="student1@stjude.org",
            school=cls.school_a,
            created_by=cls.teacher_1,
        )
        grant_student_defaults(cls.student_1, granted_by=cls.teacher_1)

        cls.student_2 = User.objects.create_user(
            username="student_2",
            password="password123",
            email="student2@stjude.org",
            school=cls.school_a,
            created_by=cls.teacher_1,
        )
        grant_student_defaults(cls.student_2, granted_by=cls.teacher_1)

        cls.student_unassigned = User.objects.create_user(
            username="student_unassigned",
            password="password123",
            email="unassigned@stjude.org",
            school=cls.school_a,
            created_by=cls.teacher_2,
        )
        grant_student_defaults(cls.student_unassigned, granted_by=cls.teacher_2)

        # Content
        cls.book = Book.objects.create(
            title="Science 10", subject="Science", grade="10", publisher="NCERT", is_active=True
        )
        cls.chapter = Chapter.objects.create(book=cls.book, title="Chemical Reactions", chapter_order=1)
        cls.topic = Topic.objects.create(chapter=cls.chapter, name="Types of Reactions")

        # Questions
        # Q1: MCQ (2 marks)
        cls.q1 = Question.objects.create(
            topic=cls.topic,
            question_text="Which gas is released during photosynthesis?",
            question_type=QuestionType.MCQ,
            marks=2,
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            options={"A": "Nitrogen", "B": "Oxygen", "C": "Carbon Dioxide"},
            correct_answer="B",
            is_active=True,
        )
        # Q2: SHORT_ANSWER (3 marks)
        cls.q2 = Question.objects.create(
            topic=cls.topic,
            question_text="Define an exothermic reaction with an example.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=3,
            difficulty=Difficulty.MEDIUM,
            learner_level=LearnerLevel.INTERMEDIATE,
            options=None,
            correct_answer="Reactions that release heat. Example: respiration.",
            is_active=True,
        )
        # Q3: MCQ (1 mark)
        cls.q3 = Question.objects.create(
            topic=cls.topic,
            question_text="What is the chemical formula for rust?",
            question_type=QuestionType.MCQ,
            marks=1,
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            options={"A": "Fe2O3", "B": "FeO", "C": "Fe3O4"},
            correct_answer="A",
            is_active=True,
        )

        # Paper and Version
        cls.paper = Paper.objects.create(
            title="Science Test 1",
            instructions="Answer all questions.",
            created_by=cls.teacher_1,
            school=cls.school_a,
            chapter=cls.chapter,
            status="FINALIZED",
        )

        cls.version_mixed = PaperVersion.objects.create(
            paper=cls.paper,
            version_label="A",
            question_snapshot=[
                {
                    "question_id": cls.q1.id,
                    "question_text": cls.q1.question_text,
                    "question_type": cls.q1.question_type,
                    "marks": 2.0,
                    "options": cls.q1.options,
                    "correct_answer": cls.q1.correct_answer,
                },
                {
                    "question_id": cls.q2.id,
                    "question_text": cls.q2.question_text,
                    "question_type": cls.q2.question_type,
                    "marks": 3.0,
                    "options": None,
                    "correct_answer": cls.q2.correct_answer,
                },
            ],
            status=VersionStatus.FINALIZED,
        )

        cls.version_pure_mcq = PaperVersion.objects.create(
            paper=cls.paper,
            version_label="B",
            question_snapshot=[
                {
                    "question_id": cls.q1.id,
                    "question_text": cls.q1.question_text,
                    "question_type": cls.q1.question_type,
                    "marks": 2.0,
                    "options": cls.q1.options,
                    "correct_answer": cls.q1.correct_answer,
                },
                {
                    "question_id": cls.q3.id,
                    "question_text": cls.q3.question_text,
                    "question_type": cls.q3.question_type,
                    "marks": 1.0,
                    "options": cls.q3.options,
                    "correct_answer": cls.q3.correct_answer,
                },
            ],
            status=VersionStatus.FINALIZED,
        )

        # Deliveries
        cls.online_delivery = Delivery.objects.create(
            paper_version=cls.version_mixed,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=cls.teacher_1,
        )
        cls.online_delivery.assigned_students.set([cls.student_1, cls.student_2])

        cls.print_delivery = Delivery.objects.create(
            paper_version=cls.version_mixed,
            mode=DeliveryMode.PRINT,
            status=DeliveryStatus.ACTIVE,
            created_by=cls.teacher_1,
        )

    # ------------------------------------------------------------------
    # 1. Attempt Start & Question Representation
    # ------------------------------------------------------------------

    def test_student_starts_online_attempt_creates_attempt_and_blank_answers(self):
        self.client.force_authenticate(user=self.student_1)
        res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], AttemptStatus.IN_PROGRESS)
        self.assertEqual(Decimal(str(res.data["total_marks"])), Decimal("5.00"))
        self.assertEqual(len(res.data["questions"]), 2)

        # Verify correct_answer is NOT revealed in start response
        for q in res.data["questions"]:
            self.assertNotIn("correct_answer", q)

        # Verify DB Attempt and Answers
        attempt = Attempt.objects.get(delivery=self.online_delivery, student=self.student_1)
        self.assertEqual(attempt.status, AttemptStatus.IN_PROGRESS)
        self.assertEqual(attempt.answers.count(), 2)

        # Verify AuditLog
        audit_entry = AuditLog.objects.filter(action="attempt.started", target_id=str(attempt.id)).first()
        self.assertIsNotNone(audit_entry)

    # ------------------------------------------------------------------
    # 2. Idempotent Start / Resume
    # ------------------------------------------------------------------

    def test_attempt_start_is_idempotent_resume(self):
        self.client.force_authenticate(user=self.student_1)

        # First call
        res1 = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        attempt_id_1 = res1.data["attempt_id"]

        # Second call
        res2 = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        attempt_id_2 = res2.data["attempt_id"]

        self.assertEqual(attempt_id_1, attempt_id_2)
        self.assertEqual(Attempt.objects.filter(delivery=self.online_delivery, student=self.student_1).count(), 1)

    # ------------------------------------------------------------------
    # 3. PRINT Mode Rejection
    # ------------------------------------------------------------------

    def test_print_mode_delivery_rejects_attempt_start(self):
        self.client.force_authenticate(user=self.student_1)
        res = self.client.get(f"/api/deliveries/{self.print_delivery.id}/start/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("ONLINE", res.data["detail"])

    # ------------------------------------------------------------------
    # 4. Unassigned Student Rejection
    # ------------------------------------------------------------------

    def test_unassigned_student_cannot_start_attempt(self):
        self.client.force_authenticate(user=self.student_unassigned)
        res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------
    # 5. Availability Time Window
    # ------------------------------------------------------------------

    def test_attempt_outside_available_window_rejected(self):
        # Delivery in future
        future_delivery = Delivery.objects.create(
            paper_version=self.version_mixed,
            mode=DeliveryMode.ONLINE,
            available_from=timezone.now() + timedelta(days=1),
            created_by=self.teacher_1,
        )
        future_delivery.assigned_students.set([self.student_1])

        self.client.force_authenticate(user=self.student_1)
        res = self.client.get(f"/api/deliveries/{future_delivery.id}/start/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not available yet", res.data["detail"])

        # Expired delivery
        past_delivery = Delivery.objects.create(
            paper_version=self.version_mixed,
            mode=DeliveryMode.ONLINE,
            available_until=timezone.now() - timedelta(days=1),
            created_by=self.teacher_1,
        )
        past_delivery.assigned_students.set([self.student_1])

        res2 = self.client.get(f"/api/deliveries/{past_delivery.id}/start/")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("expired", res2.data["detail"])

    # ------------------------------------------------------------------
    # 6. Incremental Answer Saving
    # ------------------------------------------------------------------

    def test_student_can_save_answer_incrementally(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # Save answer for Q1
        patch_res = self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q1.id}/",
            {"student_response": "B"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["student_response"], "B")

        ans = Answer.objects.get(attempt_id=attempt_id, question_id=self.q1.id)
        self.assertEqual(ans.student_response, "B")

    # ------------------------------------------------------------------
    # 7. Student Isolation on Answer Saving
    # ------------------------------------------------------------------

    def test_other_student_cannot_modify_answer(self):
        # Student 1 starts attempt
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # Student 2 tries to modify Student 1's answer
        self.client.force_authenticate(user=self.student_2)
        res = self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q1.id}/",
            {"student_response": "A"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------
    # 8. Modifying Submitted Attempt Blocked
    # ------------------------------------------------------------------

    def test_cannot_modify_answer_on_submitted_attempt(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # Submit attempt
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # Try to modify answer
        res = self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q1.id}/",
            {"student_response": "C"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    # ------------------------------------------------------------------
    # 9. Double Submit Protection
    # ------------------------------------------------------------------

    def test_submit_double_submit_protection(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # First submit -> succeeds
        res1 = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # Second submit -> fails with 400
        res2 = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already been submitted", res2.data["detail"])

    # ------------------------------------------------------------------
    # 10. Auto-Grading of MCQ Questions
    # ------------------------------------------------------------------

    def test_auto_grading_mcq_correct_and_incorrect(self):
        # Delivery with version_pure_mcq (Q1: 2 marks, ans B; Q3: 1 mark, ans A)
        delivery = Delivery.objects.create(
            paper_version=self.version_pure_mcq,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=self.teacher_1,
        )
        delivery.assigned_students.set([self.student_1])

        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # Student answers: Q1="B" (correct), Q3="C" (incorrect, correct is A)
        self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q1.id}/",
            {"student_response": "B"},
            format="json",
        )
        self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q3.id}/",
            {"student_response": "C"},
            format="json",
        )

        submit_res = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(submit_res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(submit_res.data["score"])), Decimal("2.00"))

        ans_q1 = Answer.objects.get(attempt_id=attempt_id, question_id=self.q1.id)
        self.assertTrue(ans_q1.is_correct)
        self.assertEqual(ans_q1.marks_awarded, Decimal("2.00"))

        ans_q3 = Answer.objects.get(attempt_id=attempt_id, question_id=self.q3.id)
        self.assertFalse(ans_q3.is_correct)
        self.assertEqual(ans_q3.marks_awarded, Decimal("0.00"))

    # ------------------------------------------------------------------
    # 11. Short & Long Answers Pending Manual Review
    # ------------------------------------------------------------------

    def test_short_and_long_answer_pending_manual_review_and_status_submitted(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # Answer Q1 (MCQ) correct, Q2 (SHORT_ANSWER) with some text
        self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q1.id}/",
            {"student_response": "B"},
            format="json",
        )
        self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q2.id}/",
            {"student_response": "Heat is given out during reaction."},
            format="json",
        )

        submit_res = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(submit_res.status_code, status.HTTP_200_OK)
        self.assertEqual(submit_res.data["status"], AttemptStatus.SUBMITTED)
        self.assertEqual(Decimal(str(submit_res.data["score"])), Decimal("2.00"))

        ans_q2 = Answer.objects.get(attempt_id=attempt_id, question_id=self.q2.id)
        self.assertIsNone(ans_q2.is_correct)
        self.assertIsNone(ans_q2.marks_awarded)

    # ------------------------------------------------------------------
    # 12. Pure MCQ Paper Transitions to EVALUATED Directly
    # ------------------------------------------------------------------

    def test_pure_mcq_paper_evaluates_directly_on_submit(self):
        delivery = Delivery.objects.create(
            paper_version=self.version_pure_mcq,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=self.teacher_1,
        )
        delivery.assigned_students.set([self.student_1])

        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        submit_res = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(submit_res.status_code, status.HTTP_200_OK)
        self.assertEqual(submit_res.data["status"], AttemptStatus.EVALUATED)

    # ------------------------------------------------------------------
    # 13. Student View Result Scoping
    # ------------------------------------------------------------------

    def test_student_views_own_result_and_cannot_view_others(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # Student 1 views own result
        res = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(res.data["score"])), Decimal("0.00"))
        self.assertEqual(len(res.data["answers"]), 2)

        # Student 2 tries to view Student 1's result -> 403 Forbidden
        self.client.force_authenticate(user=self.student_2)
        res_other = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(res_other.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------
    # 14. Teacher View Result Scoping
    # ------------------------------------------------------------------

    def test_teacher_views_result_for_delivery_they_created(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # Teacher 1 (creator of delivery) can view
        self.client.force_authenticate(user=self.teacher_1)
        res_t1 = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(res_t1.status_code, status.HTTP_200_OK)
        self.assertEqual(res_t1.data["student_username"], "student_1")
        # Teacher view includes grading aids
        self.assertIn("needs_grading", res_t1.data["answers"][1])

        # Teacher 2 (different teacher) cannot view
        self.client.force_authenticate(user=self.teacher_2)
        res_t2 = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(res_t2.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------
    # 15. Delivery Roster Endpoint
    # ------------------------------------------------------------------

    def test_delivery_results_roster_endpoint(self):
        # Student 1 submits attempt
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # Teacher 1 views roster
        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/results/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["total_students_assigned"], 2)
        self.assertEqual(res.data["attempts_count"], 1)
        self.assertEqual(len(res.data["attempts"]), 1)
        self.assertEqual(res.data["attempts"][0]["student_username"], "student_1")

        # Student cannot access delivery roster
        self.client.force_authenticate(user=self.student_1)
        res_student = self.client.get(f"/api/deliveries/{self.online_delivery.id}/results/")
        self.assertEqual(res_student.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------
    # 16. Manual Grading Flow
    # ------------------------------------------------------------------

    def test_teacher_manual_grading_updates_score_and_transitions_to_evaluated(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # Q1 MCQ answer = B (correct, 2 marks)
        self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q1.id}/",
            {"student_response": "B"},
            format="json",
        )
        # Q2 Short answer
        self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{self.q2.id}/",
            {"student_response": "Reactions that give off heat."},
            format="json",
        )
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        attempt = Attempt.objects.get(id=attempt_id)
        self.assertEqual(attempt.status, AttemptStatus.SUBMITTED)
        self.assertEqual(attempt.score, Decimal("2.00"))

        # Teacher 1 manually grades Q2 (out of 3 marks, awards 2.5)
        self.client.force_authenticate(user=self.teacher_1)
        grade_res = self.client.post(
            f"/api/attempts/{attempt_id}/answers/{self.q2.id}/grade/",
            {"marks_awarded": 2.5, "is_correct": True},
            format="json",
        )
        self.assertEqual(grade_res.status_code, status.HTTP_200_OK)
        self.assertEqual(grade_res.data["marks_awarded"], 2.5)
        self.assertEqual(grade_res.data["attempt_score"], 4.5)
        self.assertEqual(grade_res.data["attempt_status"], AttemptStatus.EVALUATED)

        # Verify DB attempt state
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, AttemptStatus.EVALUATED)
        self.assertEqual(attempt.score, Decimal("4.50"))

        # Verify AuditLog
        audit_entry = AuditLog.objects.filter(action="answer.graded").first()
        self.assertIsNotNone(audit_entry)
        self.assertEqual(audit_entry.user, self.teacher_1)

    # ------------------------------------------------------------------
    # 17. Start Attempt on Already Submitted Test Returns attempt_id
    # ------------------------------------------------------------------

    def test_start_attempt_already_submitted_returns_attempt_id(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # Try to start/resume again
        retry_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        self.assertEqual(retry_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(retry_res.data["detail"], "You have already submitted this test.")
        self.assertEqual(retry_res.data["attempt_id"], attempt_id)
        self.assertEqual(retry_res.data["status"], AttemptStatus.SUBMITTED)

    # ------------------------------------------------------------------
    # 18. Delivery List and Detail Includes my_attempt as Single Source of Truth
    # ------------------------------------------------------------------

    def test_delivery_list_and_detail_includes_my_attempt_for_student(self):
        self.client.force_authenticate(user=self.student_1)

        # Before starting: my_attempt should be None
        list_res = self.client.get("/api/deliveries/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        delivery_data = next(d for d in list_res.data if d["id"] == self.online_delivery.id)
        self.assertIsNone(delivery_data["my_attempt"])

        # Start attempt and submit
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # In-progress: my_attempt should have status IN_PROGRESS
        list_res = self.client.get("/api/deliveries/")
        delivery_data = next(d for d in list_res.data if d["id"] == self.online_delivery.id)
        self.assertIsNotNone(delivery_data["my_attempt"])
        self.assertEqual(delivery_data["my_attempt"]["id"], attempt_id)
        self.assertEqual(delivery_data["my_attempt"]["status"], AttemptStatus.IN_PROGRESS)

        # Submit
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # After submission: my_attempt status should be SUBMITTED
        detail_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/")
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(detail_res.data["my_attempt"])
        self.assertEqual(detail_res.data["my_attempt"]["id"], attempt_id)
        self.assertEqual(detail_res.data["my_attempt"]["status"], AttemptStatus.SUBMITTED)
        self.assertIn("score", detail_res.data["my_attempt"])
        self.assertIn("max_score", detail_res.data["my_attempt"])

    # ------------------------------------------------------------------
    # 19. Proctoring Warning Recording & Result Evaluation Gating
    # ------------------------------------------------------------------

    def test_proctoring_warning_and_result_gating(self):
        self.client.force_authenticate(user=self.student_1)
        start_res = self.client.get(f"/api/deliveries/{self.online_delivery.id}/start/")
        attempt_id = start_res.data["attempt_id"]

        # 1. Post proctoring warning
        warn_res = self.client.post(
            f"/api/attempts/{attempt_id}/proctoring-warning/",
            {"event_type": "TAB_SWITCH", "details": "Switched tabs during active exam."},
            format="json",
        )
        self.assertEqual(warn_res.status_code, status.HTTP_200_OK)
        self.assertEqual(warn_res.data["warning_count"], 1)

        # Post second warning
        warn_res2 = self.client.post(
            f"/api/attempts/{attempt_id}/proctoring-warning/",
            {"event_type": "WINDOW_BLUR", "details": "Window lost focus."},
            format="json",
        )
        self.assertEqual(warn_res2.status_code, status.HTTP_200_OK)
        self.assertEqual(warn_res2.data["warning_count"], 2)

        # Verify audit log
        audit_warn = AuditLog.objects.filter(action="exam.proctoring_warning", target_id=str(attempt_id)).count()
        self.assertEqual(audit_warn, 2)

        # 2. Submit attempt (has subjective questions, status SUBMITTED)
        self.client.post(f"/api/attempts/{attempt_id}/submit/")

        # 3. Student views result -> is_evaluation_pending should be True
        res = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data["is_evaluation_pending"])
        self.assertIsNotNone(res.data["evaluation_message"])
        self.assertEqual(res.data["warning_count"], 2)


class ExamEvaluationEngineTests(TestCase):
    """Unit tests for ExamEvaluationEngine."""

    def setUp(self):
        from attempts.evaluator import ExamEvaluationEngine
        self.engine = ExamEvaluationEngine()

    def test_mcq_letter_match(self):
        snap = {
            "question_type": "MCQ",
            "marks": 2.0,
            "correct_answer": "B",
            "options": {"A": "10", "B": "20", "C": "30", "D": "40"},
        }
        res = self.engine.evaluate_answer(snap, "B")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("2.0"))
        self.assertEqual(res.matched_rule, "MCQ_LETTER")

    def test_mcq_option_text_match(self):
        snap = {
            "question_type": "MCQ",
            "marks": 1.0,
            "correct_answer": "C",
            "options": {"A": "Nitrogen", "B": "Hydrogen", "C": "Oxygen", "D": "Argon"},
        }
        res = self.engine.evaluate_answer(snap, "Oxygen")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("1.0"))
        self.assertEqual(res.matched_rule, "MCQ_TEXT")

    def test_numerical_tolerance_match(self):
        snap = {
            "question_type": "SHORT_ANSWER",
            "marks": 3.0,
            "correct_answer": "9.8 m/s^2",
        }
        # Student answers 9.80
        res = self.engine.evaluate_answer(snap, "9.80 m/s^2")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("3.0"))
        self.assertEqual(res.matched_rule, "NUMERICAL_UNIT")

    def test_canonical_text_match(self):
        snap = {
            "question_type": "SHORT_ANSWER",
            "marks": 2.0,
            "correct_answer": "Photosynthesis",
        }
        res = self.engine.evaluate_answer(snap, "photosynthesis")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("2.0"))
        self.assertEqual(res.matched_rule, "CANONICAL_TEXT")

    def test_negative_marking_penalty(self):
        snap = {
            "question_type": "MCQ",
            "marks": 4.0,
            "correct_answer": "A",
            "options": {"A": "True", "B": "False"},
        }
        # Penalty 1.0 mark for wrong answer
        res = self.engine.evaluate_answer(snap, "B", negative_marking_penalty=1.0)
        self.assertFalse(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("-1.0"))


class DeliveryProctoringAndBatchEvaluationTests(TestCase):
    """Integration tests for Proctoring Reports and Batch Evaluation."""

    @classmethod
    def setUpTestData(cls):
        from users.models import User, Capability, CapabilityName
        from schools.models import School
        from content.models import Book, Chapter, Topic, Question
        from papers.models import Paper, PaperVersion, Delivery, DeliveryMode, DeliveryStatus
        from attempts.models import Attempt, Answer, AttemptStatus

        for cap in CapabilityName.values:
            Capability.objects.get_or_create(name=cap)

        cls.school = School.objects.create(name="Apex International")
        cls.teacher = User.objects.create_user(
            username="test_teacher",
            email="teacher@apex.edu",
            password="pass",
            role="Teacher",
            school=cls.school,
        )
        grant_teacher_defaults(cls.teacher)

        cls.student = User.objects.create_user(
            username="student_101",
            email="s101@apex.edu",
            password="pass",
            role="Student",
            school=cls.school,
        )
        grant_student_defaults(cls.student)

        cls.book = Book.objects.create(title="Physics 10", subject="Physics", grade="10")
        cls.chapter = Chapter.objects.create(book=cls.book, title="Optics", chapter_order=1)
        cls.topic = Topic.objects.create(chapter=cls.chapter, name="Lenses")

        cls.paper = Paper.objects.create(
            title="Optics Unit Test",
            created_by=cls.teacher,
            school=cls.school,
            chapter=cls.chapter,
            duration_minutes=60,
        )
        cls.version = PaperVersion.objects.create(
            paper=cls.paper,
            version_label="A",
            total_marks=5.0,
            question_snapshot=[
                {
                    "question_id": 1,
                    "question_text": "What is the focal length of a plane mirror?",
                    "question_type": "MCQ",
                    "marks": 2.0,
                    "correct_answer": "B",
                    "options": {"A": "Zero", "B": "Infinity", "C": "10 cm", "D": "1 cm"},
                },
                {
                    "question_id": 2,
                    "question_text": "Calculate power of lens with f = 0.5 m",
                    "question_type": "SHORT_ANSWER",
                    "marks": 3.0,
                    "correct_answer": "2 Dioptre",
                },
            ],
        )
        cls.delivery = Delivery.objects.create(
            paper_version=cls.version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=cls.teacher,
        )
        cls.delivery.assigned_students.add(cls.student)

        # Create an attempt with a warning log
        cls.attempt = Attempt.objects.create(
            delivery=cls.delivery,
            student=cls.student,
            status=AttemptStatus.SUBMITTED,
            warning_count=2,
            proctoring_logs=[
                {"action": "tab_switch", "timestamp": "2026-10-21T10:00:00Z"},
                {"action": "window_blur", "timestamp": "2026-10-21T10:05:00Z"},
            ],
            score=Decimal("2.00"),
            max_score=Decimal("5.00"),
        )
        Answer.objects.create(
            attempt=cls.attempt,
            question_id=1,
            question_snapshot=cls.version.question_snapshot[0],
            student_response="Infinity",  # Tests text match for MCQ!
        )
        Answer.objects.create(
            attempt=cls.attempt,
            question_id=2,
            question_snapshot=cls.version.question_snapshot[1],
            student_response="2.0 D",  # Tests numerical match!
        )

    def test_proctoring_report_endpoint(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.teacher)
        res = client.get(f"/api/deliveries/{self.delivery.id}/proctoring-report/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["delivery_id"], self.delivery.id)
        self.assertEqual(res.data["total_attempts"], 1)
        self.assertEqual(res.data["anomaly_summary"]["tab_switches"], 1)
        self.assertEqual(len(res.data["student_roster"]), 1)
        self.assertEqual(res.data["student_roster"][0]["warning_count"], 2)

    def test_batch_evaluate_endpoint(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.teacher)
        res = client.post(f"/api/deliveries/{self.delivery.id}/batch-evaluate/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["evaluated_attempts_count"], 1)
        stats = res.data["statistics"]
        self.assertGreater(stats["highest_score"], 0)
        self.assertEqual(stats["total_attempts"], 1)


class ClassroomGradebookExportTests(TestCase):
    """
    Test suite for Classroom Gradebook (.xlsx) Excel export.
    """

    @classmethod
    def setUpTestData(cls):
        import openpyxl
        from schools.models import ClassSection

        cls.school = School.objects.create(name="St. Xavier High School")
        cls.section = ClassSection.objects.create(
            school=cls.school,
            standard=10,
            section="A",
            max_students=40,
        )

        cls.teacher = User.objects.create_user(
            username="teacher_sharma",
            first_name="Ramesh",
            last_name="Sharma",
            email="sharma@stxavier.edu",
            password="pass",
            role="Teacher",
            school=cls.school,
        )
        grant_teacher_defaults(cls.teacher)

        # Student 1: Appeared and scored
        cls.student1 = User.objects.create_user(
            username="student_aarav",
            first_name="Aarav",
            last_name="Patel",
            email="aarav@stxavier.edu",
            password="pass",
            role="Student",
            school=cls.school,
            roll_number="101",
            gr_number="GR-2024-001",
            class_section=cls.section,
        )
        grant_student_defaults(cls.student1)

        # Student 2: Absent / did not sit
        cls.student2 = User.objects.create_user(
            username="student_rohan",
            first_name="Rohan",
            last_name="Verma",
            email="rohan@stxavier.edu",
            password="pass",
            role="Student",
            school=cls.school,
            roll_number="102",
            gr_number="GR-2024-002",
            class_section=cls.section,
        )
        grant_student_defaults(cls.student2)

        cls.book = Book.objects.create(title="Math 10", subject="Mathematics", grade="10")
        cls.chapter = Chapter.objects.create(book=cls.book, title="Algebra", chapter_order=1)
        cls.topic = Topic.objects.create(chapter=cls.chapter, name="Quadratic")

        cls.paper = Paper.objects.create(
            title="Class 10 Math Midterm",
            created_by=cls.teacher,
            school=cls.school,
            chapter=cls.chapter,
            duration_minutes=90,
        )
        cls.version = PaperVersion.objects.create(
            paper=cls.paper,
            version_label="A",
            total_marks=10.0,
            question_snapshot=[
                {
                    "question_id": 1,
                    "question_text": "Find roots of x^2 - 4 = 0",
                    "question_type": "MCQ",
                    "marks": 4.0,
                    "correct_answer": "A",
                    "options": {"A": "+-2", "B": "+-4", "C": "0", "D": "2"},
                },
                {
                    "question_id": 2,
                    "question_text": "Derive quadratic formula",
                    "question_type": "LONG_ANSWER",
                    "marks": 6.0,
                    "correct_answer": "Detailed steps",
                },
            ],
        )
        cls.delivery = Delivery.objects.create(
            paper_version=cls.version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=cls.teacher,
            target_class=cls.section,
        )
        cls.delivery.assigned_students.add(cls.student1, cls.student2)

        # Create evaluated attempt for student 1
        cls.attempt1 = Attempt.objects.create(
            delivery=cls.delivery,
            student=cls.student1,
            status=AttemptStatus.EVALUATED,
            score=Decimal("8.00"),
            max_score=Decimal("10.00"),
        )
        Answer.objects.create(
            attempt=cls.attempt1,
            question_id=1,
            question_snapshot=cls.version.question_snapshot[0],
            student_response="A",
            is_correct=True,
            marks_awarded=Decimal("4.00"),
        )
        Answer.objects.create(
            attempt=cls.attempt1,
            question_id=2,
            question_snapshot=cls.version.question_snapshot[1],
            student_response="x = (-b +- sqrt(b^2-4ac))/2a",
            is_correct=True,
            marks_awarded=Decimal("4.00"),
        )

    def test_gradebook_export_service_structure(self):
        import openpyxl
        import io
        from .gradebook_export import GradebookExcelExportService

        service = GradebookExcelExportService(self.delivery, sort_by="roll_number")
        xlsx_bytes = service.generate()

        self.assertIsInstance(xlsx_bytes, bytes)
        self.assertGreater(len(xlsx_bytes), 1000)

        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        self.assertIn("Gradebook", wb.sheetnames)
        ws = wb["Gradebook"]

        # Check title banner
        self.assertIn("ST. XAVIER HIGH SCHOOL", str(ws["A1"].value))

        # Check headers at row 9
        row9_vals = [ws.cell(row=9, column=col).value for col in range(1, 13)]
        self.assertIn("S.No.", row9_vals[0])
        self.assertIn("Roll No.", row9_vals[1])
        self.assertIn("Student Name", row9_vals[3])
        self.assertIn("MCQ Marks (4)", row9_vals[5])
        self.assertIn("Descriptive (6)", row9_vals[6])
        self.assertIn("Total Marks (10)", row9_vals[7])

        # Check student 1 (Aarav Patel)
        row10_vals = [ws.cell(row=10, column=col).value for col in range(1, 13)]
        self.assertEqual(row10_vals[1], "101")
        self.assertEqual(row10_vals[3], "Aarav Patel")
        self.assertEqual(row10_vals[4], "Evaluated")
        self.assertEqual(row10_vals[5], 4.0)  # MCQ
        self.assertEqual(row10_vals[6], 4.0)  # Desc
        self.assertEqual(row10_vals[7], 8.0)  # Total
        self.assertEqual(row10_vals[10], "A")  # Grade 80% is A

        # Check student 2 (Rohan Verma - Absent)
        row11_vals = [ws.cell(row=11, column=col).value for col in range(1, 13)]
        self.assertEqual(row11_vals[1], "102")
        self.assertEqual(row11_vals[3], "Rohan Verma")
        self.assertEqual(row11_vals[4], "Absent")
        self.assertEqual(row11_vals[10], "AB")

    def test_gradebook_export_api_endpoint(self):
        from rest_framework.test import APIClient
        client = APIClient()

        # Unauthenticated request fails
        res_anon = client.get(f"/api/deliveries/{self.delivery.id}/export-gradebook/")
        self.assertEqual(res_anon.status_code, 401)

        # Student request is forbidden
        client.force_authenticate(user=self.student1)
        res_student = client.get(f"/api/deliveries/{self.delivery.id}/export-gradebook/")
        self.assertEqual(res_student.status_code, 403)

        # Teacher gets .xlsx download
        client.force_authenticate(user=self.teacher)
        res = client.get(f"/api/deliveries/{self.delivery.id}/export-gradebook/?sort_by=score")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertTrue(res["Content-Disposition"].startswith("attachment; filename=\"Gradebook_"))


class StudentScorecardPdfExportTests(TestCase):
    """
    Test suite for Student Scorecard (.pdf) ReportLab export.
    """

    @classmethod
    def setUpTestData(cls):
        from schools.models import ClassSection

        cls.school = School.objects.create(name="St. Xavier High School")
        cls.section = ClassSection.objects.create(
            school=cls.school,
            standard=10,
            section="A",
            max_students=40,
        )

        cls.teacher = User.objects.create_user(
            username="teacher_kapoor",
            first_name="Vikram",
            last_name="Kapoor",
            email="kapoor@stxavier.edu",
            password="pass",
            role="Teacher",
            school=cls.school,
        )
        grant_teacher_defaults(cls.teacher)

        # Student 1: Appeared and evaluated
        cls.student1 = User.objects.create_user(
            username="student_ananya",
            first_name="Ananya",
            last_name="Iyer",
            email="ananya@stxavier.edu",
            password="pass",
            role="Student",
            school=cls.school,
            roll_number="105",
            gr_number="GR-2024-105",
            class_section=cls.section,
        )
        grant_student_defaults(cls.student1)

        # Student 2: Separate student
        cls.student2 = User.objects.create_user(
            username="student_kabir",
            first_name="Kabir",
            last_name="Mehta",
            email="kabir@stxavier.edu",
            password="pass",
            role="Student",
            school=cls.school,
            roll_number="106",
            gr_number="GR-2024-106",
            class_section=cls.section,
        )
        grant_student_defaults(cls.student2)

        cls.book = Book.objects.create(title="Math 10", subject="Mathematics", grade="10")
        cls.chapter = Chapter.objects.create(book=cls.book, title="Algebra", chapter_order=1)
        cls.topic = Topic.objects.create(chapter=cls.chapter, name="Quadratic")

        cls.paper = Paper.objects.create(
            title="Class 10 Math Unit Test",
            created_by=cls.teacher,
            school=cls.school,
            chapter=cls.chapter,
            duration_minutes=60,
        )
        cls.version = PaperVersion.objects.create(
            paper=cls.paper,
            version_label="A",
            total_marks=10.0,
            question_snapshot=[
                {
                    "id": 1,
                    "question_text": "What is the discriminant of 2x^2 - 4x + 3 = 0?",
                    "question_type": "MCQ",
                    "marks": 4.0,
                    "correct_answer": "-8",
                    "options": {"A": "-8", "B": "8", "C": "4", "D": "0"},
                },
                {
                    "id": 2,
                    "question_text": "State the quadratic formula.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 6.0,
                    "correct_answer": "x = (-b +- sqrt(b^2 - 4ac)) / (2a)",
                },
            ],
        )
        cls.delivery = Delivery.objects.create(
            paper_version=cls.version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=cls.teacher,
            target_class=cls.section,
        )
        cls.delivery.assigned_students.add(cls.student1, cls.student2)

        cls.attempt_evaluated = Attempt.objects.create(
            delivery=cls.delivery,
            student=cls.student1,
            status=AttemptStatus.EVALUATED,
            score=Decimal("8.50"),
            max_score=Decimal("10.00"),
            submitted_at=timezone.now(),
        )
        Answer.objects.create(
            attempt=cls.attempt_evaluated,
            question_id=1,
            question_snapshot=cls.version.question_snapshot[0],
            student_response="A",
            is_correct=True,
            marks_awarded=Decimal("4.00"),
        )
        Answer.objects.create(
            attempt=cls.attempt_evaluated,
            question_id=2,
            question_snapshot=cls.version.question_snapshot[1],
            student_response="x = (-b +- sqrt(b^2 - 4ac)) / (2a)",
            is_correct=True,
            marks_awarded=Decimal("4.50"),
        )

        cls.attempt_in_progress = Attempt.objects.create(
            delivery=cls.delivery,
            student=cls.student2,
            status=AttemptStatus.IN_PROGRESS,
            score=None,
            max_score=Decimal("10.00"),
        )

    def test_scorecard_pdf_service_generates_valid_pdf(self):
        from .scorecard_pdf import StudentScorecardPdfService

        service = StudentScorecardPdfService(attempt=self.attempt_evaluated)
        pdf_bytes = service.generate()

        self.assertIsInstance(pdf_bytes, bytes)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"), "Output must start with PDF magic header")
        self.assertGreater(len(pdf_bytes), 2000, "Scorecard PDF should contain multi-element layout")

    def test_scorecard_pdf_api_endpoint(self):
        from rest_framework.test import APIClient

        client = APIClient()

        # 1. Unauthenticated request -> 401
        res_anon = client.get(f"/api/attempts/{self.attempt_evaluated.id}/download-scorecard/")
        self.assertEqual(res_anon.status_code, 401)

        # 2. In-progress attempt cannot be downloaded -> 400
        client.force_authenticate(user=self.student2)
        res_in_prog = client.get(f"/api/attempts/{self.attempt_in_progress.id}/download-scorecard/")
        self.assertEqual(res_in_prog.status_code, 400)
        self.assertIn("while test is in progress", res_in_prog.data["detail"])

        # 3. Another student cannot download student1's scorecard -> 403
        res_forbidden = client.get(f"/api/attempts/{self.attempt_evaluated.id}/download-scorecard/")
        self.assertEqual(res_forbidden.status_code, 403)

        # 4. Owning student can download -> 200 with PDF content
        client.force_authenticate(user=self.student1)
        res_student = client.get(f"/api/attempts/{self.attempt_evaluated.id}/download-scorecard/")
        self.assertEqual(res_student.status_code, 200)
        self.assertEqual(res_student["Content-Type"], "application/pdf")
        self.assertTrue(res_student["Content-Disposition"].startswith("attachment; filename=\"Scorecard_"))
        self.assertTrue(res_student.content.startswith(b"%PDF-"))

        # 5. Teacher who created delivery can download -> 200
        client.force_authenticate(user=self.teacher)
        res_teacher = client.get(f"/api/attempts/{self.attempt_evaluated.id}/download-scorecard/")
        self.assertEqual(res_teacher.status_code, 200)
        self.assertEqual(res_teacher["Content-Type"], "application/pdf")
        self.assertTrue(res_teacher.content.startswith(b"%PDF-"))


class TierProgressionEngineTests(TestCase):
    """
    Phase 1 Unit Tests for Automated Student Tier Progression
    ("Friendly Challenge" upgrades & slow/protected downgrades).
    """

    def setUp(self):
        self.school = School.objects.create(name="Progression Academy")
        self.teacher = User.objects.create_user(
            username="prog_teacher",
            password="pass",
            role="Teacher",
            school=self.school,
        )
        self.student = User.objects.create_user(
            username="prog_student",
            password="pass",
            role="Student",
            school=self.school,
            proficiency_tier=1,
            created_by=self.teacher,
        )
        self.paper = Paper.objects.create(
            title="Algebra Progression Test",
            created_by=self.teacher,
            school=self.school,
            subjects=["Mathematics"],
        )

    def _record_evaluated_attempt(
        self,
        *,
        idx: int,
        score: float,
        max_score: float = 100.0,
        version_tier: int | None = None,
        warnings: int = 0,
    ):
        from .progression import evaluate_student_progression

        v = PaperVersion.objects.create(
            paper=self.paper,
            version_label=f"T{version_tier or 1}-S{idx}",
            proficiency_tier=version_tier,
            variant_index=idx,
            total_marks=int(max_score),
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {
                    "question_id": idx,
                    "question_text": f"Progression check item {idx}",
                    "question_type": "MCQ",
                    "marks": int(max_score),
                }
            ],
        )
        delivery = Delivery.objects.create(
            paper_version=v,
            mode=DeliveryMode.ONLINE,
            created_by=self.teacher,
        )
        att = Attempt.objects.create(
            delivery=delivery,
            student=self.student,
            status=AttemptStatus.EVALUATED,
            score=Decimal(str(score)),
            max_score=Decimal(str(max_score)),
            warning_count=warnings,
            submitted_at=timezone.now() + timedelta(minutes=idx),
        )
        outcome = evaluate_student_progression(att)
        self.student.refresh_from_db()
        return att, outcome

    def test_single_high_exam_never_upgrades_requires_three_streak(self):
        from users.models import StudentSubjectTier

        # Exam 1: 95% -> builds per-subject streak (1/3), stays Starter (1)
        att1, out1 = self._record_evaluated_attempt(idx=1, score=95, version_tier=1)
        subj = StudentSubjectTier.objects.get(student=self.student, subject_key="mathematics")
        self.assertEqual(subj.proficiency_tier, 1)
        self.assertEqual(subj.tier_streak_up, 1)
        self.assertFalse(subj.eligible_for_upgrade)
        self.assertEqual(out1["status"], "STREAK_BUILDING")

        # Calling twice on same attempt is strictly idempotent
        from .progression import evaluate_student_progression
        evaluate_student_progression(att1)
        subj.refresh_from_db()
        self.assertEqual(subj.tier_streak_up, 1)

        # Exam 2: 88% -> 2/3, still Starter (1)
        _, out2 = self._record_evaluated_attempt(idx=2, score=88, version_tier=1)
        subj.refresh_from_db()
        self.assertEqual(subj.proficiency_tier, 1)
        self.assertEqual(subj.tier_streak_up, 2)
        self.assertFalse(subj.eligible_for_upgrade)
        self.assertEqual(out2["status"], "STREAK_BUILDING")

        # Exam 3: 84% -> becomes ELIGIBLE_UPGRADE (NO auto-upgrade; awaits request + teacher approval)
        _, out3 = self._record_evaluated_attempt(idx=3, score=84, version_tier=1)
        subj.refresh_from_db()
        self.assertEqual(subj.proficiency_tier, 1)
        self.assertTrue(subj.eligible_for_upgrade)
        self.assertEqual(out3["status"], "ELIGIBLE_UPGRADE")
        self.assertIsNone(out3["direction"])

    def test_proctoring_violations_and_lower_tier_exams_block_upgrade(self):
        self.student.proficiency_tier = 3
        self.student.save(update_fields=["proficiency_tier"])

        # 92% on Tier 1 exam (easier than student's tier 3) -> cannot earn upgrade credit
        self._record_evaluated_attempt(idx=10, score=92, version_tier=1)
        self.assertEqual(self.student.proficiency_tier, 3)
        self.assertEqual(self.student.tier_streak_up, 0)

        # 95% on Tier 3 exam WITH 3 proctoring warnings -> forfeits upgrade credit
        _, out_proc = self._record_evaluated_attempt(idx=11, score=95, version_tier=3, warnings=3)
        self.assertEqual(self.student.proficiency_tier, 3)
        self.assertEqual(self.student.tier_streak_up, 0)
        self.assertEqual(out_proc["status"], "PROCTORING_HOLD")

    def test_protected_slow_downgrade_requires_five_consecutive_low_exams(self):
        from users.models import StudentSubjectTier, TierRequest, TierRequestType

        self.student.proficiency_tier = 4
        self.student.save(update_fields=["proficiency_tier"])

        # 3 low exams (< 40%) -> only raises support buffer, tier stays 4
        for i in range(1, 4):
            _, out = self._record_evaluated_attempt(idx=20 + i, score=30, version_tier=4)
            self.assertEqual(out["to_tier"], 4)

        subj = StudentSubjectTier.objects.get(student=self.student, subject_key="mathematics")
        self.assertTrue(subj.tier_support_flag)
        self.assertEqual(out["status"], "SUPPORT_BUFFER")

        # 4th low exam -> still protected at tier 4
        self._record_evaluated_attempt(idx=24, score=28, version_tier=4)
        subj.refresh_from_db()
        self.assertEqual(subj.proficiency_tier, 4)

        # 5th consecutive low exam (< 40% and rolling avg < 42%) -> flags teacher review (NO auto-downgrade)
        _, out5 = self._record_evaluated_attempt(idx=25, score=35, version_tier=4)
        subj.refresh_from_db()
        self.assertEqual(subj.proficiency_tier, 4)
        self.assertTrue(subj.eligible_for_downgrade)
        self.assertEqual(out5["status"], "DOWNGRADE_REVIEW_READY")
        self.assertIsNone(out5["direction"])

        req = TierRequest.objects.filter(
            student=self.student,
            subject_key="mathematics",
            request_type=TierRequestType.DOWNGRADE_REVIEW,
        ).first()
        self.assertIsNotNone(req)
        self.assertEqual(req.current_tier, 4)
        self.assertEqual(req.requested_tier, 3)

    def test_teacher_lock_and_manual_change_resets_streaks(self):
        from .progression import record_manual_tier_change
        from users.models import TierProgressionLog, TierChangeDirection

        self.student.proficiency_tier = 2
        self.student.tier_locked = True
        self.student.save(update_fields=["proficiency_tier", "tier_locked"])

        # Even 4 strong 98% exams do nothing while locked by teacher
        for i in range(1, 5):
            _, out = self._record_evaluated_attempt(idx=40 + i, score=98, version_tier=2)
            self.assertEqual(out["status"], "LOCKED")
            self.assertEqual(self.student.proficiency_tier, 2)

        # Unlock and apply manual teacher change -> logs TEACHER_MANUAL & resets cooldown
        self.student.tier_locked = False
        self.student.save(update_fields=["tier_locked"])
        log = record_manual_tier_change(
            student=self.student,
            new_tier=5,
            changed_by=self.teacher,
            reason="Fast-tracked after oral viva.",
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.proficiency_tier, 5)
        self.assertEqual(self.student.tier_exams_since_change, 0)
        self.assertIsNotNone(log)
        self.assertEqual(log.direction, TierChangeDirection.TEACHER_MANUAL)
        self.assertEqual(TierProgressionLog.objects.filter(student=self.student).count(), 1)


class TierProgressionApiIntegrationTests(APITestCase):
    """
    Phase 2 End-to-End Integration Tests:
    - Auto-evaluated MCQ submit returns progression_outcome & builds streak
    - Manual grading final answer triggers Friendly Challenge upgrade (+1)
    - Teacher toggle-tier-lock & progression-history APIs + scope enforcement
    """

    def setUp(self):
        self.school = School.objects.create(name="Challenge Integration High")
        self.other_school = School.objects.create(name="Other School")
        self.teacher = User.objects.create_user(
            username="integ_teacher",
            password="pass",
            role="Teacher",
            school=self.school,
        )
        grant_teacher_defaults(self.teacher)
        self.other_teacher = User.objects.create_user(
            username="other_integ_teacher",
            password="pass",
            role="Teacher",
            school=self.other_school,
        )
        grant_teacher_defaults(self.other_teacher)

        self.student = User.objects.create_user(
            username="integ_student",
            password="pass",
            role="Student",
            school=self.school,
            proficiency_tier=1,
            created_by=self.teacher,
        )
        grant_student_defaults(self.student)

        self.paper = Paper.objects.create(
            title="Science Tier Growth Paper",
            created_by=self.teacher,
            school=self.school,
            subjects=["Science"],
        )

    def _run_mcq_exam(self, idx: int, tier: int, correct: bool):
        snap = [
            {
                "question_id": 100 + idx,
                "question_text": f"MCQ Question {idx}",
                "question_type": "MCQ",
                "marks": 10,
                "options": {"A": "Right", "B": "Wrong"},
                "correct_answer": "A",
            }
        ]
        ver = PaperVersion.objects.create(
            paper=self.paper,
            version_label=f"T{tier}-S{idx}",
            proficiency_tier=tier,
            variant_index=idx,
            total_marks=10,
            status=VersionStatus.FINALIZED,
            question_snapshot=snap,
        )
        delivery = Delivery.objects.create(
            paper_version=ver,
            mode=DeliveryMode.ONLINE,
            created_by=self.teacher,
        )
        delivery.assigned_students.add(self.student)

        self.client.force_authenticate(user=self.student)
        start_res = self.client.get(f"/api/deliveries/{delivery.id}/start/")
        self.assertEqual(start_res.status_code, status.HTTP_200_OK)
        attempt_id = start_res.data["attempt_id"]

        save_res = self.client.patch(
            f"/api/attempts/{attempt_id}/answers/{100 + idx}/",
            {"student_response": "A" if correct else "B"},
            format="json",
        )
        self.assertEqual(save_res.status_code, status.HTTP_200_OK)

        sub_res = self.client.post(f"/api/attempts/{attempt_id}/submit/")
        self.assertEqual(sub_res.status_code, status.HTTP_200_OK)
        return sub_res.data, attempt_id

    def test_submit_and_manual_grading_advance_streak_and_unlock_tier(self):
        # 2 auto-graded MCQ exams at 100% build streak 1/3 -> 2/3
        sub1, att1_id = self._run_mcq_exam(idx=1, tier=1, correct=True)
        self.assertEqual(sub1["status"], AttemptStatus.EVALUATED)
        self.assertEqual(sub1["progression_outcome"]["streak_up"], 1)
        self.assertEqual(sub1["progression_outcome"]["status"], "STREAK_BUILDING")

        res1 = self.client.get(f"/api/attempts/{att1_id}/result/")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res1.data["progression_outcome"]["streak_up"], 1)

        sub2, _ = self._run_mcq_exam(idx=2, tier=1, correct=True)
        self.assertEqual(sub2["progression_outcome"]["streak_up"], 2)

        # 3rd exam has a descriptive SHORT_ANSWER -> stays SUBMITTED until teacher grades
        snap_sa = [
            {
                "question_id": 501,
                "question_text": "State Newton's second law.",
                "question_type": "SHORT_ANSWER",
                "marks": 10,
                "correct_answer": "F = ma",
            }
        ]
        v3 = PaperVersion.objects.create(
            paper=self.paper,
            version_label="T1-S3",
            proficiency_tier=1,
            variant_index=3,
            total_marks=10,
            status=VersionStatus.FINALIZED,
            question_snapshot=snap_sa,
        )
        del3 = Delivery.objects.create(
            paper_version=v3,
            mode=DeliveryMode.ONLINE,
            created_by=self.teacher,
        )
        del3.assigned_students.add(self.student)

        self.client.force_authenticate(user=self.student)
        st3 = self.client.get(f"/api/deliveries/{del3.id}/start/")
        att3_id = st3.data["attempt_id"]
        self.client.patch(
            f"/api/attempts/{att3_id}/answers/501/",
            {"student_response": "Force equals mass times acceleration."},
            format="json",
        )
        sub3 = self.client.post(f"/api/attempts/{att3_id}/submit/")
        self.assertEqual(sub3.data["status"], AttemptStatus.SUBMITTED)
        self.student.refresh_from_db()
        self.assertEqual(self.student.proficiency_tier, 1)

        # Teacher grades answer with 9/10 (90%) -> triggers EVALUATED & ELIGIBLE_UPGRADE (no auto-upgrade)
        self.client.force_authenticate(user=self.teacher)
        grade_res = self.client.post(
            f"/api/attempts/{att3_id}/answers/501/grade/",
            {"marks_awarded": 9, "is_correct": True},
            format="json",
        )
        self.assertEqual(grade_res.status_code, status.HTTP_200_OK)
        self.assertEqual(grade_res.data["attempt_status"], AttemptStatus.EVALUATED)
        self.assertEqual(grade_res.data["progression_outcome"]["status"], "ELIGIBLE_UPGRADE")
        self.assertTrue(grade_res.data["progression_outcome"]["eligible_for_upgrade"])
        self.assertEqual(grade_res.data["progression_outcome"]["to_tier"], 1)

        self.student.refresh_from_db()
        self.assertEqual(self.student.proficiency_tier, 1)

        # Teacher inspects progression-history & toggles lock; cross-school teacher gets 404/403
        hist_res = self.client.get(f"/api/users/{self.student.id}/progression-history/")
        self.assertEqual(hist_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(hist_res.data["recent_attempts"]), 3)

        lock_res = self.client.post(f"/api/users/{self.student.id}/toggle-tier-lock/", {}, format="json")
        self.assertEqual(lock_res.status_code, status.HTTP_200_OK)
        self.assertTrue(lock_res.data["tier_locked"])

        self.client.force_authenticate(user=self.other_teacher)
        cross_res = self.client.post(f"/api/users/{self.student.id}/toggle-tier-lock/", {}, format="json")
        self.assertIn(cross_res.status_code, [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND])






