from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from attempts.models import Attempt, AttemptStatus
from attempts.progression import evaluate_student_progression
from content.models import Book, Chapter
from papers.models import Delivery, DeliveryMode, DeliveryStatus, Paper, PaperVersion, VersionStatus
from schools.models import ClassSection, ClassSubjectTeacher, School
from users.capability_defaults import (
    grant_school_admin_defaults,
    grant_student_defaults,
    grant_teacher_defaults,
)
from users.models import (
    StudentSubjectTier,
    TierRequest,
    TierRequestStatus,
    TierRequestType,
    User,
)
from users.tier_routing import resolve_teacher_for_student_subject


class ApprovalBasedTierProgressionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="Apex Public School")

        self.school_admin = User.objects.create_user(
            username="admin_apex", password="pw", school=self.school, role="School Admin"
        )
        grant_school_admin_defaults(self.school_admin)

        self.math_teacher_10 = User.objects.create_user(
            username="math_t10", password="pw", school=self.school, role="Teacher", primary_subject="Mathematics"
        )
        grant_teacher_defaults(self.math_teacher_10)

        self.math_teacher_8 = User.objects.create_user(
            username="math_t8", password="pw", school=self.school, role="Teacher", primary_subject="Mathematics"
        )
        grant_teacher_defaults(self.math_teacher_8)

        self.class_teacher_10 = User.objects.create_user(
            username="ct_10", password="pw", school=self.school, role="Teacher", primary_subject="English"
        )
        grant_teacher_defaults(self.class_teacher_10)

        self.class_10a = ClassSection.objects.create(
            school=self.school, standard=10, section="A", class_teacher=self.class_teacher_10
        )
        self.class_8a = ClassSection.objects.create(
            school=self.school, standard=8, section="A", class_teacher=self.math_teacher_8
        )

        self.student_10 = User.objects.create_user(
            username="stu_10",
            password="pw",
            school=self.school,
            role="Student",
            class_section=self.class_10a,
            proficiency_tier=3,
        )
        grant_student_defaults(self.student_10)

        self.math_book = Book.objects.create(title="Math 10", subject="Mathematics", grade="10")
        self.math_ch = Chapter.objects.create(book=self.math_book, title="Real Numbers", chapter_order=1)

        self.sci_book = Book.objects.create(title="Science 10", subject="Science", grade="10")
        self.sci_ch = Chapter.objects.create(book=self.sci_book, title="Light", chapter_order=1)

    def _create_evaluated_attempt(
        self,
        *,
        teacher: User,
        student: User,
        subjects: list[str] | None = None,
        chapter: Chapter | None = None,
        score: float,
        max_score: float = 20.0,
        tier: int = 3,
    ) -> Attempt:
        paper = Paper.objects.create(
            title=f"Exam {score}/{max_score}",
            created_by=teacher,
            school=self.school,
            chapter=chapter,
            subjects=subjects or [],
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=[{"id": 1, "question_text": "Sample?", "marks": max_score}],
            total_marks=Decimal(str(max_score)),
            proficiency_tier=tier,
            status=VersionStatus.FINALIZED,
        )
        delivery = Delivery.objects.create(
            paper_version=version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=teacher,
            target_class=student.class_section,
        )
        delivery.assigned_students.add(student)
        return Attempt.objects.create(
            delivery=delivery,
            student=student,
            status=AttemptStatus.EVALUATED,
            score=Decimal(str(score)),
            max_score=Decimal(str(max_score)),
            submitted_at=timezone.now(),
        )

    def test_no_auto_upgrade_sets_eligibility_only(self):
        ClassSubjectTeacher.objects.create(
            class_section=self.class_10a, subject="Mathematics", teacher=self.math_teacher_10
        )
        for _ in range(3):
            att = self._create_evaluated_attempt(
                teacher=self.math_teacher_10,
                student=self.student_10,
                subjects=["Mathematics"],
                chapter=self.math_ch,
                score=18,
                max_score=20,
                tier=3,
            )
            outcome = evaluate_student_progression(att)

        subj = StudentSubjectTier.objects.get(student=self.student_10, subject_key="mathematics")
        self.assertEqual(subj.proficiency_tier, 3)  # NOT auto-upgraded!
        self.assertTrue(subj.eligible_for_upgrade)
        self.assertEqual(outcome["status"], "ELIGIBLE_UPGRADE")

        # Science tier stays completely untouched
        self.assertFalse(StudentSubjectTier.objects.filter(student=self.student_10, subject_key="science").exists())

    def test_no_auto_downgrade_creates_review_request_for_assigned_teacher(self):
        ClassSubjectTeacher.objects.create(
            class_section=self.class_10a, subject="Mathematics", teacher=self.math_teacher_10
        )
        for _ in range(5):
            att = self._create_evaluated_attempt(
                teacher=self.math_teacher_10,
                student=self.student_10,
                subjects=["Mathematics"],
                chapter=self.math_ch,
                score=5,
                max_score=20,
                tier=3,
            )
            outcome = evaluate_student_progression(att)

        subj = StudentSubjectTier.objects.get(student=self.student_10, subject_key="mathematics")
        self.assertEqual(subj.proficiency_tier, 3)  # NOT auto-downgraded!
        self.assertTrue(subj.eligible_for_downgrade)
        self.assertEqual(outcome["status"], "DOWNGRADE_REVIEW_READY")

        req = TierRequest.objects.get(
            student=self.student_10,
            subject_key="mathematics",
            request_type=TierRequestType.DOWNGRADE_REVIEW,
        )
        self.assertEqual(req.status, TierRequestStatus.PENDING)
        self.assertEqual(req.assigned_teacher, self.math_teacher_10)
        self.assertEqual(req.routing_source, "CLASS_SUBJECT_TEACHER")

    def test_strict_routing_excludes_unrelated_math_teacher(self):
        # No ClassSubjectTeacher mapping yet, but math_teacher_10 conducted an exam for student_10
        att = self._create_evaluated_attempt(
            teacher=self.math_teacher_10,
            student=self.student_10,
            subjects=["Mathematics"],
            chapter=self.math_ch,
            score=14,
            max_score=20,
        )
        evaluate_student_progression(att)

        teacher, source = resolve_teacher_for_student_subject(self.student_10, "Maths")
        self.assertEqual(teacher, self.math_teacher_10)
        self.assertEqual(source, "EXAM_CONDUCTOR")
        self.assertNotEqual(teacher, self.math_teacher_8)

        # Unrelated Science falls back to class_teacher_10
        sci_teacher, sci_source = resolve_teacher_for_student_subject(self.student_10, "Science")
        self.assertEqual(sci_teacher, self.class_teacher_10)
        self.assertEqual(sci_source, "CLASS_TEACHER")

    def test_challenge_request_attach_exams_and_approve_any_tier(self):
        ClassSubjectTeacher.objects.create(
            class_section=self.class_10a, subject="Mathematics", teacher=self.math_teacher_10
        )

        # Ensure student completed an assigned Math exam first (required by policy)
        self._create_evaluated_attempt(
            teacher=self.math_teacher_10,
            student=self.student_10,
            subjects=["Mathematics"],
            chapter=self.math_ch,
            score=14,
            max_score=20,
            tier=3,
        )

        # Student submits challenge from tier 3 -> tier 7 using friendly label
        self.client.force_authenticate(user=self.student_10)
        res = self.client.post(
            "/api/users/tier-requests/",
            {
                "subject": "Mathematics",
                "request_type": "HIGHER_TIER_CHALLENGE",
                "requested_label": "Skilled",
                "student_note": "Ready to try Skilled!",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        req_id = res.data["id"]
        self.assertEqual(res.data["requested_tier"], 7)
        self.assertEqual(res.data["assigned_teacher"], self.math_teacher_10.id)

        # Class 8 Math teacher cannot see or decide Class 10 student's request
        self.client.force_authenticate(user=self.math_teacher_8)
        list_t8 = self.client.get("/api/users/tier-requests/")
        self.assertEqual(len(list_t8.data["requests"]), 0)
        decide_t8 = self.client.post(
            f"/api/users/tier-requests/{req_id}/decide/",
            {"decision": "APPROVE", "target_tier": 7},
            format="json",
        )
        self.assertEqual(decide_t8.status_code, 403)

        # Class 10 Math teacher attaches evaluation exam
        att = self._create_evaluated_attempt(
            teacher=self.math_teacher_10,
            student=self.student_10,
            subjects=["Mathematics"],
            chapter=self.math_ch,
            score=17,
            max_score=20,
            tier=7,
        )
        self.client.force_authenticate(user=self.math_teacher_10)
        attach_res = self.client.post(
            f"/api/users/tier-requests/{req_id}/attach-delivery/",
            {"delivery_id": att.delivery_id},
            format="json",
        )
        self.assertEqual(attach_res.status_code, 200)
        self.assertEqual(attach_res.data["status"], "IN_EVALUATION")
        self.assertEqual(len(attach_res.data["evaluation_exams"]), 1)

        # Teacher approves directly to tier 6 (teacher chooses any tier!)
        approve_res = self.client.post(
            f"/api/users/tier-requests/{req_id}/decide/",
            {"decision": "APPROVE", "target_tier": 6, "comment": "Great effort, promoted to Capable."},
            format="json",
        )
        self.assertEqual(approve_res.status_code, 200)
        self.assertEqual(approve_res.data["status"], "APPROVED")
        self.assertEqual(approve_res.data["teacher_decision_tier"], 6)

        subj = StudentSubjectTier.objects.get(student=self.student_10, subject_key="mathematics")
        self.assertEqual(subj.proficiency_tier, 6)

    def test_rejection_sets_custom_cooldown(self):
        ClassSubjectTeacher.objects.create(
            class_section=self.class_10a, subject="Mathematics", teacher=self.math_teacher_10
        )
        # Ensure student completed an assigned Math exam first (required by policy)
        self._create_evaluated_attempt(
            teacher=self.math_teacher_10,
            student=self.student_10,
            subjects=["Mathematics"],
            chapter=self.math_ch,
            score=12,
            max_score=20,
            tier=3,
        )
        self.client.force_authenticate(user=self.student_10)
        create_res = self.client.post(
            "/api/users/tier-requests/",
            {
                "subject": "Mathematics",
                "request_type": "HIGHER_TIER_CHALLENGE",
                "requested_tier": 5,
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        req_id = create_res.data["id"]

        self.client.force_authenticate(user=self.math_teacher_10)
        rej = self.client.post(
            f"/api/users/tier-requests/{req_id}/decide/",
            {"decision": "REJECT", "cooldown_days": 7, "comment": "Practice more first."},
            format="json",
        )
        self.assertEqual(rej.status_code, 200)
        self.assertEqual(rej.data["status"], "REJECTED")
        self.assertEqual(rej.data["cooldown_days"], 7)

        # Immediate second request by student is blocked by cooldown
        self.client.force_authenticate(user=self.student_10)
        blocked = self.client.post(
            "/api/users/tier-requests/",
            {
                "subject": "Mathematics",
                "request_type": "HIGHER_TIER_CHALLENGE",
                "requested_tier": 5,
            },
            format="json",
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("cooldown_until", blocked.data)

    def test_multi_subject_paper_skips_subject_streak(self):
        att = self._create_evaluated_attempt(
            teacher=self.math_teacher_10,
            student=self.student_10,
            subjects=["Mathematics", "Science"],
            score=19,
            max_score=20,
        )
        outcome = evaluate_student_progression(att)
        self.assertEqual(outcome["status"], "MULTI_SUBJECT_SKIPPED")
        self.assertFalse(StudentSubjectTier.objects.filter(student=self.student_10).exists())
