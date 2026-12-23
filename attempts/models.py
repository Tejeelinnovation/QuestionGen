"""
Attempts app models.

Hierarchy: Delivery -> Attempt -> Answer

Design Principles:
- An Attempt is tied to exactly one Delivery (which is tied to one immutable PaperVersion).
- Scoring reads question data from the PaperVersion's question_snapshot (NOT live Question rows).
- Only ONLINE mode deliveries produce attempts via this API.
- Objective scoring only for this phase: MCQ auto-graded; SHORT_ANSWER and LONG_ANSWER
  remain pending manual review until evaluated by a teacher.
- One attempt per student per delivery (unique_together).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import TimestampedModel


class AttemptStatus(models.TextChoices):
    NOT_STARTED = "NOT_STARTED", _("Not Started")
    IN_PROGRESS = "IN_PROGRESS", _("In Progress")
    SUBMITTED = "SUBMITTED", _("Submitted")
    EVALUATED = "EVALUATED", _("Evaluated")


class GradingSource(models.TextChoices):
    AUTO_RULE = "AUTO_RULE", _("Auto (Rule Engine)")
    AUTO_MATH = "AUTO_MATH", _("Auto (Math Equivalence)")
    AI_GRADED = "AI_GRADED", _("AI Graded")
    AI_NEEDS_REVIEW = "AI_NEEDS_REVIEW", _("AI Flagged — Needs Review")
    AI_QUEUED = "AI_QUEUED", _("AI Grading Queued")
    TEACHER_VERIFIED = "TEACHER_VERIFIED", _("Teacher Verified")
    MANUAL_PENDING = "MANUAL_PENDING", _("Pending Manual Grading")


class GradingJobStatus(models.TextChoices):
    QUEUED = "QUEUED", _("Queued")
    RUNNING = "RUNNING", _("Running")
    COMPLETED = "COMPLETED", _("Completed")
    FAILED = "FAILED", _("Failed")


class Attempt(TimestampedModel):
    """
    A student's sitting of a delivered question paper.
    """

    delivery = models.ForeignKey(
        "papers.Delivery",
        on_delete=models.CASCADE,
        related_name="attempts",
        help_text="Delivery being sat by the student.",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attempts",
        help_text="Student taking this test.",
    )
    status = models.CharField(
        max_length=20,
        choices=AttemptStatus.choices,
        default=AttemptStatus.NOT_STARTED,
        db_index=True,
        help_text="NOT_STARTED | IN_PROGRESS | SUBMITTED | EVALUATED",
    )
    started_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the student initiated the attempt.",
    )
    submitted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the student submitted the attempt.",
    )
    score = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Computed score awarded so far.",
    )
    max_score = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0.0,
        help_text="Maximum possible marks copied from PaperVersion total_marks.",
    )
    warning_count = models.PositiveIntegerField(
        default=0,
        help_text="Number of proctoring warnings (e.g. tab switches, blur) recorded during exam.",
    )
    proctoring_logs = models.JSONField(
        default=list,
        blank=True,
        help_text="Detailed audit log of proctoring events during this attempt.",
    )
    progression_evaluated = models.BooleanField(
        default=False,
        help_text="True once automated tier progression has been evaluated for this attempt.",
    )
    progression_outcome = models.JSONField(
        default=dict,
        blank=True,
        help_text="Structured summary of tier progression progress or milestone change triggered by this attempt.",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Attempt"
        verbose_name_plural = "Attempts"
        unique_together = [("delivery", "student")]
        indexes = [
            models.Index(
                fields=["student", "status"],
                name="attempt_student_status_idx",
            ),
            models.Index(
                fields=["delivery", "status"],
                name="attempt_delivery_status_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"Attempt #{self.pk} — {self.student.username} on {self.delivery}"


class Answer(TimestampedModel):
    """
    Per-question response submitted by a student.
    """

    attempt = models.ForeignKey(
        Attempt,
        on_delete=models.CASCADE,
        related_name="answers",
        help_text="Parent attempt.",
    )
    question_id = models.IntegerField(
        help_text="ID of the question from the snapshot (not live FK).",
    )
    question_snapshot = models.JSONField(
        help_text="Snapshot copy of that specific question at delivery creation time.",
    )
    student_response = models.TextField(
        blank=True,
        default="",
        help_text="Student response (e.g. choice letter 'A' or text).",
    )
    is_correct = models.BooleanField(
        null=True,
        blank=True,
        help_text="True if correct, False if incorrect, null if pending manual review.",
    )
    marks_awarded = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Marks awarded for this answer (non-negative; deductions stored separately).",
    )
    negative_deduction = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        help_text="Positive penalty deducted from the attempt total for wrong objective answers.",
    )
    grading_source = models.CharField(
        max_length=24,
        choices=GradingSource.choices,
        default=GradingSource.MANUAL_PENDING,
        db_index=True,
    )
    ai_marks_suggested = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Original mark suggested by the auto-grading engine before any teacher override.",
    )
    ai_confidence = models.FloatField(
        null=True,
        blank=True,
        help_text="Calibrated confidence score (0.0 to 1.0). Below 0.75 flags teacher review.",
    )
    ai_feedback = models.TextField(
        blank=True,
        default="",
        help_text="Concise pedagogical rationale explaining the awarded mark.",
    )
    rubric_breakdown = models.JSONField(
        default=list,
        blank=True,
        help_text="Per-criterion rubric scoring details and verbatim evidence quotes.",
    )
    teacher_overridden = models.BooleanField(
        default=False,
        help_text="True if a teacher manually changed an auto/AI-assigned mark.",
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "Answer"
        verbose_name_plural = "Answers"
        unique_together = [("attempt", "question_id")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(marks_awarded__gte=0) | models.Q(marks_awarded__isnull=True),
                name="answer_marks_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return f"Answer #{self.pk} (Q{self.question_id}) on Attempt #{self.attempt_id}"


class QuestionRubricCache(TimestampedModel):
    """
    Frozen per-question marking rubric, optional cached Vision diagram manifest,
    and teacher override few-shot calibration examples.
    """

    question_hash = models.CharField(max_length=64, unique=True, db_index=True)
    question_text = models.TextField()
    question_type = models.CharField(max_length=40, default="SHORT_ANSWER")
    max_marks = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    rubric = models.JSONField(default=list, blank=True)
    visual_manifest = models.TextField(blank=True, default="")
    teacher_examples = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = "Question Rubric Cache"
        verbose_name_plural = "Question Rubric Caches"

    def __str__(self) -> str:
        return f"Rubric {self.question_hash[:10]} ({self.question_type}, {self.max_marks}m)"


class AnswerGradeCache(TimestampedModel):
    """
    Deduplicates identical (question_hash, response_hash) answers across 100+
    students so identical answers are only graded once by the LLM.
    """

    question_hash = models.CharField(max_length=64, db_index=True)
    response_hash = models.CharField(max_length=64, db_index=True)
    marks_awarded = models.DecimalField(max_digits=5, decimal_places=2)
    is_correct = models.BooleanField(default=False)
    confidence = models.FloatField(default=0.8)
    feedback = models.TextField(blank=True, default="")
    rubric_breakdown = models.JSONField(default=list, blank=True)
    provider = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        unique_together = [("question_hash", "response_hash")]
        verbose_name = "Answer Grade Cache"
        verbose_name_plural = "Answer Grade Caches"

    def __str__(self) -> str:
        return f"Cache {self.question_hash[:8]}:{self.response_hash[:8]} -> {self.marks_awarded}"


class AutoGradingJob(TimestampedModel):
    """
    Persistent DB-backed async queue for batched subjective AI grading.
    Eliminates Redis/Celery overhead on Render free tier.
    """

    attempt = models.ForeignKey(
        Attempt,
        on_delete=models.CASCADE,
        related_name="grading_jobs",
    )
    status = models.CharField(
        max_length=16,
        choices=GradingJobStatus.choices,
        default=GradingJobStatus.QUEUED,
        db_index=True,
    )
    provider_used = models.CharField(max_length=32, blank=True, default="")
    retries = models.PositiveSmallIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name = "Auto Grading Job"
        verbose_name_plural = "Auto Grading Jobs"

    def __str__(self) -> str:
        return f"AutoGradingJob #{self.pk} (Attempt #{self.attempt_id}, {self.status})"
