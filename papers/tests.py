"""
Tests for the papers app.

Covers:
- Paper creation, permissions, and audit logging
- Candidate question selection via content.filters.filter_questions()
- Immutable version creation with snapshot and computed total_marks
- Cloning versions (Version A untouched when Version B is created)
- Refresh persistence of total_marks
- Print representation derivation from the same PaperVersion snapshot
- Scoping rules (teacher, school admin, super admin, student)
- Delivery validation (DRAFT blocker, ONLINE student requirement, scope boundary)
- AuditLog entry verification
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase

from content.models import Book, Chapter, Difficulty, LearnerLevel, Question, QuestionType, Topic
from core.models import AuditLog
from schools.models import School
from users.capability_defaults import (
    grant_school_admin_defaults,
    grant_student_defaults,
    grant_super_admin_defaults,
    grant_teacher_defaults,
)
from users.models import User
from .models import Delivery, DeliveryMode, DeliveryStatus, Paper, PaperVersion, VersionStatus


class PapersWorkflowTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        # Create schools
        cls.school_a = School.objects.create(name="Greenwood High")
        cls.school_b = School.objects.create(name="Riverside Academy")

        # Create Super Admin
        cls.super_admin = User.objects.create_user(
            username="super_admin", password="password123", email="sa@system.org"
        )
        grant_super_admin_defaults(cls.super_admin)

        # Create School Admin for School A
        cls.school_admin_a = User.objects.create_user(
            username="admin_a", password="password123", email="admin@schoola.org", school=cls.school_a
        )
        grant_school_admin_defaults(cls.school_admin_a, granted_by=cls.super_admin)

        # Create Teacher 1 in School A
        cls.teacher_1 = User.objects.create_user(
            username="teacher_1",
            password="password123",
            email="teacher1@schoola.org",
            school=cls.school_a,
            created_by=cls.school_admin_a,
        )
        grant_teacher_defaults(cls.teacher_1, granted_by=cls.school_admin_a)

        # Create Teacher 2 in School A
        cls.teacher_2 = User.objects.create_user(
            username="teacher_2",
            password="password123",
            email="teacher2@schoola.org",
            school=cls.school_a,
            created_by=cls.school_admin_a,
        )
        grant_teacher_defaults(cls.teacher_2, granted_by=cls.school_admin_a)

        # Students: Student 1 created by Teacher 1; Student 2 created by Teacher 2
        cls.student_1 = User.objects.create_user(
            username="student_1",
            password="password123",
            email="s1@schoola.org",
            school=cls.school_a,
            created_by=cls.teacher_1,
        )
        grant_student_defaults(cls.student_1, granted_by=cls.teacher_1)

        cls.student_2 = User.objects.create_user(
            username="student_2",
            password="password123",
            email="s2@schoola.org",
            school=cls.school_a,
            created_by=cls.teacher_2,
        )
        grant_student_defaults(cls.student_2, granted_by=cls.teacher_2)

        # Content: Book, Chapter, Topics, Questions
        cls.book = Book.objects.create(
            title="Class 10 Math", subject="Mathematics", grade="10", publisher="NCERT", is_active=True
        )
        cls.chapter = Chapter.objects.create(book=cls.book, title="Real Numbers", chapter_order=1)
        cls.topic_1 = Topic.objects.create(chapter=cls.chapter, name="Euclid's Division Lemma")
        cls.topic_2 = Topic.objects.create(chapter=cls.chapter, name="Fundamental Theorem")

        # Questions for Topic 1
        cls.q1 = Question.objects.create(
            topic=cls.topic_1,
            question_text="State Euclid's Lemma.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=2,
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            options=None,
            correct_answer="a = bq + r",
            is_active=True,
        )
        cls.q2 = Question.objects.create(
            topic=cls.topic_1,
            question_text="Find HCF of 135 and 225.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=3,
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            options=None,
            correct_answer="45",
            is_active=True,
        )
        cls.q3 = Question.objects.create(
            topic=cls.topic_1,
            question_text="MCQ on Euclid's lemma",
            question_type=QuestionType.MCQ,
            marks=1,
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            options={"A": "opt1", "B": "opt2"},
            correct_answer="A",
            is_active=True,
        )
        # Question for Topic 2
        cls.q4 = Question.objects.create(
            topic=cls.topic_2,
            question_text="Express 156 as prime factors.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=2,
            difficulty=Difficulty.MEDIUM,
            learner_level=LearnerLevel.INTERMEDIATE,
            options=None,
            correct_answer="2^2 * 3 * 13",
            is_active=True,
        )

    # ------------------------------------------------------------------
    # 1. Paper Creation & Permissions
    # ------------------------------------------------------------------

    def test_teacher_can_create_paper_shell_and_logs_audit(self):
        self.client.force_authenticate(user=self.teacher_1)
        payload = {
            "title": "Unit Test 1 — Real Numbers",
            "instructions": "Answer all questions clearly.",
            "chapter": self.chapter.id,
        }
        res = self.client.post("/api/papers/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["title"], "Unit Test 1 — Real Numbers")
        self.assertEqual(res.data["created_by"], self.teacher_1.id)
        self.assertEqual(res.data["school"], self.school_a.id)

        # Verify AuditLog
        audit_entry = AuditLog.objects.filter(action="paper.created", target_id=str(res.data["id"])).first()
        self.assertIsNotNone(audit_entry)
        self.assertEqual(audit_entry.user, self.teacher_1)

    def test_student_cannot_create_paper(self):
        self.client.force_authenticate(user=self.student_1)
        res = self.client.post(
            "/api/papers/",
            {"title": "Sneaky Paper", "chapter": self.chapter.id},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------
    # 2. Candidate Question Selection (Review Step)
    # ------------------------------------------------------------------

    def test_select_questions_preview(self):
        # First create paper
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        payload = {
            "topic_ids": [self.topic_1.id],
            "difficulty": "EASY",
            "quantity": 2,
        }
        res = self.client.post(f"/api/papers/{paper.id}/select-questions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["count"], 2)
        # Verify no PaperVersion was saved
        self.assertEqual(paper.versions.count(), 0)

    def test_select_questions_with_total_marks_quota_success(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        # q1=2 marks, q2=3 marks. Total pool has at least 5 marks. Request total_marks=5
        payload = {
            "topic_ids": [self.topic_1.id],
            "difficulty": "EASY",
            "total_marks": 5,
        }
        res = self.client.post(f"/api/papers/{paper.id}/select-questions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        returned_marks = sum(float(q["marks"]) for q in res.data["questions"])
        self.assertEqual(returned_marks, 5.0)

    def test_select_questions_with_total_marks_exceeding_pool_fails_gracefully(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        # Request 999 marks which clearly exceeds available pool
        payload = {
            "topic_ids": [self.topic_1.id],
            "difficulty": "EASY",
            "total_marks": 999,
        }
        res = self.client.post(f"/api/papers/{paper.id}/select-questions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cannot meet your target", res.data["detail"])

    # ------------------------------------------------------------------
    # 3. Version Creation, Snapshot, Marks Computation, and Constraints
    # ------------------------------------------------------------------

    def test_create_version_with_zero_questions_fails(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        res = self.client.post(
            f"/api/papers/{paper.id}/versions/",
            {"question_ids": []},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_version_with_mismatched_total_marks_fails(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        # q1=2 marks, q2=3 marks. Sum is 5, but total_marks constraint says 10
        payload = {
            "question_ids": [self.q1.id, self.q2.id],
            "constraints_used": {"total_marks": 10},
        }
        res = self.client.post(f"/api/papers/{paper.id}/versions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("total_marks", res.data)

    def test_create_version_success_and_snapshot(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        # q1 (2 marks) + q2 (3 marks) = 5 marks
        payload = {
            "question_ids": [self.q1.id, self.q2.id],
            "constraints_used": {"difficulty": "EASY", "total_marks": 5},
        }
        res = self.client.post(f"/api/papers/{paper.id}/versions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["version_label"], "A")
        self.assertEqual(res.data["total_marks"], 5)
        self.assertEqual(res.data["question_count"], 2)

        # Snapshot check
        snapshot = res.data["question_snapshot"]
        self.assertEqual(len(snapshot), 2)
        self.assertEqual(snapshot[0]["question_id"], self.q1.id)
        self.assertEqual(snapshot[0]["marks"], 2.0)
        self.assertEqual(snapshot[1]["question_id"], self.q2.id)
        self.assertEqual(snapshot[1]["marks"], 3.0)

        # Verify AuditLog
        version_id = res.data["id"]
        audit_entry = AuditLog.objects.filter(action="version.created", target_id=str(version_id)).first()
        self.assertIsNotNone(audit_entry)

    # ------------------------------------------------------------------
    # 4. Total Marks Persists Across Refreshes
    # ------------------------------------------------------------------

    def test_total_marks_persists_after_refresh(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        payload = {
            "question_ids": [self.q1.id, self.q2.id],
            "constraints_used": {"total_marks": 5},
        }
        create_res = self.client.post(f"/api/papers/{paper.id}/versions/", payload, format="json")
        version_id = create_res.data["id"]

        # Fetch 1
        res1 = self.client.get(f"/api/papers/{paper.id}/versions/{version_id}/")
        # Fetch 2
        res2 = self.client.get(f"/api/papers/{paper.id}/versions/{version_id}/")

        self.assertEqual(res1.data["total_marks"], 5)
        self.assertEqual(res2.data["total_marks"], 5)
        self.assertEqual(res1.data["total_marks"], res2.data["total_marks"])

    # ------------------------------------------------------------------
    # 5. Clone Version & Immutability of Source Version
    # ------------------------------------------------------------------

    def test_clone_version_creates_version_b_without_mutating_version_a(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        # Create Version A with q1 (2 marks) + q2 (3 marks) = 5 marks
        payload_a = {
            "question_ids": [self.q1.id, self.q2.id],
            "constraints_used": {"topic_ids": [self.topic_1.id], "difficulty": "EASY"},
        }
        res_a = self.client.post(f"/api/papers/{paper.id}/versions/", payload_a, format="json")
        version_a_id = res_a.data["id"]
        version_a_snapshot = res_a.data["question_snapshot"]

        # Clone Version A with explicit new questions: q3 (1 mark) + q4 (2 marks) = 3 marks
        payload_b = {
            "question_ids": [self.q3.id, self.q4.id],
        }
        res_b = self.client.post(
            f"/api/papers/{paper.id}/versions/{version_a_id}/clone/", payload_b, format="json"
        )
        self.assertEqual(res_b.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res_b.data["version_label"], "B")
        self.assertEqual(res_b.data["total_marks"], 3)

        # Verify Version A remains completely untouched
        res_a_after = self.client.get(f"/api/papers/{paper.id}/versions/{version_a_id}/")
        self.assertEqual(res_a_after.data["version_label"], "A")
        self.assertEqual(res_a_after.data["total_marks"], 5)
        self.assertEqual(res_a_after.data["question_snapshot"], version_a_snapshot)

        # Verify AuditLog for clone
        audit_entry = AuditLog.objects.filter(
            action="version.cloned", target_id=str(res_b.data["id"])
        ).first()
        self.assertIsNotNone(audit_entry)

    # ------------------------------------------------------------------
    # 6. Delivery Gating: DRAFT Blocker & Finalize Step
    # ------------------------------------------------------------------

    def test_delivering_draft_version_fails_until_finalized(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        self.client.force_authenticate(user=self.teacher_1)

        # Create version in DRAFT status
        payload = {
            "question_ids": [self.q1.id],
            "status": "DRAFT",
        }
        res_v = self.client.post(f"/api/papers/{paper.id}/versions/", payload, format="json")
        version_id = res_v.data["id"]

        # Attempt to deliver while DRAFT -> 400 Bad Request
        deliver_payload = {"mode": "PRINT"}
        del_res = self.client.post(
            f"/api/papers/{paper.id}/versions/{version_id}/deliver/", deliver_payload, format="json"
        )
        self.assertEqual(del_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Cannot deliver a PaperVersion with DRAFT status", del_res.data["detail"])

        # Explicit Finalize step
        fin_res = self.client.post(f"/api/papers/{paper.id}/versions/{version_id}/finalize/")
        self.assertEqual(fin_res.status_code, status.HTTP_200_OK)
        self.assertEqual(fin_res.data["status"], "FINALIZED")

        # Now delivery succeeds
        del_res_after = self.client.post(
            f"/api/papers/{paper.id}/versions/{version_id}/deliver/", deliver_payload, format="json"
        )
        self.assertEqual(del_res_after.status_code, status.HTTP_201_CREATED)
        self.assertEqual(del_res_after.data["mode"], "PRINT")

        # Verify AuditLog
        audit_entry = AuditLog.objects.filter(
            action="delivery.created", target_id=str(del_res_after.data["id"])
        ).first()
        self.assertIsNotNone(audit_entry)

    # ------------------------------------------------------------------
    # 7. Online Delivery Validation & Student Scoping
    # ------------------------------------------------------------------

    def test_online_delivery_requires_students(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"question_id": self.q1.id, "marks": 2}],
            status=VersionStatus.FINALIZED,
        )
        self.client.force_authenticate(user=self.teacher_1)

        res = self.client.post(
            f"/api/papers/{paper.id}/versions/{version.id}/deliver/",
            {"mode": "ONLINE", "student_ids": []},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_teacher_cannot_assign_students_outside_scope(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"question_id": self.q1.id, "marks": 2}],
            status=VersionStatus.FINALIZED,
        )
        self.client.force_authenticate(user=self.teacher_1)

        # student_2 was created by teacher_2, not teacher_1!
        payload = {
            "mode": "ONLINE",
            "student_ids": [self.student_2.id],
        }
        res = self.client.post(
            f"/api/papers/{paper.id}/versions/{version.id}/deliver/", payload, format="json"
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Cannot assign test to students outside your scope", res.data["detail"])

    def test_teacher_can_assign_own_students(self):
        paper = Paper.objects.create(
            title="Math Test", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"question_id": self.q1.id, "marks": 2}],
            status=VersionStatus.FINALIZED,
        )
        self.client.force_authenticate(user=self.teacher_1)

        # student_1 was created by teacher_1
        payload = {
            "mode": "ONLINE",
            "student_ids": [self.student_1.id],
        }
        res = self.client.post(
            f"/api/papers/{paper.id}/versions/{version.id}/deliver/", payload, format="json"
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["assigned_students_count"], 1)

    # ------------------------------------------------------------------
    # 8. Print and Online Output Derive from Same PaperVersion
    # ------------------------------------------------------------------

    def test_print_and_online_derive_from_same_version(self):
        paper = Paper.objects.create(
            title="Math Exam",
            instructions="No calculators allowed.",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
        )
        snapshot = [
            {
                "question_id": self.q1.id,
                "question_text": self.q1.question_text,
                "question_type": self.q1.question_type,
                "marks": 2.0,
                "options": None,
            },
            {
                "question_id": self.q2.id,
                "question_text": self.q2.question_text,
                "question_type": self.q2.question_type,
                "marks": 3.0,
                "options": None,
            },
        ]
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=snapshot,
            status=VersionStatus.FINALIZED,
        )

        self.client.force_authenticate(user=self.teacher_1)

        # 1. Print layout
        print_res = self.client.get(f"/api/papers/{paper.id}/versions/{version.id}/print/")
        self.assertEqual(print_res.status_code, status.HTTP_200_OK)
        self.assertEqual(print_res.data["school_name"], self.school_a.name)
        self.assertEqual(print_res.data["version_label"], "A")
        self.assertEqual(print_res.data["total_marks"], 5)
        self.assertEqual(len(print_res.data["questions"]), 2)
        self.assertEqual(print_res.data["questions"][0]["question_text"], self.q1.question_text)

        # 2. Online delivery
        del_res = self.client.post(
            f"/api/papers/{paper.id}/versions/{version.id}/deliver/",
            {"mode": "ONLINE", "student_ids": [self.student_1.id]},
            format="json",
        )
        self.assertEqual(del_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(del_res.data["paper_version"], version.id)
        self.assertEqual(del_res.data["total_marks"], 5)

    # ------------------------------------------------------------------
    # 9. Scoping: Visibility of Papers & Deliveries
    # ------------------------------------------------------------------

    def test_teacher_sees_only_own_papers(self):
        # Teacher 1 paper
        p1 = Paper.objects.create(
            title="Teacher 1 Paper", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        # Teacher 2 paper
        p2 = Paper.objects.create(
            title="Teacher 2 Paper", created_by=self.teacher_2, school=self.school_a, chapter=self.chapter
        )

        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.get("/api/papers/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [p["id"] for p in res.data]
        self.assertIn(p1.id, ids)
        self.assertNotIn(p2.id, ids)

    def test_school_admin_sees_all_school_papers(self):
        p1 = Paper.objects.create(
            title="Teacher 1 Paper", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        p2 = Paper.objects.create(
            title="Teacher 2 Paper", created_by=self.teacher_2, school=self.school_a, chapter=self.chapter
        )

        self.client.force_authenticate(user=self.school_admin_a)
        res = self.client.get("/api/papers/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [p["id"] for p in res.data]
        self.assertIn(p1.id, ids)
        self.assertIn(p2.id, ids)

    def test_student_cannot_see_papers_or_unassigned_deliveries(self):
        paper = Paper.objects.create(
            title="Secret Paper", created_by=self.teacher_1, school=self.school_a, chapter=self.chapter
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"question_id": self.q1.id, "marks": 2}],
            status=VersionStatus.FINALIZED,
        )
        # Delivery assigned only to student_2
        delivery = Delivery.objects.create(
            paper_version=version, mode=DeliveryMode.ONLINE, created_by=self.teacher_1
        )
        delivery.assigned_students.set([self.student_2])

        self.client.force_authenticate(user=self.student_1)

        # 1. Student GET /api/papers/ returns empty
        res_papers = self.client.get("/api/papers/")
        self.assertEqual(res_papers.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_papers.data), 0)

        # 2. Student GET /api/deliveries/ returns empty (not assigned to student_1)
        res_del = self.client.get("/api/deliveries/")
        self.assertEqual(res_del.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_del.data), 0)

        # When student_1 is authenticated and assigned:
        delivery.assigned_students.add(self.student_1)
        res_del_assigned = self.client.get("/api/deliveries/")
        self.assertEqual(len(res_del_assigned.data), 1)
        self.assertEqual(res_del_assigned.data[0]["id"], delivery.id)

    def test_multi_subject_paper_creation_and_blueprint_metadata(self):
        """Verify paper creation with multiple subjects, duration, and question count."""
        self.client.force_authenticate(user=self.teacher_1)
        payload = {
            "title": "Combined Science & Math Entrance Exam",
            "instructions": "Attempt all sections. No calculators allowed.",
            "subjects": ["Mathematics", "Physics"],
            "duration_minutes": 120,
            "total_question_count": 25,
            "specifications": {
                "subject_breakdown": [
                    {"subject": "Mathematics", "marks": 20, "count": 10},
                    {"subject": "Physics", "marks": 20, "count": 10},
                ]
            },
        }
        res = self.client.post("/api/papers/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["title"], "Combined Science & Math Entrance Exam")
        self.assertEqual(res.data["subjects"], ["Mathematics", "Physics"])
        self.assertEqual(res.data["duration_minutes"], 120)
        self.assertEqual(res.data["total_question_count"], 25)
        self.assertIsNone(res.data["chapter"])

    def test_multi_source_candidate_selection_includes_global_and_own_school(self):
        """Retrieval pools both QBM Global questions and teacher's own school questions."""
        # Create private question for School A
        q_school_a = Question.objects.create(
            topic=self.topic_1,
            question_text="School A Proprietary Question on Euclid.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=2,
            difficulty=Difficulty.EASY,
            bank_source="ORGANIZATION",
            school=self.school_a,
            created_by=self.teacher_1,
            is_active=True,
        )

        paper = Paper.objects.create(
            title="School A Unit Test",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
            duration_minutes=45,
        )

        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.post(f"/api/papers/{paper.id}/select-questions/", {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        returned_ids = [q["id"] for q in res.data["questions"]]

        # Both Global (q1) and School A private (q_school_a) must be present
        self.assertIn(self.q1.id, returned_ids)
        self.assertIn(q_school_a.id, returned_ids)

    def test_cross_organization_question_exclusion(self):
        """Questions belonging to School B are strictly EXCLUDED from School A's candidate pool."""
        # Create private question for School B
        q_school_b = Question.objects.create(
            topic=self.topic_1,
            question_text="School B Proprietary Question on Euclid.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=2,
            difficulty=Difficulty.EASY,
            bank_source="ORGANIZATION",
            school=self.school_b,
            is_active=True,
        )

        paper_a = Paper.objects.create(
            title="School A Test",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
        )

        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.post(f"/api/papers/{paper_a.id}/select-questions/", {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        returned_ids = [q["id"] for q in res.data["questions"]]

        # School B question must NEVER appear in School A's paper candidates
        self.assertNotIn(q_school_b.id, returned_ids)

    def test_print_representation_includes_duration_and_subjects(self):
        """Verify that print layout exposes duration_minutes and subjects."""
        paper = Paper.objects.create(
            title="Class 10 Mid-Term Exam",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
            subjects=["Mathematics"],
            duration_minutes=90,
            total_question_count=2,
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[
                {"question_id": self.q1.id, "marks": 2, "question_text": self.q1.question_text},
                {"question_id": self.q2.id, "marks": 3, "question_text": self.q2.question_text},
            ],
            status=VersionStatus.FINALIZED,
        )

        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.get(f"/api/papers/{paper.id}/versions/{version.id}/print/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["duration_minutes"], 90)
        self.assertEqual(res.data["subjects"], ["Mathematics"])
        self.assertEqual(res.data["total_question_count"], 2)

    def test_delete_unassigned_paper_success(self):
        """Teacher can successfully delete an unassigned draft paper."""
        paper = Paper.objects.create(
            title="Draft Paper to Delete",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
            subjects=["Mathematics"],
        )
        PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"question_id": self.q1.id, "marks": 2}],
            status=VersionStatus.DRAFT,
        )

        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.delete(f"/api/papers/{paper.id}/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(Paper.objects.filter(id=paper.id).exists())
        self.assertFalse(PaperVersion.objects.filter(paper_id=paper.id).exists())

    def test_delete_assigned_paper_blocked(self):
        """Deleting a paper that has active or past delivery sessions is strictly blocked."""
        paper = Paper.objects.create(
            title="Active Assigned Paper",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
            subjects=["Mathematics"],
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"question_id": self.q1.id, "marks": 2}],
            status=VersionStatus.FINALIZED,
        )
        # Create a delivery record
        Delivery.objects.create(
            paper_version=version,
            mode=DeliveryMode.ONLINE,
            created_by=self.teacher_1,
            status=DeliveryStatus.ACTIVE,
        )

        self.client.force_authenticate(user=self.teacher_1)
        res = self.client.delete(f"/api/papers/{paper.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already been assigned or delivered", res.data["detail"])
        # Paper must still exist in DB
        self.assertTrue(Paper.objects.filter(id=paper.id).exists())

    def test_delete_paper_permission_denied(self):
        """Student or unauthorized user cannot delete a paper."""
        paper = Paper.objects.create(
            title="School A Paper",
            created_by=self.teacher_1,
            school=self.school_a,
            chapter=self.chapter,
        )
        self.client.force_authenticate(user=self.student_1)
        res = self.client.delete(f"/api/papers/{paper.id}/")
        # Student cannot see or delete the paper
        self.assertIn(res.status_code, [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND])
        self.assertTrue(Paper.objects.filter(id=paper.id).exists())


class PaperPublishingAndAnswerKeyTests(TestCase):
    """Tests for academic exam publishing, sections, and answer key generation."""

    @classmethod
    def setUpTestData(cls):
        from users.models import User, Capability, CapabilityName
        from schools.models import School
        from content.models import Book, Chapter, Topic
        from papers.models import Paper, PaperVersion, VersionStatus

        for cap in CapabilityName.values:
            Capability.objects.get_or_create(name=cap)

        cls.school = School.objects.create(name="St. Xavier's High School")
        cls.teacher = User.objects.create_user(
            username="publish_teacher",
            email="pub@xavier.edu",
            password="pass",
            role="Teacher",
            school=cls.school,
        )
        grant_teacher_defaults(cls.teacher)

        cls.book = Book.objects.create(title="Chemistry 10", subject="Chemistry", grade="10")
        cls.chapter = Chapter.objects.create(book=cls.book, title="Acids and Bases", chapter_order=1)

        cls.paper = Paper.objects.create(
            title="Acids & Bases Mid-Term",
            created_by=cls.teacher,
            school=cls.school,
            chapter=cls.chapter,
            subjects=["Chemistry"],
            duration_minutes=90,
            instructions="All sections are compulsory. Use of scientific calculator is permitted.",
        )
        cls.version = PaperVersion.objects.create(
            paper=cls.paper,
            version_label="A",
            total_marks=10.0,
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {
                    "question_id": 101,
                    "question_text": "What is the pH of pure water at 25°C?",
                    "question_type": "MCQ",
                    "marks": 1.0,
                    "difficulty": "EASY",
                    "correct_answer": "B",
                    "options": {"A": "1", "B": "7", "C": "14", "D": "0"},
                },
                {
                    "question_id": 102,
                    "question_text": "Define neutralization reaction with an equation.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 3.0,
                    "difficulty": "MEDIUM",
                    "correct_answer": "Acid + Base -> Salt + Water. Example: HCl + NaOH -> NaCl + H2O",
                },
                {
                    "question_id": 103,
                    "question_text": "Explain the chlor-alkali process with chemical reactions and uses of all products.",
                    "question_type": "LONG_ANSWER",
                    "marks": 6.0,
                    "difficulty": "HARD",
                    "correct_answer": "2NaCl + 2H2O -> 2NaOH + Cl2 + H2. Products: Chlorine, Hydrogen, Sodium Hydroxide...",
                },
            ],
        )

    def test_publishing_service_sections(self):
        from papers.publishing import PaperPublishingService
        service = PaperPublishingService()
        sections = service.compile_sections(self.version)
        self.assertEqual(len(sections), 3)
        self.assertEqual(sections[0].section_code, "A")
        self.assertEqual(sections[0].questions[0].question_type, "MCQ")
        self.assertEqual(sections[1].section_code, "B")
        self.assertEqual(sections[2].section_code, "C")

    def test_student_paper_output(self):
        from papers.publishing import PaperPublishingService
        service = PaperPublishingService()
        paper_data = service.generate_student_exam_paper(self.version)
        self.assertEqual(paper_data["document_type"], "STUDENT_QUESTION_PAPER")
        self.assertEqual(paper_data["school_name"], "St. Xavier's High School")
        self.assertEqual(paper_data["total_marks"], 10.0)
        self.assertIn("watermark", paper_data)
        self.assertEqual(len(paper_data["student_metadata_fields"]), 4)

    def test_teacher_answer_key_output(self):
        from papers.publishing import PaperPublishingService
        service = PaperPublishingService()
        key_data = service.generate_teacher_answer_key(self.version)
        self.assertEqual(key_data["document_type"], "TEACHER_ANSWER_KEY")
        self.assertIn("Answer Key", key_data["title"])
        sec_a = key_data["sections"][0]
        q1 = sec_a["questions"][0]
        self.assertEqual(q1["correct_answer"], "B")
        self.assertEqual(q1["correct_option_text"], "7")

    def test_answer_key_api_endpoint(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.teacher)
        res = client.get(f"/api/papers/{self.paper.id}/versions/{self.version.id}/answer-key/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["document_type"], "TEACHER_ANSWER_KEY")
        self.assertEqual(res.data["total_questions"], 3)

    def test_docx_export_student_paper_with_blank_lines(self):
        from papers.docx_export import ExamPaperDocxService
        service = ExamPaperDocxService()
        # Set universal lines_per_mark=2, and override question 102 (3 marks) to have 10 lines
        buf = service.generate_student_paper(
            version=self.version,
            lines_per_mark=2,
            question_line_overrides={"102": 10},
        )
        self.assertGreater(len(buf.getvalue()), 1000)
        # Verify it's a valid Word document by reading back with docx
        import docx
        doc = docx.Document(buf)
        full_text = "\n".join(p.text for p in doc.paragraphs)
        table_text = "\n".join(cell.text for t in doc.tables for row in t.rows for cell in row.cells)
        combined_text = full_text + "\n" + table_text
        self.assertIn("ST. XAVIER'S HIGH SCHOOL", full_text)
        self.assertIn("ACIDS & BASES MID-TERM", full_text)
        self.assertIn("SECTION A", combined_text)
        self.assertIn("SECTION B", combined_text)
        self.assertIn("SECTION C", combined_text)

        # Part 1 Verification: A4 layout, dynamic running header & footer
        sec = doc.sections[0]
        self.assertAlmostEqual(sec.page_width.inches, 8.27, places=2)
        self.assertAlmostEqual(sec.page_height.inches, 11.69, places=2)
        self.assertTrue(sec.different_first_page_header_footer)
        hdr_text = sec.header.paragraphs[0].text
        self.assertIn("ACIDS & BASES MID-TERM", hdr_text)
        self.assertIn("Question Generation System", hdr_text)
        ftr_text = sec.footer.paragraphs[0].text
        self.assertIn("Page", ftr_text)
        self.assertIn("of", ftr_text)

        # Part 3 Verification: Formal academic section banners & non-wrapping ruled lines
        sec_tbls = [t for t in doc.tables if len(t.columns) == 2 and "SECTION A" in t.rows[0].cells[0].text]
        self.assertTrue(len(sec_tbls) >= 1)
        import docx.oxml.ns
        ruled_paragraphs = [
            p for p in doc.paragraphs
            if p._p.pPr is not None and p._p.pPr.find(docx.oxml.ns.qn("w:pBdr")) is not None
        ]
        self.assertGreater(len(ruled_paragraphs), 0)

    def test_docx_export_answer_key(self):
        from papers.docx_export import ExamPaperDocxService
        service = ExamPaperDocxService()
        buf = service.generate_answer_key(self.version)
        self.assertGreater(len(buf.getvalue()), 1000)
        import docx
        doc = docx.Document(buf)
        full_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("ANSWER KEY", full_text)
        self.assertIn("CORRECT ANSWER:", full_text)

    def test_docx_export_api_endpoints(self):
        from rest_framework.test import APIClient
        import json
        client = APIClient()
        client.force_authenticate(user=self.teacher)

        # 1. Student Paper Docx Export
        overrides = json.dumps({"102": 8})
        res = client.get(
            f"/api/papers/{self.paper.id}/versions/{self.version.id}/export-docx/?target=paper&lines_per_mark=3&overrides={overrides}"
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertIn("Question_Paper.docx", res["Content-Disposition"])
        self.assertGreater(len(res.content), 1000)

        # 2. Teacher Answer Key Docx Export
        res_key = client.get(
            f"/api/papers/{self.paper.id}/versions/{self.version.id}/export-docx/?target=answer-key"
        )
        self.assertEqual(res_key.status_code, 200)
        self.assertEqual(res_key["Content-Type"], "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertIn("Answer_Key.docx", res_key["Content-Disposition"])

    def test_docx_export_title_subject_sanitization_and_filename(self):
        """Part 2: Verify raw title/subject OCR noise is sanitized in DOCX and download filename."""
        from papers.models import Paper, PaperVersion, VersionStatus
        from papers.docx_export import ExamPaperDocxService
        import docx

        noisy_paper = Paper.objects.create(
            title="kech201: --- [Page 1] ---",
            created_by=self.teacher,
            school=self.school,
            chapter=self.chapter,
            subjects=["kech201.pdf", "Page 1", "---", "Chemistry"],
        )
        noisy_version = PaperVersion.objects.create(
            paper=noisy_paper,
            version_label="B",
            total_marks=5.0,
            status=VersionStatus.FINALIZED,
            question_snapshot=self.version.question_snapshot[:1],
        )

        service = ExamPaperDocxService()
        buf = service.generate_student_paper(noisy_version)
        doc = docx.Document(buf)
        full_text = "\n".join(p.text for p in doc.paragraphs)

        # Title cleaned to Chemistry Exam Paper
        self.assertIn("CHEMISTRY EXAM PAPER", full_text)
        self.assertNotIn("--- [PAGE 1] ---", full_text)

        # Subjects filtered to exclude .pdf and page markers
        self.assertIn("SUBJECT: Chemistry", full_text)
        self.assertNotIn("kech201.pdf", full_text)

        # Candidate table calibrated width
        candidate_tbl = doc.tables[0]
        self.assertAlmostEqual(candidate_tbl.rows[0].cells[0].width.inches, 3.58, places=2)

        # API download filename check
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.teacher)
        res = client.get(f"/api/papers/{noisy_paper.id}/versions/{noisy_version.id}/export-docx/?target=paper")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Chemistry_Exam_Paper_Version_B_Question_Paper.docx", res["Content-Disposition"])

    def test_pdf_inspect_and_paper_generation_flow(self):
        """
        Verify the fast multimodal teacher PDF workflow:
        1. POST /api/papers/inspect-pdf/ -> extracts text and embedded images in <2 seconds.
        2. POST /api/papers/ with source_mode='pdf' and selected figures.
        3. POST /api/papers/{id}/select-questions/ -> returns generated questions with diagram attachments.
        4. POST /api/papers/{id}/versions/ with questions_data -> creates snapshot preserving diagrams.
        """
        from rest_framework.test import APIClient
        from django.core.files.uploadedfile import SimpleUploadedFile
        import pymupdf
        import io
        from PIL import Image

        # Build in-memory test PDF with text and a test figure
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((50, 50), "Chapter 5: Cell Biology and Organization.\nFigure 5.1: Structure of a plant cell.\nCells contain nucleus, mitochondria, and cell wall.")
        
        from PIL import ImageDraw
        test_img = Image.new("RGB", (160, 160), color="white")
        draw = ImageDraw.Draw(test_img)
        draw.rectangle([20, 20, 140, 140], fill="blue", outline="red", width=4)
        draw.line([0, 0, 160, 160], fill="green", width=5)
        img_bytes_io = io.BytesIO()
        test_img.save(img_bytes_io, format="PNG")
        page.insert_image(pymupdf.Rect(50, 100, 210, 260), stream=img_bytes_io.getvalue())
        pdf_bytes = doc.write()
        doc.close()

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        # 1. Inspect PDF
        uploaded_pdf = SimpleUploadedFile("Cell_Biology.pdf", pdf_bytes, content_type="application/pdf")
        inspect_res = client.post("/api/papers/inspect-pdf/", {"file": uploaded_pdf}, format="multipart")
        self.assertEqual(inspect_res.status_code, 200)
        inspect_data = inspect_res.data
        self.assertIn("inspection_id", inspect_data)
        self.assertEqual(inspect_data["page_count"], 1)
        self.assertGreater(inspect_data["figure_count"], 0)
        fig_id = inspect_data["figures"][0]["figure_id"]

        # 1b. Test Dedicated Diagram Asset Streaming View (bypasses CORS/cookie blocks)
        asset_res = client.get(f"/api/papers/diagram-asset/{fig_id}/")
        self.assertEqual(asset_res.status_code, 200)
        self.assertEqual(asset_res["Content-Type"], "image/png")

        # 2. Create Paper Shell from PDF with selected figure
        create_res = client.post(
            "/api/papers/",
            {
                "title": "Cell Biology Unit Test",
                "instructions": "Answer all diagram-based questions.",
                "duration_minutes": 45,
                "total_question_count": 3,
                "specifications": {
                    "source_mode": "pdf",
                    "inspection_id": inspect_data["inspection_id"],
                    "selected_figure_ids": [fig_id],
                    "contribute_to_bank": True,
                },
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        paper_id = create_res.data["id"]

        # 3. Select / Generate Candidate Questions using Structured Mark Rubric
        gen_res = client.post(
            f"/api/papers/{paper_id}/select-questions/",
            {
                "difficulty": "MEDIUM",
                "mark_distribution": [
                    {"marks": 1, "count": 2, "question_types": ["MCQ"]},
                    {"marks": 5, "count": 1, "question_types": ["LONG_ANSWER"]},
                ],
                "quantity": 3,
            },
            format="json",
        )
        self.assertEqual(gen_res.status_code, 200)
        self.assertEqual(len(gen_res.data["questions"]), 3)
        # Verify smart diagram allocation: exactly 1 diagram question, 2 text MCQs
        diagram_qs = [q for q in gen_res.data["questions"] if q.get("diagram")]
        self.assertEqual(len(diagram_qs), 1, "Only 1 question should have the selected diagram attached.")
        mcq_qs = [q for q in gen_res.data["questions"] if q.get("question_type") == "MCQ"]
        self.assertEqual(len(mcq_qs), 2, "2 questions should be text-based MCQs matching rubric.")

        # 4. Create Version snapshot directly from questions_data
        version_res = client.post(
            f"/api/papers/{paper_id}/versions/",
            {
                "questions_data": gen_res.data["questions"],
                "version_label": "A",
                "status": "DRAFT",
            },
            format="json",
        )
        self.assertEqual(version_res.status_code, 201)
        self.assertEqual(version_res.data["version_label"], "A")
        self.assertGreater(version_res.data["total_marks"], 0)
        self.assertEqual(len(version_res.data["question_snapshot"]), 3)


class ModalityRendererAndSectionHeaderTests(TestCase):
    """
    Tests for Bug 7 (Modality Renderers - Tables & Code Blocks)
    and Bug 8 (Dynamic Section Header Marks & Instructions).
    """

    def test_docx_export_content_blocks_parsing(self):
        from papers.docx_export import ExamPaperDocxService
        service = ExamPaperDocxService()

        # Test mixed text + table + code
        raw_text = (
            "From the following ledger details:\n"
            "| Date | Particulars | Debit | Credit |\n"
            "| --- | --- | --- | --- |\n"
            "| 2024-01-01 | Cash A/c | 50000 | 0 |\n"
            "| 2024-01-02 | Capital A/c | 0 | 50000 |\n"
            "Execute the following python script:\n"
            "```python\n"
            "def balance(cr, dr):\n"
            "    return cr - dr\n"
            "```\n"
            "State the final net balance."
        )

        blocks = service._parse_content_blocks(raw_text)
        self.assertEqual(len(blocks), 5)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertEqual(blocks[1]["type"], "table")
        self.assertEqual(len(blocks[1]["headers"]), 4)
        self.assertEqual(len(blocks[1]["rows"]), 2)
        self.assertEqual(blocks[2]["type"], "text")
        self.assertEqual(blocks[3]["type"], "code")
        self.assertEqual(blocks[3]["lang"], "python")
        self.assertIn("def balance", blocks[3]["content"])
        self.assertEqual(blocks[4]["type"], "text")

    def test_section_headers_uniform_vs_heterogeneous_marks(self):
        from papers.publishing import PaperPublishingService
        from papers.models import PaperVersion, Paper
        from schools.models import School
        from users.models import User

        school = School.objects.create(name="Header Test School")
        user = User.objects.create_user(username="test_head_teacher", password="pw", school=school)
        paper = Paper.objects.create(title="Mark Test Paper", created_by=user, school=school)

        # Case 1: Uniform 2-mark questions in VSA
        uniform_vsa_snapshot = [
            {"id": "q1", "question_text": "What is goodwill?", "question_type": "SHORT_ANSWER", "marks": 2.0},
            {"id": "q2", "question_text": "Define sacrificing ratio.", "question_type": "SHORT_ANSWER", "marks": 2.0},
        ]
        version_uniform = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            total_marks=4.0,
            question_snapshot=uniform_vsa_snapshot,
        )

        service = PaperPublishingService()
        sections_uniform = service.compile_sections(version_uniform)
        self.assertEqual(len(sections_uniform), 1)
        self.assertIn("(2 Marks Each)", sections_uniform[0].title)
        self.assertIn("carry 2 marks each", sections_uniform[0].instructions)

        # Case 2: Heterogeneous/varied marks in VSA (e.g. 1.5 marks and 2.0 marks)
        varied_vsa_snapshot = [
            {"id": "q1", "question_text": "Short definition 1", "question_type": "SHORT_ANSWER", "marks": 1.5},
            {"id": "q2", "question_text": "Short definition 2", "question_type": "SHORT_ANSWER", "marks": 2.0},
        ]
        version_varied = PaperVersion.objects.create(
            paper=paper,
            version_label="B",
            total_marks=3.5,
            question_snapshot=varied_vsa_snapshot,
        )

        sections_varied = service.compile_sections(version_varied)
        self.assertEqual(len(sections_varied), 1)
        self.assertNotIn("(2 Marks Each)", sections_varied[0].title)
        self.assertNotIn("carry 2 marks each", sections_varied[0].instructions)
        self.assertIn("Marks for each question are indicated against it", sections_varied[0].instructions)
    def test_rtl_urdu_docx_formatting(self):
        from papers.docx_export import ExamPaperDocxService
        import docx

        service = ExamPaperDocxService()
        urdu_text = "کھاتہ داری کی تعریف کریں اور اس کے بنیادی اصول بیان کریں۔"
        self.assertTrue(service._is_rtl_text(urdu_text))
        self.assertFalse(service._is_rtl_text("Define accounting and its basic principles."))

        doc = docx.Document()
        p = doc.add_paragraph()
        service._set_paragraph_rtl(p)
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        self.assertEqual(p.alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertIsNotNone(p._p.pPr.find(docx.oxml.ns.qn("w:bidi")))

    def test_two_column_match_table_parsing(self):
        from papers.docx_export import ExamPaperDocxService

        service = ExamPaperDocxService()
        match_text = (
            "Match the following items in Column I with Column II:\n\n"
            "Column I              Column II\n"
            "(a) Igneous rock      (p) Granite\n"
            "(b) Sedimentary       (q) Sandstone\n"
            "(c) Metamorphic       (r) Marble\n\n"
            "Choose the correct option code:"
        )
        blocks = service._parse_content_blocks(match_text)
        self.assertEqual(len(blocks), 3)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertEqual(blocks[1]["type"], "table")
        self.assertEqual(blocks[1]["headers"], ["Column I", "Column II"])
        self.assertEqual(len(blocks[1]["rows"]), 3)
        self.assertIn("(a) Igneous rock", blocks[1]["rows"][0][0])
        self.assertIn("(p) Granite", blocks[1]["rows"][0][1])
        self.assertEqual(blocks[2]["type"], "text")

    def test_case_study_shared_passage_deduplication(self):
        from papers.publishing import PaperPublishingService
        from papers.models import PaperVersion, Paper
        from schools.models import School
        from users.models import User

        school = School.objects.create(name="Passage Test School")
        user = User.objects.create_user(username="test_passage_teacher", password="pw", school=school)
        paper = Paper.objects.create(title="Case Study Test Paper", created_by=user, school=school)

        shared_passage = (
            "Read the following case study carefully and answer the questions that follow:\n"
            "Greenwood Ltd. is a manufacturing firm producing sustainable packaging products. "
            "In the financial year 2025-26, the company achieved a total revenue of 10 crores. "
            "The operating costs were 6 crores and interest charges were 50 lakhs."
        )

        q1_text = f"{shared_passage}\n\nWhat is the operating profit of Greenwood Ltd. for the year?"
        q2_text = f"{shared_passage}\n\nCalculate the net interest coverage ratio of the company."

        raw_snapshot = [
            {"id": "q1", "question_text": q1_text, "question_type": "SHORT_ANSWER", "marks": 4.0},
            {"id": "q2", "question_text": q2_text, "question_type": "SHORT_ANSWER", "marks": 4.0},
        ]

        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            total_marks=8.0,
            question_snapshot=raw_snapshot,
        )

        service = PaperPublishingService()
        sections = service.compile_sections(version)
        self.assertEqual(len(sections), 1)
        qs = sections[0].questions
        self.assertEqual(len(qs), 2)

        # First question carries the shared passage
        self.assertIn("Greenwood Ltd.", qs[0].case_study_passage)
        self.assertIn("What is the operating profit", qs[0].question_text)
        self.assertNotIn("Read the following case study", qs[0].question_text)

        # Second question does not repeat the passage in question_text
        self.assertEqual(qs[1].case_study_passage, "")
        self.assertIn("Calculate the net interest coverage", qs[1].question_text)
        self.assertNotIn("Read the following case study", qs[1].question_text)

    def test_docx_export_diagram_embedding_and_caption_cleaning(self):
        from papers.docx_export import ExamPaperDocxService
        from papers.publishing import FormattedExamQuestion
        import base64
        import docx
        import io
        from PIL import Image

        service = ExamPaperDocxService()

        # 1. Verify clean_academic_caption across OCR distortions & textbook fonts
        self.assertEqual(
            service.clean_academic_caption("3DpHU FKURPDWRJUDpK"),
            "Paper Chromatography",
        )
        self.assertEqual(
            service.clean_academic_caption("Cfd. 1: Human Heart (Water and carbon formed on oxidation...)"),
            "Fig. 1: Human Heart",
        )
        self.assertEqual(
            service.clean_academic_caption("6IMmLE DIpTILLATION FLApK"),
            "Simple Distillation Flask",
        )
        self.assertEqual(service.clean_academic_caption(""), "")
        self.assertEqual(service.clean_academic_caption(None), "")

        # 2. Test base64 data URI diagram embedding in Student Question Paper
        img = Image.new("RGB", (120, 80), color="blue")
        img_io = io.BytesIO()
        img.save(img_io, format="PNG")
        b64_str = base64.b64encode(img_io.getvalue()).decode("utf-8")
        data_uri = f"data:image/png;base64,{b64_str}"

        q_diag = FormattedExamQuestion(
            section="A",
            section_question_number=1,
            global_question_number=1,
            question_id=201,
            question_text="Identify the parts labeled in the chromatography setup shown below.",
            question_type="MCQ",
            marks=1.0,
            difficulty="MEDIUM",
            options={"A": "Beaker", "B": "Flask", "C": "Burette", "D": "Pipette"},
            correct_answer="B",
            diagram={
                "title": "3DpHU FKURPDWRJUDpK",
                "image_url": data_uri,
            },
        )

        doc = docx.Document()
        service._add_student_question(doc, q_diag, blank_lines=0, line_style="dotted")
        doc_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Paper Chromatography", doc_text)
        self.assertGreater(len(doc.inline_shapes), 0)

        # 3. Test Teacher Answer Key diagram parity
        doc_t = docx.Document()
        service._add_teacher_solution(doc_t, q_diag)
        doc_t_text = "\n".join(p.text for p in doc_t.paragraphs)
        self.assertIn("Paper Chromatography", doc_t_text)
        self.assertIn("CORRECT ANSWER:", doc_t_text)
        self.assertGreater(len(doc_t.inline_shapes), 0)

        # 4. Test missing image bytes fallback callout
        q_fallback = FormattedExamQuestion(
            section="B",
            section_question_number=1,
            global_question_number=2,
            question_id=202,
            question_text="Refer to the apparatus shown in the figure.",
            question_type="SHORT_ANSWER",
            marks=2.0,
            difficulty="MEDIUM",
            correct_answer="Distillation setup",
            diagram={
                "title": "6IMmLE DIpTILLATION FLApK",
                "figure_id": "non_existent_figure_999",
            },
        )
        doc_fb = docx.Document()
        service._add_student_question(doc_fb, q_fallback, blank_lines=0, line_style="dotted")
        fb_text = "\n".join(p.text for p in doc_fb.paragraphs)
        self.assertIn("[Diagram: Simple Distillation Flask]", fb_text)

    def test_docx_export_math_latex_and_specialized_modalities(self):
        from papers.docx_export import ExamPaperDocxService
        from papers.publishing import FormattedExamQuestion
        import docx

        service = ExamPaperDocxService()

        # 1. Mathematical LaTeX Typography & Subscript/Superscript Runs
        doc_math = docx.Document()
        p_math = doc_math.add_paragraph()
        math_text = r"Given circle equation $x^2 + y^2 = 25$ and chemical acid $2\text{H}_2 + \text{O}_2 \rightarrow 2\text{H}_2\text{O}$ at $100^\circ\text{C}$, find $\alpha + \beta = \pi$."
        service._add_math_runs(p_math, math_text)

        sub_runs = [r.text for r in p_math.runs if r.font.subscript]
        sup_runs = [r.text for r in p_math.runs if r.font.superscript]
        full_runs_text = "".join(r.text for r in p_math.runs)

        self.assertIn("2", sub_runs)  # H_2 and H_2O
        self.assertIn("2", sup_runs)  # x^2 and y^2
        self.assertIn("→", full_runs_text)  # \rightarrow operator
        self.assertIn("α", full_runs_text)  # Greek \alpha
        self.assertIn("β", full_runs_text)  # Greek \beta
        self.assertIn("π", full_runs_text)  # Greek \pi

        # 2. Chemistry SMILES 2D Molecular Box
        q_chem = FormattedExamQuestion(
            section="B",
            section_question_number=1,
            global_question_number=3,
            question_id=301,
            question_text="Examine the organic structure shown below:\n```smiles\nc1ccccc1\n```\nState its IUPAC name and aromatic stability.",
            question_type="SHORT_ANSWER",
            marks=3.0,
            difficulty="MEDIUM",
            correct_answer="Benzene (C6H6) is aromatic due to 6 pi electron delocalization per Huckel rule.",
        )
        doc_chem = docx.Document()
        service._add_student_question(doc_chem, q_chem, blank_lines=0, line_style="dotted")
        chem_text = "\n".join(cell.text for t in doc_chem.tables for row in t.rows for cell in row.cells)
        self.assertIn("2D CHEMICAL STRUCTURE", chem_text)
        self.assertIn("Benzene", chem_text)
        self.assertIn("C₆H₆", chem_text)
        self.assertIn("c1ccccc1", chem_text)
        # Verify 2D diagram picture was embedded
        self.assertGreater(len(doc_chem.inline_shapes), 0)

        # 3. Biological Cladogram Box
        q_clado = FormattedExamQuestion(
            section="B",
            section_question_number=2,
            global_question_number=4,
            question_id=302,
            question_text="Analyze the taxonomic hierarchy given below:\n```cladogram\nKingdom: Animalia (Animals)\n├── Phylum: Chordata (Vertebrates)\n└── Class: Mammalia (Mammals)\n```\nIdentify the shared primitive characteristics.",
            question_type="SHORT_ANSWER",
            marks=3.0,
            difficulty="MEDIUM",
            correct_answer="Notochord, dorsal nerve cord, post-anal tail.",
        )
        doc_clado = docx.Document()
        service._add_student_question(doc_clado, q_clado, blank_lines=0, line_style="dotted")
        clado_text = "\n".join(cell.text for t in doc_clado.tables for row in t.rows for cell in row.cells)
        self.assertIn("TAXONOMIC HIERARCHY", clado_text)
        self.assertIn("[KINGDOM]", clado_text)
        self.assertIn("[PHYLUM]", clado_text)
        self.assertIn("[CLASS]", clado_text)
        self.assertIn("Animalia", clado_text)
        self.assertIn("Chordata", clado_text)
        self.assertIn("Mammalia", clado_text)

        # 4. Geography India Outline Map Work Container
        q_map = FormattedExamQuestion(
            section="C",
            section_question_number=1,
            global_question_number=5,
            question_id=303,
            question_text="Locate the following spatial features:\n```mapwork\nA major seaport on the western coast\nAn iron and steel plant in eastern India\n```\nWrite your answers against the corresponding letters.",
            question_type="LONG_ANSWER",
            marks=5.0,
            difficulty="HARD",
            correct_answer="A - Kandla/Mumbai; B - Jamshedpur/Bokaro.",
        )
        doc_map = docx.Document()
        service._add_student_question(doc_map, q_map, blank_lines=0, line_style="dotted")
        map_text = "\n".join(cell.text for t in doc_map.tables for row in t.rows for cell in row.cells)
        self.assertIn("SECTION MAP WORK", map_text)
        self.assertIn("OUTLINE MAP OF INDIA", map_text)
        self.assertIn("Answer (A):", map_text)
        self.assertIn("Answer (B):", map_text)
        self.assertIn("Tie this completed outline map securely", map_text)
        # Verify map image was embedded into document
        self.assertGreater(len(doc_map.inline_shapes), 0)

    def test_paper_patch_subjects_and_user_modified_subject_preservation(self):
        """Verify PATCH /api/papers/{id}/ updates subjects and preserves user-modified titles/subjects."""
        from rest_framework.test import APIClient
        from schools.models import School
        from users.models import User, Capability

        school = School.objects.create(name="Patch Test School")
        user = User.objects.create_user(username="test_patch_teacher", password="pw", school=school)
        from users.models import UserCapability
        cap, _ = Capability.objects.get_or_create(name="CREATE_PAPER")
        UserCapability.objects.create(user=user, capability=cap)

        client = APIClient()
        client.force_authenticate(user=user)

        # 1. Create a paper with initial guessed subject
        paper = Paper.objects.create(
            title="Science Exam Paper",
            created_by=user,
            school=school,
            subjects=["Science"],
            specifications={"source_mode": "pdf", "detected_subject": "Science"},
            duration_minutes=60,
        )

        # 2. Teacher modifies the subject and title via PATCH
        res = client.patch(
            f"/api/papers/{paper.id}/",
            {
                "title": "Advanced Organic Chemistry Unit Test",
                "subjects": ["Organic Chemistry"],
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        paper.refresh_from_db()
        self.assertEqual(paper.title, "Advanced Organic Chemistry Unit Test")
        self.assertEqual(paper.subjects, ["Organic Chemistry"])
        self.assertEqual(paper.specifications.get("detected_subject"), "Organic Chemistry")
        self.assertTrue(paper.specifications.get("subject_modified_by_user"))


class AsyncLargePdfPacedGenerationTests(TestCase):
    def setUp(self):
        from schools.models import School
        from users.models import User, Capability, CapabilityName, UserCapability

        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)

        self.school = School.objects.create(name="Async PDF School")
        self.teacher = User.objects.create_user(
            username="async_teacher", password="pw", school=self.school
        )
        UserCapability.objects.create(
            user=self.teacher,
            capability=Capability.objects.get(name=CapabilityName.CREATE_PAPER),
        )
        self.other_teacher = User.objects.create_user(
            username="other_async_teacher", password="pw", school=self.school
        )
        UserCapability.objects.create(
            user=self.other_teacher,
            capability=Capability.objects.get(name=CapabilityName.CREATE_PAPER),
        )

    def test_large_pdf_chunking_covers_all_pages_beyond_35(self):
        from generation.services.llm_generation import LLMQuestionGenerationService

        svc = LLMQuestionGenerationService(api_key="")
        # Build synthetic 90-page PDF text (~1,500 chars/page)
        pages_text = "\n\n".join(
            f"--- [Page {p}] ---\nSection {p} covers key physics principles and equations. " * 25
            for p in range(1, 91)
        )
        chunks = svc._split_text_into_page_chunks(pages_text, max_tokens_per_chunk=5000)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertEqual(chunks[0]["page_start"], 1)
        self.assertEqual(chunks[-1]["page_end"], 90)

        # Even if teacher asks for 6 MCQs in 1 tier, batches spread across chunks > 35 pages
        batches = svc._plan_batches(
            {"mark_distribution": [{"marks": 1, "count": 6, "question_types": ["MCQ"]}]},
            target_quantity=6,
            page_chunks=chunks,
        )
        self.assertGreaterEqual(len(batches), 3)
        covered_ranges = [b["constraints"].get("_page_range") for b in batches]
        self.assertTrue(any("90" in str(r) or "Pages " in str(r) for r in covered_ranges))

    def test_async_generate_endpoints_and_runner_flow(self):
        from unittest.mock import patch
        from rest_framework.test import APIClient
        from papers.models import GenerationJobStatus, PaperGenerationJob
        from papers.services.async_generator import AsyncPaperGenerationRunner

        long_text = "\n\n".join(
            f"--- [Page {p}] ---\nForce equals mass times acceleration on page {p}. Kinetic energy is half m v squared. " * 10
            for p in range(1, 45)
        )
        paper = Paper.objects.create(
            title="44-Page Physics Book Test",
            created_by=self.teacher,
            school=self.school,
            subjects=["Physics"],
            specifications={
                "source_mode": "pdf",
                "pdf_filename": "physics_44p.pdf",
                "pdf_page_count": 44,
                "extracted_text": long_text,
            },
            duration_minutes=60,
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        # Mock thread spawn so test executes job deterministically inline after POST
        with patch("papers.services.async_generator.threading.Thread") as mock_thread:
            mock_thread.return_value.start.return_value = None
            start_res = client.post(
                f"/api/papers/{paper.id}/generate-async/",
                {
                    "total_marks": 10,
                    "quantity": 6,
                    "mark_distribution": [{"marks": 1, "count": 6, "question_types": ["MCQ"]}],
                },
                format="json",
            )
            self.assertEqual(start_res.status_code, status.HTTP_202_ACCEPTED)
            job_id = start_res.data["job_id"]
            self.assertEqual(start_res.data["status"], GenerationJobStatus.QUEUED)
            self.assertEqual(start_res.data["total_pages"], 44)

        # Run job execution inline
        AsyncPaperGenerationRunner.execute_job(job_id)

        poll_res = client.get(f"/api/papers/{paper.id}/generation-jobs/{job_id}/")
        self.assertEqual(poll_res.status_code, status.HTTP_200_OK)
        self.assertEqual(poll_res.data["status"], GenerationJobStatus.COMPLETED)
        self.assertGreater(len(poll_res.data["questions"]), 0)

        # Other teacher in same school cannot access this teacher's paper job
        client.force_authenticate(user=self.other_teacher)
        other_res = client.get(f"/api/papers/{paper.id}/generation-jobs/{job_id}/")
        self.assertEqual(other_res.status_code, status.HTTP_404_NOT_FOUND)

    def test_async_full_scan_handwritten_pdf_ocr_and_diagrams(self):
        """Verify 10+ page scanned/handwritten PDF processes all pages with combined OCR+Diagram Vision."""
        import os
        from unittest.mock import patch
        import pymupdf
        from django.core.files.uploadedfile import SimpleUploadedFile
        from rest_framework.test import APIClient
        from papers.models import GenerationJobStatus
        from papers.services.async_inspector import AsyncPdfInspectionRunner

        # Build a 12-page raster-only scanned PDF (0 digital words per page)
        doc = pymupdf.open()
        for idx in range(12):
            page = doc.new_page()
            # Draw geometric shapes on pages 1 and 7 so diagram crops are valid non-blank images
            page.draw_rect(pymupdf.Rect(80, 120, 320, 320), color=(0, 0, 1), width=2)
            page.draw_circle(pymupdf.Point(200, 220), 60, color=(1, 0, 0), width=2)
        pdf_bytes = doc.tobytes()
        doc.close()

        client = APIClient()
        client.force_authenticate(user=self.teacher)
        upload = SimpleUploadedFile(
            "handwritten_notes_12p.pdf", pdf_bytes, content_type="application/pdf"
        )

        with patch("papers.services.async_inspector.threading.Thread") as mock_thread:
            mock_thread.return_value.start.return_value = None
            res = client.post("/api/papers/inspect-pdf-async/", {"file": upload}, format="multipart")
            self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
            job_id = res.data["job_id"]
            self.assertEqual(res.data["total_pages"], 12)
            temp_path = mock_thread.call_args.kwargs.get("args", mock_thread.call_args[1].get("args"))[1]

        def fake_vision_json(**kwargs):
            return {
                "text": "Linear Algebra Note: $Ax = \\lambda x$ determinant trace proof.",
                "diagrams": [
                    {
                        "caption": "Fig 1.1: Matrix Transformation",
                        "diagram_type": "GRAPH",
                        "box_2d": [120, 100, 500, 650],
                    }
                ],
            }

        with patch(
            "papers.services.pdf_harvester.PdfInspectionService._get_gemini_api_key",
            return_value="fake-key-for-test",
        ), patch(
            "papers.services.pdf_harvester.PdfInspectionService._invoke_vision_gemini_json",
            side_effect=fake_vision_json,
        ):
            AsyncPdfInspectionRunner.execute_job(job_id, temp_path)

        self.assertFalse(os.path.exists(temp_path))
        status_res = client.get(f"/api/papers/inspect-jobs/{job_id}/")
        self.assertEqual(status_res.status_code, status.HTTP_200_OK)
        self.assertEqual(status_res.data["status"], GenerationJobStatus.COMPLETED)
        self.assertEqual(status_res.data["processed_pages"], 12)
        self.assertEqual(status_res.data["ocr_pages_count"], 12)
        self.assertEqual(status_res.data["figures_found"], 12)
        self.assertIn("Page 12 OCR", status_res.data["result"]["full_text"])

        # Other teacher cannot poll this inspection job
        client.force_authenticate(user=self.other_teacher)
        other_res = client.get(f"/api/papers/inspect-jobs/{job_id}/")
        self.assertEqual(other_res.status_code, status.HTTP_404_NOT_FOUND)

    def test_queued_inspection_not_marked_stale_while_another_scan_runs(self):
        """A QUEUED job waiting behind an active RUNNING job must stay QUEUED past stale cutoff."""
        from datetime import timedelta
        from django.utils import timezone
        from papers.models import GenerationJobStatus, PdfInspectionJob
        from papers.services.async_inspector import serialize_inspection_job

        active = PdfInspectionJob.objects.create(
            created_by=self.teacher,
            filename="active_100p.pdf",
            status=GenerationJobStatus.RUNNING,
            total_pages=100,
        )
        queued = PdfInspectionJob.objects.create(
            created_by=self.other_teacher,
            filename="queued_next.pdf",
            status=GenerationJobStatus.QUEUED,
            total_pages=20,
        )
        PdfInspectionJob.objects.filter(pk=queued.pk).update(
            updated_at=timezone.now() - timedelta(minutes=10)
        )
        queued.refresh_from_db()

        # While another scan is actively running, queued job stays QUEUED
        data_while_busy = serialize_inspection_job(queued)
        self.assertEqual(data_while_busy["status"], GenerationJobStatus.QUEUED)

        # Once no active job is running, a truly abandoned queued job transitions to FAILED
        active.status = GenerationJobStatus.COMPLETED
        active.save(update_fields=["status", "updated_at"])
        data_after_idle = serialize_inspection_job(queued)
        self.assertEqual(data_after_idle["status"], GenerationJobStatus.FAILED)

    def test_tiered_async_pdf_generation_and_bulk_finalize(self):
        """Phase 3: Multi-tier generation preserves exact tiers (2,5,10) and variant counts."""
        from unittest.mock import patch
        from rest_framework.test import APIClient
        from content.models import Book, Chapter
        from generation.interfaces import QuestionDraft
        from papers.models import GenerationJobStatus, Paper, PaperVersion, VersionStatus
        from papers.services.tiered_generation import AsyncTieredGenerationRunner

        book = Book.objects.create(title="Physics", subject="Physics", grade="11")
        chapter = Chapter.objects.create(book=book, title="Motion", chapter_order=1)
        paper = Paper.objects.create(
            title="Physics Tiered Test",
            created_by=self.teacher,
            school=self.school,
            chapter=chapter,
            duration_minutes=60,
            total_question_count=2,
            specifications={
                "source_mode": "pdf",
                "extracted_text": "--- [Page 1] ---\nNewton laws of motion F=ma and momentum.\n--- [Page 2] ---\nWork energy theorem and power.",
                "pdf_filename": "physics_ch1.pdf",
                "pdf_page_count": 2,
            },
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        payload = {
            "tier_configs": [
                {"tier": 2, "variant_count": 2},
                {"tier": 5, "variant_count": 3},
                {"tier": 10, "variant_count": 1},
            ],
            "auto_finalize": False,
            "constraints": {
                "total_marks": 3,
                "mark_distribution": [
                    {"marks": 1, "count": 1, "question_types": ["MCQ"]},
                    {"marks": 2, "count": 1, "question_types": ["SHORT_ANSWER"]},
                ],
            },
        }

        with patch("papers.services.tiered_generation.threading.Thread") as mock_thread:
            mock_thread.return_value.start.return_value = None
            res = client.post(f"/api/papers/{paper.id}/generate-tiered-async/", payload, format="json")
            self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
            job_id = res.data["job_id"]
            self.assertEqual(res.data["mode"], "tiered")

        fake_drafts = [
            QuestionDraft(
                question_text="What is the SI unit of force?",
                question_type="MCQ",
                marks=1.0,
                difficulty="EASY",
                learner_level="BEGINNER",
                options={"A": "Joule", "B": "Newton", "C": "Watt", "D": "Ohm"},
                correct_answer="B",
            ),
            QuestionDraft(
                question_text="State Newton's second law of motion $F = ma$.",
                question_type="SHORT_ANSWER",
                marks=2.0,
                difficulty="EASY",
                learner_level="BEGINNER",
                options=None,
                correct_answer="Rate of change of momentum equals net external force.",
            ),
        ]

        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            return_value=fake_drafts,
        ):
            AsyncTieredGenerationRunner.execute_job(job_id)

        poll = client.get(f"/api/papers/{paper.id}/generation-jobs/{job_id}/")
        self.assertEqual(poll.status_code, status.HTTP_200_OK)
        self.assertEqual(poll.data["status"], GenerationJobStatus.COMPLETED)
        self.assertEqual(poll.data["mode"], "tiered")
        self.assertEqual(len(poll.data["tier_summary"]), 3)

        versions = list(PaperVersion.objects.filter(paper=paper).order_by("proficiency_tier", "variant_index"))
        self.assertEqual(len(versions), 6)
        labels_and_tiers = [(v.version_label, v.proficiency_tier, v.variant_index, v.status) for v in versions]
        self.assertIn(("T2-S1", 2, 1, VersionStatus.DRAFT), labels_and_tiers)
        self.assertIn(("T2-S2", 2, 2, VersionStatus.DRAFT), labels_and_tiers)
        self.assertIn(("T5-S3", 5, 3, VersionStatus.DRAFT), labels_and_tiers)
        self.assertIn(("T10-S1", 10, 1, VersionStatus.DRAFT), labels_and_tiers)

        # Saved base constraints enable Phase 4 gap catch-up without re-entering rubric
        paper.refresh_from_db()
        self.assertIn("tiered_base_constraints", paper.specifications)
        self.assertNotIn("source_text", paper.specifications["tiered_base_constraints"])

        # Bulk finalize all drafts in 1 click
        fin_res = client.post(f"/api/papers/{paper.id}/finalize-all/", {}, format="json")
        self.assertEqual(fin_res.status_code, status.HTTP_200_OK)
        self.assertEqual(fin_res.data["finalized_count"], 6)
        self.assertEqual(PaperVersion.objects.filter(paper=paper, status=VersionStatus.FINALIZED).count(), 6)

    def test_tiered_curriculum_syllabus_bank_generation(self):
        """Phase 3: Curriculum syllabus mode supports multi-tier generation + custom sets."""
        from unittest.mock import patch
        from rest_framework.test import APIClient
        from content.models import Book, Chapter, Difficulty, LearnerLevel, Question, QuestionType, Topic
        from papers.models import GenerationJobStatus, Paper, PaperVersion
        from papers.services.tiered_generation import AsyncTieredGenerationRunner

        book = Book.objects.create(title="Physics Bank", subject="Physics", grade="11")
        chapter = Chapter.objects.create(book=book, title="Laws of Motion", chapter_order=1)
        topic = Topic.objects.create(chapter=chapter, name="Laws of Motion")
        Question.objects.create(
            topic=topic,
            question_text="Define inertia in one sentence.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=2,
            difficulty=Difficulty.EASY,
            learner_level=LearnerLevel.BEGINNER,
            correct_answer="Tendency of an object to resist change in state of motion.",
            bank_source="GLOBAL",
            validation_status="APPROVED",
        )
        Question.objects.create(
            topic=topic,
            question_text="Derive impulse-momentum theorem for variable force.",
            question_type=QuestionType.SHORT_ANSWER,
            marks=2,
            difficulty=Difficulty.HARD,
            learner_level=LearnerLevel.ADVANCED,
            correct_answer="Integral of F dt equals change in momentum.",
            bank_source="GLOBAL",
            validation_status="APPROVED",
        )

        paper = Paper.objects.create(
            title="Syllabus Tiered Quiz",
            created_by=self.teacher,
            school=self.school,
            chapter=chapter,
            duration_minutes=30,
            total_question_count=1,
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)
        with patch("papers.services.tiered_generation.threading.Thread") as mock_thread:
            mock_thread.return_value.start.return_value = None
            res = client.post(
                f"/api/papers/{paper.id}/generate-tiered-async/",
                {
                    "tier_configs": [{"tier": 3, "variant_count": 2}, {"tier": 9, "variant_count": 2}],
                    "auto_finalize": True,
                    "constraints": {"total_marks": 2, "quantity": 1},
                },
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
            job_id = res.data["job_id"]

        AsyncTieredGenerationRunner.execute_job(job_id)
        poll = client.get(f"/api/papers/{paper.id}/generation-jobs/{job_id}/")
        self.assertEqual(poll.data["status"], GenerationJobStatus.COMPLETED)
        self.assertEqual(PaperVersion.objects.filter(paper=paper, proficiency_tier=3).count(), 2)
        self.assertEqual(PaperVersion.objects.filter(paper=paper, proficiency_tier=9).count(), 2)

    def test_phase4_tier_coverage_gap_quick_gen_and_random_locked_delivery(self):
        """
        Phase 4: Class tier coverage reports matched & missing tiers cleanly without error,
        dispatches random tier-locked ONLINE deliveries, supports quick-generating missing
        intermediate tiers from cached PDF text, and supports customizable PRINT packs.
        """
        from unittest.mock import patch
        from rest_framework.test import APIClient
        from schools.models import ClassSection
        from users.models import User, Capability, UserCapability
        from papers.models import Delivery, DeliveryMode, GenerationJobStatus, VersionStatus
        from papers.services.tiered_generation import AsyncTieredGenerationRunner

        # Enroll a multi-tier class (Tiers 2, 3, 5)
        classroom = ClassSection.objects.create(
            standard=10,
            section="A",
            school=self.school,
            class_teacher=self.teacher,
        )
        t2_students = [
            User.objects.create_user(
                username=f"st_t2_{i}",
                password="pass",
                role="Student",
                school=self.school,
                class_section=classroom,
                proficiency_tier=2,
                created_by=self.teacher,
            )
            for i in range(4)
        ]
        t3_students = [
            User.objects.create_user(
                username=f"st_t3_{i}",
                password="pass",
                role="Student",
                school=self.school,
                class_section=classroom,
                proficiency_tier=3,
                created_by=self.teacher,
            )
            for i in range(2)
        ]
        t5_students = [
            User.objects.create_user(
                username=f"st_t5_{i}",
                password="pass",
                role="Student",
                school=self.school,
                class_section=classroom,
                proficiency_tier=5,
                created_by=self.teacher,
            )
            for i in range(2)
        ]

        assign_cap, _ = Capability.objects.get_or_create(name="ASSIGN_TEST")
        UserCapability.objects.get_or_create(user=self.teacher, capability=assign_cap)

        paper = Paper.objects.create(
            title="Calculus Tiered Exam",
            created_by=self.teacher,
            school=self.school,
            subjects=["Mathematics"],
            specifications={
                "source_mode": "pdf",
                "pdf_filename": "calc.pdf",
                "pdf_page_count": 12,
                "extracted_text": "--- [Page 1] ---\nLimits and derivatives. Evaluate d/dx(x^2) and integral of cos(x) dx. " * 12,
                "tiered_base_constraints": {
                    "quantity": 2,
                    "total_marks": 4,
                    "mark_distribution": [{"marks": 2, "count": 2, "question_types": ["MCQ"]}],
                },
            },
            duration_minutes=45,
        )

        # Create finalized versions ONLY for Tiers 2 and 5 (leaving Tier 3 missing!)
        for v_idx in (1, 2):
            PaperVersion.objects.create(
                paper=paper,
                version_label=f"T2-S{v_idx}",
                proficiency_tier=2,
                variant_index=v_idx,
                status=VersionStatus.FINALIZED,
                question_snapshot=[
                    {
                        "question_id": 100 + v_idx,
                        "question_text": f"Tier 2 Variant {v_idx}: What is derivative of x^2?",
                        "question_type": "MCQ",
                        "marks": 2,
                        "difficulty": "EASY",
                        "options": {"A": "2x", "B": "x", "C": "x^2", "D": "2"},
                        "correct_answer": "A",
                    }
                ],
            )
        PaperVersion.objects.create(
            paper=paper,
            version_label="T5-S1",
            proficiency_tier=5,
            variant_index=1,
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {
                    "question_id": 501,
                    "question_text": "Tier 5: Differentiate sin(2x).",
                    "question_type": "MCQ",
                    "marks": 2,
                    "difficulty": "MEDIUM",
                    "options": {"A": "2cos(2x)", "B": "cos(2x)", "C": "-2cos(2x)", "D": "2sin(2x)"},
                    "correct_answer": "A",
                }
            ],
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        # 1. Coverage check detects Tiers 2 & 5 matched, Tier 3 missing (HTTP 200, NOT error)
        cov_res = client.get(f"/api/papers/{paper.id}/tier-coverage/?class_section_id={classroom.id}")
        self.assertEqual(cov_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cov_res.data["summary"]["unassigned_matched_count"], 6)
        self.assertEqual(cov_res.data["summary"]["missing_unassigned_count"], 2)
        self.assertEqual([t["tier"] for t in cov_res.data["matched_tiers"]], [2, 5])
        self.assertEqual([t["tier"] for t in cov_res.data["missing_tiers"]], [3])

        # 2. Dispatch ONLINE to matched students first (Tiers 2 & 5), leaving Tier 3 remaining
        dispatch_res = client.post(
            f"/api/papers/{paper.id}/deliver-tiered/",
            {"mode": "ONLINE", "class_section_id": classroom.id},
            format="json",
        )
        self.assertEqual(dispatch_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(dispatch_res.data["assigned_students_total"], 6)
        self.assertEqual(dispatch_res.data["remaining_unmatched_students_count"], 2)
        self.assertEqual([u["tier"] for u in dispatch_res.data["remaining_unmatched_tiers"]], [3])

        # Verify strict tier lock: Tier 2 students ONLY got T2-*, spread across both T2-S1 & T2-S2 (2 each)
        t2_ids = {s.id for s in t2_students}
        t3_ids = {s.id for s in t3_students}
        t5_ids = {s.id for s in t5_students}

        t2_deliveries = Delivery.objects.filter(
            paper_version__paper=paper,
            paper_version__proficiency_tier=2,
            mode=DeliveryMode.ONLINE,
        )
        self.assertEqual(t2_deliveries.count(), 2)
        assigned_t2_union = set()
        for d in t2_deliveries:
            d_ids = set(d.assigned_students.values_list("id", flat=True))
            self.assertEqual(len(d_ids), 2)
            self.assertTrue(d_ids.issubset(t2_ids))
            self.assertFalse(d_ids & t3_ids)
            self.assertFalse(d_ids & t5_ids)
            assigned_t2_union |= d_ids
        self.assertEqual(assigned_t2_union, t2_ids)

        # 3. Quick-Generate missing Tier 3 using saved extracted_text + tiered_base_constraints
        from generation.services.llm_generation import QuestionDraft
        fake_llm_questions = [
            QuestionDraft(
                question_text="What is the derivative of 3x^2?",
                question_type="MCQ",
                marks=2.0,
                difficulty="EASY",
                learner_level="BEGINNER",
                options={"A": "6x", "B": "3x", "C": "6", "D": "x^3"},
                correct_answer="A",
            ),
            QuestionDraft(
                question_text="Find integral of 2x dx.",
                question_type="MCQ",
                marks=2.0,
                difficulty="EASY",
                learner_level="BEGINNER",
                options={"A": "x^2 + C", "B": "2 + C", "C": "2x^2 + C", "D": "x + C"},
                correct_answer="A",
            ),
        ]
        with patch("papers.services.tiered_generation.threading.Thread") as mock_thread, \
             patch("generation.services.llm_generation.LLMQuestionGenerationService.generate_questions", return_value=fake_llm_questions):
            mock_thread.return_value.start.return_value = None
            qgen_res = client.post(
                f"/api/papers/{paper.id}/generate-tiered-async/",
                {"tier_configs": [{"tier": 3, "variant_count": 2}], "auto_finalize": True, "constraints": {}},
                format="json",
            )
            self.assertEqual(qgen_res.status_code, status.HTTP_202_ACCEPTED)
            q_job_id = qgen_res.data["job_id"]
            AsyncTieredGenerationRunner.execute_job(q_job_id)

        poll = client.get(f"/api/papers/{paper.id}/generation-jobs/{q_job_id}/")
        self.assertEqual(poll.data["status"], GenerationJobStatus.COMPLETED)
        self.assertEqual(PaperVersion.objects.filter(paper=paper, proficiency_tier=3, status=VersionStatus.FINALIZED).count(), 2)

        # 4. Coverage now shows 6 already assigned, 2 Tier 3 unassigned ready, 0 missing
        cov2 = client.get(f"/api/papers/{paper.id}/tier-coverage/?class_section_id={classroom.id}")
        self.assertEqual(cov2.status_code, status.HTTP_200_OK)
        self.assertEqual(cov2.data["summary"]["already_assigned_count"], 6)
        self.assertEqual(cov2.data["summary"]["unassigned_matched_count"], 2)
        self.assertEqual(cov2.data["summary"]["missing_unassigned_count"], 0)

        # 5. Assign remaining Tier 3 students without duplicating already-assigned Tiers 2 & 5
        rem_res = client.post(
            f"/api/papers/{paper.id}/deliver-tiered/",
            {"mode": "ONLINE", "class_section_id": classroom.id},
            format="json",
        )
        self.assertEqual(rem_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(rem_res.data["assigned_students_total"], 2)
        self.assertEqual(rem_res.data["already_skipped_count"], 6)
        self.assertEqual(rem_res.data["remaining_unmatched_students_count"], 0)

        # 6. Customizable PRINT pack with variant_count cap per tier
        print_res = client.post(
            f"/api/papers/{paper.id}/deliver-tiered/",
            {
                "mode": "PRINT",
                "class_section_id": classroom.id,
                "tiers": [2, 3],
                "tier_configs": [{"tier": 2, "variant_count": 1}, {"tier": 3, "variant_count": 2}],
            },
            format="json",
        )
        self.assertEqual(print_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(print_res.data["mode"], "PRINT")
        self.assertEqual(print_res.data["deliveries_count"], 3)

    def test_phase5_tiered_zip_export_and_delivery_summary(self):
        """
        Phase 5: Export organized tiered DOCX Question Papers & Answer Keys as a ZIP print pack,
        and group paper deliveries into tiered batch summaries with school scoping.
        """
        import io
        import zipfile
        from rest_framework.test import APIClient
        from schools.models import ClassSection
        from users.models import Capability, User, UserCapability
        from papers.models import VersionStatus

        assign_cap, _ = Capability.objects.get_or_create(name="ASSIGN_TEST")
        UserCapability.objects.get_or_create(user=self.teacher, capability=assign_cap)

        classroom = ClassSection.objects.create(
            standard=9,
            section="B",
            school=self.school,
            class_teacher=self.teacher,
        )
        User.objects.create_user(
            username="p5_st_t2",
            password="pass",
            role="Student",
            school=self.school,
            class_section=classroom,
            proficiency_tier=2,
            created_by=self.teacher,
        )

        paper = Paper.objects.create(
            title="Algebra Mastery Paper",
            created_by=self.teacher,
            school=self.school,
            subjects=["Mathematics"],
            duration_minutes=45,
        )
        PaperVersion.objects.create(
            paper=paper,
            version_label="T2-S1",
            proficiency_tier=2,
            variant_index=1,
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {
                    "question_id": 1,
                    "question_text": "Solve for x: 2x + 4 = 10.",
                    "question_type": "MCQ",
                    "marks": 2,
                    "difficulty": "EASY",
                    "options": {"A": "3", "B": "2", "C": "4", "D": "5"},
                    "correct_answer": "A",
                }
            ],
        )
        PaperVersion.objects.create(
            paper=paper,
            version_label="T6-S1",
            proficiency_tier=6,
            variant_index=1,
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {
                    "question_id": 2,
                    "question_text": "Factor x^2 - 9.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 3,
                    "difficulty": "MEDIUM",
                    "options": None,
                    "correct_answer": "(x - 3)(x + 3)",
                }
            ],
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        # 1. Dispatch ONLINE batch + PRINT batch
        on_res = client.post(
            f"/api/papers/{paper.id}/deliver-tiered/",
            {"mode": "ONLINE", "class_section_id": classroom.id},
            format="json",
        )
        self.assertEqual(on_res.status_code, status.HTTP_201_CREATED)

        pr_res = client.post(
            f"/api/papers/{paper.id}/deliver-tiered/",
            {"mode": "PRINT", "tiers": [2, 6], "tier_configs": [{"tier": 2, "variant_count": 1}, {"tier": 6, "variant_count": 1}]},
            format="json",
        )
        self.assertEqual(pr_res.status_code, status.HTTP_201_CREATED)
        print_batch_id = pr_res.data["batch_id"]

        # 2. Export ZIP for print batch (includes papers + answer keys)
        zip_res = client.get(f"/api/papers/{paper.id}/export-tiered-zip/?batch_id={print_batch_id}&include_keys=1")
        self.assertEqual(zip_res.status_code, status.HTTP_200_OK)
        self.assertEqual(zip_res["Content-Type"], "application/zip")

        with zipfile.ZipFile(io.BytesIO(zip_res.content), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 4)
            self.assertTrue(any("Tier_02_" in n and "Question_Paper.docx" in n for n in names))
            self.assertTrue(any("Tier_02_" in n and "Answer_Key.docx" in n for n in names))
            self.assertTrue(any("Tier_06_" in n and "Question_Paper.docx" in n for n in names))
            self.assertTrue(any("Tier_06_" in n and "Answer_Key.docx" in n for n in names))

        # 3. Delivery Summary groups online & print batches cleanly
        sum_res = client.get(f"/api/papers/{paper.id}/delivery-summary/")
        self.assertEqual(sum_res.status_code, status.HTTP_200_OK)
        self.assertEqual(sum_res.data["total_deliveries"], 3)
        self.assertEqual(len(sum_res.data["batches"]), 2)

        # 4. Scoping prevents another teacher from reading summary or exporting zip
        client.force_authenticate(user=self.other_teacher)
        self.assertEqual(client.get(f"/api/papers/{paper.id}/delivery-summary/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(client.get(f"/api/papers/{paper.id}/export-tiered-zip/").status_code, status.HTTP_404_NOT_FOUND)

    def test_cancel_pdf_inspection_and_preserve_pdf_context_on_generation_cancel(self):
        """
        Verify cancelling an active PDF inspection stops background scanning & removes temp file,
        and cancelling a paper generation job stops Gemini while keeping Paper PDF data intact.
        """
        import os
        from unittest.mock import patch
        import pymupdf
        from django.core.files.uploadedfile import SimpleUploadedFile
        from rest_framework.test import APIClient
        from papers.models import GenerationJobStatus, PdfInspectionJob, PaperGenerationJob, VersionStatus
        from papers.services.async_inspector import AsyncPdfInspectionRunner
        from papers.services.tiered_generation import AsyncTieredGenerationRunner

        # 1. Start PDF inspection job (mock thread spawn so test stays deterministic)
        doc = pymupdf.open()
        for idx in range(3):
            page = doc.new_page()
            page.insert_text((72, 72), f"Sample Physics page {idx + 1} kinematics F = ma.")
        pdf_bytes = doc.tobytes()
        doc.close()

        client = APIClient()
        client.force_authenticate(user=self.teacher)
        upload = SimpleUploadedFile("cancel_test.pdf", pdf_bytes, content_type="application/pdf")

        with patch("papers.services.async_inspector.threading.Thread") as mock_insp_thread:
            mock_insp_thread.return_value.start.return_value = None
            res = client.post("/api/papers/inspect-pdf-async/", {"file": upload}, format="multipart")
            self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
            insp_job_id = res.data["job_id"]
            temp_path = mock_insp_thread.call_args.kwargs.get("args", mock_insp_thread.call_args[1].get("args"))[1]

        # Another teacher cannot cancel this inspection job
        client.force_authenticate(user=self.other_teacher)
        self.assertEqual(client.post(f"/api/papers/inspect-jobs/{insp_job_id}/cancel/").status_code, status.HTTP_404_NOT_FOUND)

        # Owner cancels inspection job; runner skips scan and frees temp file
        client.force_authenticate(user=self.teacher)
        cancel_insp = client.post(f"/api/papers/inspect-jobs/{insp_job_id}/cancel/")
        self.assertEqual(cancel_insp.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_insp.data["status"], GenerationJobStatus.CANCELLED)

        AsyncPdfInspectionRunner.execute_job(insp_job_id, temp_path)
        insp_job = PdfInspectionJob.objects.get(pk=insp_job_id)
        self.assertEqual(insp_job.status, GenerationJobStatus.CANCELLED)
        self.assertFalse(os.path.exists(temp_path))

        # 2. Generation cancel stops Gemini and preserves uploaded PDF data + existing versions
        pdf_paper = Paper.objects.create(
            title="Preserved PDF Context Paper",
            created_by=self.teacher,
            school=self.school,
            subjects=["Physics"],
            specifications={
                "source_mode": "pdf",
                "pdf_filename": "chapter_optics.pdf",
                "pdf_page_count": 20,
                "extracted_text": "--- [Page 1] ---\nSnell law of refraction and lens formula.",
                "attached_diagrams": [{"figure_id": "fig_1", "caption": "Converging lens"}],
            },
        )
        existing_ver = PaperVersion.objects.create(
            paper=pdf_paper,
            version_label="T2-S1",
            proficiency_tier=2,
            variant_index=1,
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {
                    "question_id": 1,
                    "question_text": "State Snell's law.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 2,
                    "difficulty": "EASY",
                    "options": None,
                    "correct_answer": "n1 sin(i) = n2 sin(r)",
                }
            ],
        )

        with patch("papers.services.tiered_generation.threading.Thread") as mock_gen_thread:
            mock_gen_thread.return_value.start.return_value = None
            gen_res = client.post(
                f"/api/papers/{pdf_paper.id}/generate-tiered-async/",
                {"tier_configs": [{"tier": 5, "variant_count": 3}], "auto_finalize": True, "constraints": {"quantity": 2}},
                format="json",
            )
            self.assertEqual(gen_res.status_code, status.HTTP_202_ACCEPTED)
            self.assertEqual(gen_res.data["source_mode"], "pdf")
            gen_job_id = gen_res.data["job_id"]

        cancel_gen = client.post(f"/api/papers/{pdf_paper.id}/generation-jobs/{gen_job_id}/cancel/")
        self.assertEqual(cancel_gen.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_gen.data["status"], GenerationJobStatus.CANCELLED)

        with patch("generation.services.llm_generation.LLMQuestionGenerationService.generate_questions") as mock_llm:
            AsyncTieredGenerationRunner.execute_job(gen_job_id)
            mock_llm.assert_not_called()

        pdf_paper.refresh_from_db()
        self.assertEqual(pdf_paper.specifications["pdf_filename"], "chapter_optics.pdf")
        self.assertIn("Snell law", pdf_paper.specifications["extracted_text"])
        self.assertEqual(len(pdf_paper.specifications["attached_diagrams"]), 1)
        self.assertTrue(PaperVersion.objects.filter(pk=existing_ver.id).exists())
        self.assertEqual(PaperGenerationJob.objects.get(pk=gen_job_id).status, GenerationJobStatus.CANCELLED)

    def test_multi_page_batch_vision_ocr_and_single_page_fallback(self):
        """
        Universal multi-page OCR batches up to 3 scanned pages per Vision call
        while preserving page order and falling back safely per missing page.
        """
        import json
        from unittest.mock import patch
        import pymupdf
        from core.ai_quota import clear_all_ai_cooldowns
        from papers.services.pdf_harvester import PdfInspectionService

        clear_all_ai_cooldowns()

        # Build a 4-page blank/scanned PDF in RAM (0 selectable text words -> triggers OCR on all 4 pages)
        doc = pymupdf.open()
        for idx in range(4):
            page = doc.new_page(width=400, height=500)
            page.draw_rect(pymupdf.Rect(50, 50, 200, 180), color=(0, 0, 0), width=2)
        pdf_bytes = doc.tobytes()
        doc.close()

        vision_calls: list[int] = []

        class _MockResp:
            def __init__(self, payload: dict):
                self.status_code = 200
                self._payload = payload

            def json(self):
                return self._payload

        def _fake_vision_post(url, json=None, timeout=None):
            parts = json["contents"][0]["parts"]
            img_parts = [p for p in parts if "inline_data" in p]
            vision_calls.append(len(img_parts))

            # Call 1 receives 3 pages ([1, 2, 3]); return pages 1 & 2 cleanly, intentionally omit 3 to test fallback!
            if len(vision_calls) == 1:
                body = {
                    "pages": [
                        {"page_number": 1, "text": "Handwritten Page One Notes", "diagrams": []},
                        {"page_number": 2, "text": "Handwritten Page Two Notes", "diagrams": []},
                    ]
                }
            # Call 2 is the automatic single-page fallback specifically for Page 3!
            elif len(vision_calls) == 2:
                body = {"text": "Handwritten Page Three Recovered", "diagrams": []}
            # Call 3 receives remaining Page 4!
            else:
                body = {"text": "Handwritten Page Four Notes", "diagrams": []}

            import json as _json
            return _MockResp({"candidates": [{"content": {"parts": [{"text": _json.dumps(body)}]}}]})

        with patch.object(PdfInspectionService, "_get_gemini_api_key", return_value="fake-key"), \
             patch("requests.post", side_effect=_fake_vision_post):
            result = PdfInspectionService.inspect_pdf(
                file_bytes=pdf_bytes,
                filename="notes_4p.pdf",
                full_scan=True,
                paced_vision=False,
            )

        # 3 calls total: [3 pages batch] -> [1 missing page fallback] -> [1 remaining page]
        self.assertEqual(vision_calls, [3, 1, 1])
        self.assertEqual(result["page_count"], 4)
        txt = result["extracted_text"]
        self.assertIn("--- [Page 1 OCR] ---\nHandwritten Page One Notes", txt)
        self.assertIn("--- [Page 2 OCR] ---\nHandwritten Page Two Notes", txt)
        self.assertIn("--- [Page 3 OCR] ---\nHandwritten Page Three Recovered", txt)
        self.assertIn("--- [Page 4 OCR] ---\nHandwritten Page Four Notes", txt)
        # Strictly preserved 1 -> 2 -> 3 -> 4 ordering
        self.assertLess(txt.index("[Page 1 OCR]"), txt.index("[Page 2 OCR]"))
        self.assertLess(txt.index("[Page 2 OCR]"), txt.index("[Page 3 OCR]"))
        self.assertLess(txt.index("[Page 3 OCR]"), txt.index("[Page 4 OCR]"))
        clear_all_ai_cooldowns()

    def test_banded_multi_tier_pdf_generation_avoids_duplicate_pdf_scans(self):
        """
        Generating >= 4 PDF tiers reads full PDF chunks only once per active cognitive band
        (Anchors 2, 5, 10) and calibrates sibling tiers (1, 3, 6) cleanly without re-reading PDF.
        """
        from unittest.mock import patch
        from rest_framework.test import APIClient
        from generation.interfaces import QuestionDraft
        from papers.models import GenerationJobStatus, Paper, PaperVersion
        from papers.services.tiered_generation import AsyncTieredGenerationRunner

        paper = Paper.objects.create(
            title="Universal Banded Exam",
            created_by=self.teacher,
            school=self.school,
            duration_minutes=60,
            total_question_count=2,
            specifications={
                "source_mode": "pdf",
                "extracted_text": "--- [Page 1 OCR] ---\nComplete educational source material.",
                "pdf_filename": "notes.pdf",
                "pdf_page_count": 40,
            },
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)
        payload = {
            "tier_configs": [
                {"tier": 1, "variant_count": 2},
                {"tier": 2, "variant_count": 2},
                {"tier": 3, "variant_count": 2},
                {"tier": 5, "variant_count": 2},
                {"tier": 6, "variant_count": 2},
                {"tier": 10, "variant_count": 2},
            ],
            "auto_finalize": True,
            "constraints": {
                "total_marks": 3,
                "mark_distribution": [
                    {"marks": 1, "count": 1, "question_types": ["MCQ"]},
                    {"marks": 2, "count": 1, "question_types": ["SHORT_ANSWER"]},
                ],
            },
        }

        with patch("papers.services.tiered_generation.threading.Thread") as mock_t:
            mock_t.return_value.start.return_value = None
            res = client.post(f"/api/papers/{paper.id}/generate-tiered-async/", payload, format="json")
            self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
            job_id = res.data["job_id"]

        fake_drafts = [
            QuestionDraft(
                question_text="Which property holds true?",
                question_type="MCQ",
                marks=1.0,
                difficulty="MEDIUM",
                learner_level="INTERMEDIATE",
                options={"A": "Alpha", "B": "Beta", "C": "Gamma", "D": "Delta"},
                correct_answer="A",
            ),
            QuestionDraft(
                question_text="Derive the governing relationship cleanly.",
                question_type="SHORT_ANSWER",
                marks=2.0,
                difficulty="MEDIUM",
                learner_level="INTERMEDIATE",
                options=None,
                correct_answer="Step-by-step relation.",
            ),
        ]

        def _fake_combined_cal_para(q_list, **kw):
            v_cnt = kw.get("variants_per_question", 2)
            v_map = {
                i: [
                    {
                        "question_text": f"Alt sibling Q{i + 1}?",
                        "options": dict(q["options"]) if q.get("options") else None,
                        "correct_answer": q.get("correct_answer", ""),
                        "variant_mode": "PARAPHRASED",
                        "inversion_applied": False,
                    }
                    for _ in range(v_cnt)
                ]
                for i, q in enumerate(q_list)
            }
            return [dict(q) for q in q_list], v_map

        from papers.models import PaperGenerationJob

        observed_intermediate_chunks = []

        def _fake_pdf_gen_with_progress(*args, **kwargs):
            cb = kwargs.get("progress_callback")
            if cb:
                cb({"completed_chunks": 1, "total_chunks": 2, "stage": "Generating batch 1/2"})
                job_snap = PaperGenerationJob.objects.get(pk=job_id)
                observed_intermediate_chunks.append(job_snap.completed_chunks)
                cb({"completed_chunks": 2, "total_chunks": 2, "stage": "Generating batch 2/2"})
            return fake_drafts

        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            side_effect=_fake_pdf_gen_with_progress,
        ) as mock_full_pdf_gen, patch(
            "generation.services.tier_variant_engine.ParaphraseAndInversionService.calibrate_and_paraphrase_for_tier",
            side_effect=_fake_combined_cal_para,
        ) as mock_combined_sibling, patch(
            "generation.services.tier_variant_engine.ParaphraseAndInversionService.generate_question_variants_map",
            return_value={
                0: [{"question_text": "Alt Q1?", "options": {"A": "Alpha", "B": "Beta", "C": "Gamma", "D": "Delta"}, "correct_answer": "A", "variant_mode": "PARAPHRASED", "inversion_applied": False}],
                1: [{"question_text": "Explain governing relation.", "options": None, "correct_answer": "Step-by-step relation.", "variant_mode": "PARAPHRASED", "inversion_applied": False}],
            },
        ):
            AsyncTieredGenerationRunner.execute_job(job_id)

        # Anchor master batch progress streamed live (>0 before first anchor finished!)
        self.assertTrue(any(c > 0 for c in observed_intermediate_chunks))
        # Full PDF LLM generation ran ONLY 3 times (Foundation Anchor 2, Core Anchor 5, Challenge Anchor 10)
        self.assertEqual(mock_full_pdf_gen.call_count, 3)
        # Single-pass combined sibling calibration + paraphrasing ran cleanly for Tiers 1, 3, and 6 = 3 times
        self.assertEqual(mock_combined_sibling.call_count, 3)
        # Verify sibling calibration used optimized 1 rewrite/question for 2-set sibling tiers
        for c_call in mock_combined_sibling.call_args_list:
            self.assertEqual(c_call.kwargs.get("variants_per_question"), 1)

        poll = client.get(f"/api/papers/{paper.id}/generation-jobs/{job_id}/")
        self.assertEqual(poll.status_code, status.HTTP_200_OK)
        self.assertEqual(poll.data["status"], GenerationJobStatus.COMPLETED)
        self.assertEqual([item["tier"] for item in poll.data["tier_summary"]], [1, 2, 3, 5, 6, 10])
        self.assertEqual(PaperVersion.objects.filter(paper=paper).count(), 12)

    def test_individual_and_async_bulk_pdf_pack_export(self):
        """
        Verify low-RAM ExamPaperPdfService individual export, Hindi/Math/diagram rendering,
        PDF ZIP export via export-tiered-zip/?format=pdf, and AsyncPackExportRunner
        selected/all ZIP creation + FileResponse streaming + cancellation cleanup.
        """
        import base64
        import io
        import os
        import zipfile
        from unittest.mock import patch
        import pymupdf
        from PIL import Image
        from rest_framework.test import APIClient
        from papers.models import PaperExportJob, PaperStatus, GenerationJobStatus
        from papers.services.pack_export import AsyncPackExportRunner

        # Build valid tiny PNG data URI diagram
        img_buf = io.BytesIO()
        Image.new("RGB", (120, 80), (31, 77, 58)).save(img_buf, format="PNG")
        b64_png = "data:image/png;base64," + base64.b64encode(img_buf.getvalue()).decode("ascii")

        paper = Paper.objects.create(
            title="Hindi & Diagram Print Pack Test",
            school=self.school,
            created_by=self.teacher,
            subjects=["Biology"],
            duration_minutes=60,
            total_question_count=2,
            status=PaperStatus.FINALIZED,
        )

        snap_q = [
            {
                "question_id": 901,
                "question_text": "पादप जगत में $H_2O$ तथा $\\pi r^2 \\le 10$ की व्याख्या कीजिए।",
                "question_type": "SHORT_ANSWER",
                "marks": 3,
                "difficulty": "MEDIUM",
                "options": None,
                "correct_answer": "प्रकाश संश्लेषण में जल आवश्यक है।",
                "diagram": {"figure_id": "fig_bio_test", "title": "Plant Cell", "image_url": b64_png},
            },
            {
                "question_id": 902,
                "question_text": "Choose the primary photosynthetic pigment.",
                "question_type": "MCQ",
                "marks": 1,
                "difficulty": "EASY",
                "options": {"A": "Chlorophyll a", "B": "Hemoglobin", "C": "Keratin", "D": "Myosin"},
                "correct_answer": "A",
            },
        ]
        v1 = PaperVersion.objects.create(
            paper=paper,
            version_label="T2-S1",
            proficiency_tier=2,
            variant_index=1,
            status=VersionStatus.FINALIZED,
            question_snapshot=snap_q,
        )
        v2 = PaperVersion.objects.create(
            paper=paper,
            version_label="T5-S1",
            proficiency_tier=5,
            variant_index=1,
            status=VersionStatus.DRAFT,
            question_snapshot=snap_q,
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        # 1. Individual PDF export (student question paper + teacher answer key)
        pdf_res = client.get(f"/api/papers/{paper.id}/versions/{v1.id}/export-pdf/?target=paper&lines_per_mark=2")
        self.assertEqual(pdf_res.status_code, status.HTTP_200_OK)
        self.assertEqual(pdf_res["Content-Type"], "application/pdf")
        self.assertIn("Hindi & Diagram Print Pack Test_Explorer_Set_1.pdf", pdf_res["Content-Disposition"])
        self.assertTrue(pdf_res.content.startswith(b"%PDF-"))
        pdf_doc = pymupdf.open(stream=pdf_res.content, filetype="pdf")
        extracted = "".join(pg.get_text() for pg in pdf_doc)
        self.assertIn("Chlorophyll a", extracted)
        self.assertIn("Page 1 of", extracted)
        self.assertGreaterEqual(len(pdf_doc[0].get_images()), 1)
        pdf_doc.close()

        key_res = client.get(f"/api/papers/{paper.id}/versions/{v1.id}/export-pdf/?target=answer-key")
        self.assertEqual(key_res.status_code, status.HTTP_200_OK)
        self.assertIn("Hindi & Diagram Print Pack Test_Explorer_Set_1_Answer_Key.pdf", key_res["Content-Disposition"])
        key_doc = pymupdf.open(stream=key_res.content, filetype="pdf")
        self.assertIn("ANSWER KEY", "".join(pg.get_text() for pg in key_doc))
        key_doc.close()

        # 2. Sync PDF ZIP export
        sync_zip = client.get(
            f"/api/papers/{paper.id}/export-tiered-zip/?pack_format=pdf&version_ids={v1.id},{v2.id}&include_keys=1"
        )
        self.assertEqual(sync_zip.status_code, status.HTTP_200_OK)
        with zipfile.ZipFile(io.BytesIO(sync_zip.content), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 4)
            self.assertTrue(any(n.endswith("_Explorer_Set_1.pdf") for n in names))
            self.assertTrue(any(n.endswith("_Explorer_Set_1_Answer_Key.pdf") for n in names))

        # 3. Async disk-backed bulk PDF ZIP export (multi-select / all) + FileResponse download
        with patch("papers.services.pack_export.threading.Thread") as mock_thread:
            start_res = client.post(
                f"/api/papers/{paper.id}/export-pack-async/",
                {"format": "pdf", "version_ids": [v1.id, v2.id], "include_keys": False},
                format="json",
            )
        self.assertEqual(start_res.status_code, status.HTTP_202_ACCEPTED)
        mock_thread.return_value.start.assert_called_once()
        export_job_id = start_res.data["job_id"]

        AsyncPackExportRunner.execute_job(export_job_id)

        st_res = client.get(f"/api/papers/{paper.id}/export-jobs/{export_job_id}/")
        self.assertEqual(st_res.status_code, status.HTTP_200_OK)
        self.assertEqual(st_res.data["status"], GenerationJobStatus.COMPLETED)
        self.assertEqual(st_res.data["completed_items"], 2)
        self.assertGreater(st_res.data["file_size_bytes"], 5000)

        dl_res = client.get(f"/api/papers/{paper.id}/export-jobs/{export_job_id}/download/")
        self.assertEqual(dl_res.status_code, status.HTTP_200_OK)
        streamed_bytes = b"".join(dl_res.streaming_content)
        dl_res.close()
        with zipfile.ZipFile(io.BytesIO(streamed_bytes), "r") as zf:
            self.assertEqual(len(zf.namelist()), 2)
            self.assertTrue(all(name.endswith(".pdf") for name in zf.namelist()))

        # Cleanup temp ZIP via cancel endpoint & verify removal
        cancel_res = client.post(f"/api/papers/{paper.id}/export-jobs/{export_job_id}/cancel/")
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)
        job_obj = PaperExportJob.objects.get(pk=export_job_id)
        if job_obj.file_path:
            self.assertFalse(os.path.exists(job_obj.file_path))

    def test_single_version_delivery_blocks_mismatched_tier_students(self):
        """Delivering a tiered PaperVersion directly to students of another tier returns 400."""
        from rest_framework.test import APIClient
        from users.models import User, Capability, UserCapability
        from papers.models import VersionStatus

        assign_cap, _ = Capability.objects.get_or_create(name="ASSIGN_TEST")
        UserCapability.objects.get_or_create(user=self.teacher, capability=assign_cap)

        tier1_stu = User.objects.create_user(
            username="starter_stu_lock",
            password="pass",
            role="Student",
            school=self.school,
            proficiency_tier=1,
            created_by=self.teacher,
        )
        tier8_stu = User.objects.create_user(
            username="bright_stu_lock",
            password="pass",
            role="Student",
            school=self.school,
            proficiency_tier=8,
            created_by=self.teacher,
        )

        paper = Paper.objects.create(
            title="Tier Lock Test Paper",
            created_by=self.teacher,
            school=self.school,
            subjects=["Physics"],
        )
        v8 = PaperVersion.objects.create(
            paper=paper,
            version_label="T8-S1",
            proficiency_tier=8,
            variant_index=1,
            total_marks=5,
            status=VersionStatus.FINALIZED,
            question_snapshot=[
                {"question_id": 1, "question_text": "Explain Gauss law.", "question_type": "SA", "marks": 5}
            ],
        )

        client = APIClient()
        client.force_authenticate(user=self.teacher)

        bad_res = client.post(
            f"/api/papers/{paper.id}/versions/{v8.id}/deliver/",
            {"mode": "ONLINE", "student_ids": [tier1_stu.id]},
            format="json",
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Tier mismatch blocked", bad_res.data["detail"])
        self.assertIn("#8 Bright", bad_res.data["detail"])

        ok_res = client.post(
            f"/api/papers/{paper.id}/versions/{v8.id}/deliver/",
            {"mode": "ONLINE", "student_ids": [tier8_stu.id]},
            format="json",
        )
        self.assertEqual(ok_res.status_code, status.HTTP_201_CREATED)









class MathJaxAndLatexSanitizerRegressionTests(TestCase):
    """
    Golden regression tests for Phase 1-3 math sanitization and textbook PDF export.
    Covers Trigonometry, Matrices, Determinants, Inverse Trig, Calculus, piecewise
    cases, Chemistry mhchem, Gujarati mixed scripts, literal escapes, and broken LaTeX.
    """

    def test_sanitizer_preserves_valid_commands_and_fixes_known_typos(self):
        from generation.services.latex_validator import sanitize_latex_text

        # Preserve \neq, \notin, \therefore while unescaping accidental literal \n
        self.assertIn(r"\neq", sanitize_latex_text(r"a \neq b"))
        self.assertIn(r"\notin", sanitize_latex_text(r"x \notin \mathbb{R}"))
        self.assertIn(r"\therefore", sanitize_latex_text(r"x = 2 \therefore y = 4"))
        self.assertEqual(sanitize_latex_text(r"line1.\n2 line2"), "line1.\n2 line2")

        # Repair -^\sin\theta typo and glued commands
        self.assertEqual(sanitize_latex_text(r"-^\sin\theta"), r"-\sin\theta")
        self.assertEqual(sanitize_latex_text(r"\DeltaOMP \angleAOP"), r"\Delta OMP \angle AOP")

        # Split Gujarati words out of $...$ math span
        from generation.services.latex_validator import validate_latex_syntax

        raw_gu = r"જો $A = \begin{bmatrix} 2 & -1 \\ 3 & 4 \end{bmatrix}હોય, તો શ્રેણિકAની કક્ષા અને ઘટકa_{32}$ નું મૂલ્ય શોધો."
        cleaned_gu = sanitize_latex_text(raw_gu)
        self.assertIn("હોય", cleaned_gu)
        self.assertNotIn("regional_text_inside_math", validate_latex_syntax(cleaned_gu))

    def test_validator_catches_broken_latex(self):
        from generation.services.latex_validator import validate_question_latex

        issues = validate_question_latex(r"Bad: $\frac{1}{2 + \begin{bmatrix} 1 & 2$", use_mathjax=True)
        self.assertTrue(len(issues) > 0, "Expected validator to flag broken LaTeX")
        self.assertTrue(any("unbalanced" in i or "unmatched" in i or "mathjax" in i for i in issues))

    def test_pdf_export_renders_multi_subject_math_without_latex_leaks(self):
        import os
        import tempfile
        import pymupdf
        from papers.pdf_export import ExamPaperPdfService, PDF_BASE_CSS
        from papers.services.math_renderer import is_mathjax_available

        cases = [
            r"Find $\sin\left(\frac{31\pi}{3}\right)$ and $\sin x \cos y + \cos x \sin y$.",
            r"Evaluate: (B) $\frac{\sqrt{3}}{2}$ and (D) $-\dfrac{\sqrt{3}}{2}$",
            r"Simplify: $\cos\theta \begin{bmatrix} \cos\theta & \sin\theta \\ -^\sin\theta & \cos\theta \end{bmatrix}$",
            r"જો $A = \begin{bmatrix} 2 & -1 \\ 3 & 4 \\ 0 & 5 \end{bmatrix}હોય, તો શ્રેણિકAની કક્ષા અને ઘટકa_{32}$ નું મૂલ્ય શોધો.",
            r"Determinant: $\Delta = \begin{vmatrix} 2 & -4 \\ 0 & 3 \end{vmatrix}$",
            r"Inverse trig: $\sin^{-1}\left(-\frac{1}{2}\right) + \tan^{-1}(\sqrt{3})$",
            r"Calculus: $$\int_{0}^{\pi/2} \frac{\sqrt{\sin x}}{\sqrt{\sin x} + \sqrt{\cos x}}\,dx$$",
            r"Cases: $$f(x) = \begin{cases} x^2 & x \neq 1 \\ 2 & x = 1 \end{cases}$$",
            r"Chemistry: $\ce{2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O}$",
            r"Caption: Fig. 3.14: Derivation of $\cos(x+y)$",
            r"**Period:** $2\pi$.\nIdentity: $I_2 = \begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix}$",
            r"In $\DeltaOMP$, $\angleAOP = 60^\circ$ and $\vec{F} = 3\hat{i} + 4\hat{j}$.",
        ]

        asset_dir = tempfile.mkdtemp(prefix="qgs_math_reg_")
        out_pdf = os.path.join(asset_dir, "regression.pdf")
        try:
            svc = ExamPaperPdfService(asset_dir=asset_dir)
            body = "".join(f"<p>{svc._text_to_html(c)}</p>" for c in cases)
            html_doc = f"<html><head><meta charset='utf-8'/><style>{PDF_BASE_CSS}</style></head><body>{body}</body></html>"

            archive = pymupdf.Archive(asset_dir)
            story = pymupdf.Story(html=html_doc, archive=archive)
            writer = pymupdf.DocumentWriter(out_pdf)
            rect = pymupdf.paper_rect("a4")
            content = rect + (36, 36, -36, -36)
            more = 1
            while more:
                dev = writer.begin_page(rect)
                more, _ = story.place(content)
                story.draw(dev, pymupdf.Matrix(1, 1))
                writer.end_page()
            writer.close()

            doc = pymupdf.open(out_pdf)
            extracted = "\n".join(p.get_text("text") for p in doc)
            doc.close()

            if is_mathjax_available():
                svg_count = len([f for f in os.listdir(asset_dir) if f.endswith(".svg")])
                self.assertGreaterEqual(svg_count, 10, "Expected MathJax SVG files to be cached")

            forbidden = [
                r"\begin", r"\end", r"\frac", r"\dfrac", r"\sin", r"\cos",
                r"\left", r"\right", r"\mathbb", r"\implies", "-^",
                r"\DeltaOMP", r"\angleAOP", "**", r"\n",
            ]
            for token in forbidden:
                self.assertNotIn(token, extracted, f"Leaked raw LaTeX token {token!r} in rendered PDF")
        finally:
            svc.cleanup_assets() if "svc" in locals() else None
            import shutil
            shutil.rmtree(asset_dir, ignore_errors=True)
