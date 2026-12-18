"""
Papers app models.

Hierarchy: Paper -> PaperVersion -> Delivery

Design Principles:
- A PaperVersion, once created, is IMMUTABLE once finalized.
- Each version stores its OWN snapshot of question IDs + metadata at creation time
  (so results remain reproducible even if a Question is edited/disabled later).
- Total marks is a derived/stored value calculated and stored on save.
- Print and Online deliveries originate from the same persisted PaperVersion.
"""

from __future__ import annotations

import uuid
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import TimestampedModel
from users.tiers import get_proficiency_label


class PaperStatus(models.TextChoices):
    DRAFT = "DRAFT", _("Draft")
    FINALIZED = "FINALIZED", _("Finalized")


class VersionStatus(models.TextChoices):
    DRAFT = "DRAFT", _("Draft")
    FINALIZED = "FINALIZED", _("Finalized")


class DeliveryMode(models.TextChoices):
    PRINT = "PRINT", _("Print")
    ONLINE = "ONLINE", _("Online")


class DeliveryStatus(models.TextChoices):
    DRAFT = "DRAFT", _("Draft")
    ACTIVE = "ACTIVE", _("Active")
    CLOSED = "CLOSED", _("Closed")


class GenerationJobStatus(models.TextChoices):
    QUEUED = "QUEUED", _("Queued")
    RUNNING = "RUNNING", _("Running")
    COMPLETED = "COMPLETED", _("Completed")
    FAILED = "FAILED", _("Failed")
    CANCELLED = "CANCELLED", _("Cancelled")


def get_next_version_label(
    paper: Paper,
    *,
    proficiency_tier: int | None = None,
    variant_index: int | None = None,
) -> str:
    """
    Generate sequential version labels.
    Legacy non-tiered versions use alphabetical labels: A, B, ..., Z, AA.
    Tiered versions use explicit tier-preserving labels like 'T2-S1', 'T10-S3'.
    """
    existing_labels = set(paper.versions.values_list("version_label", flat=True))
    if proficiency_tier is not None:
        v_num = max(1, int(variant_index or 1))
        while True:
            candidate = f"T{int(proficiency_tier)}-S{v_num}"
            if candidate not in existing_labels:
                return candidate
            v_num += 1

    idx = 0
    while True:
        # Convert index to base-26 column letters
        label = ""
        n = idx
        while True:
            label = chr(ord("A") + (n % 26)) + label
            n = n // 26 - 1
            if n < 0:
                break
        if label not in existing_labels:
            return label
        idx += 1


class Paper(TimestampedModel):
    """
    A Question Paper shell / container.
    """

    title = models.CharField(
        max_length=255,
        help_text="Title of the paper (e.g. 'Class 10 Real Numbers Unit Test').",
    )
    instructions = models.TextField(
        blank=True,
        default="",
        help_text="General instructions displayed to students.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="papers",
        help_text="User who created this paper.",
    )
    school = models.ForeignKey(
        "schools.School",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="papers",
        help_text="School this paper belongs to (inherited from creator for scoping).",
    )
    chapter = models.ForeignKey(
        "content.Chapter",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="papers",
        help_text="The curriculum chapter this paper covers (optional for multi-subject papers).",
    )
    subjects = models.JSONField(
        default=list,
        blank=True,
        help_text="List of subjects/books included in multi-subject papers.",
    )
    duration_minutes = models.PositiveIntegerField(
        default=60,
        help_text="Exam duration in minutes.",
    )
    total_question_count = models.PositiveIntegerField(
        default=0,
        help_text="Target total question count.",
    )
    specifications = models.JSONField(
        default=dict,
        blank=True,
        help_text="Blueprint specifications: subject breakdown, difficulty distribution, section/bucket quotas.",
    )
    status = models.CharField(
        max_length=20,
        choices=PaperStatus.choices,
        default=PaperStatus.DRAFT,
        db_index=True,
        help_text="DRAFT | FINALIZED",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Paper"
        verbose_name_plural = "Papers"
        indexes = [
            models.Index(
                fields=["school", "status"],
                name="paper_school_status_idx",
            ),
            models.Index(
                fields=["created_by", "status"],
                name="paper_creator_status_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.get_status_display()})"


class PaperVersion(TimestampedModel):
    """
    An immutable version snapshot of a Paper.
    """

    paper = models.ForeignKey(
        Paper,
        on_delete=models.CASCADE,
        related_name="versions",
        help_text="The parent Paper container.",
    )
    version_label = models.CharField(
        max_length=16,
        help_text='Version label, e.g. "A", "B" or "T2-S1", "T10-S4".',
    )
    proficiency_tier = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        db_index=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Explicit student learning tier (1-10) for this version; null for legacy untiered versions.",
    )
    variant_index = models.PositiveSmallIntegerField(
        default=1,
        help_text="1-based paraphrased set index within its proficiency tier.",
    )
    master_version = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="paraphrased_variants",
        help_text="Optional master PaperVersion from which this paraphrased set was derived.",
    )
    question_snapshot = models.JSONField(
        default=list,
        help_text=(
            "Ordered list of question dicts captured at creation time: "
            "[{question_id, question_text, question_type, marks, difficulty, options, correct_answer}]."
        ),
    )
    total_marks = models.PositiveIntegerField(
        default=0,
        help_text="Stored total marks, computed from question_snapshot at save time.",
    )
    constraints_used = models.JSONField(
        default=dict,
        blank=True,
        help_text="The filters and constraints that produced this version (for traceability).",
    )
    status = models.CharField(
        max_length=20,
        choices=VersionStatus.choices,
        default=VersionStatus.DRAFT,
        db_index=True,
        help_text="DRAFT | FINALIZED",
    )

    class Meta:
        ordering = ["paper", "version_label"]
        verbose_name = "Paper Version"
        verbose_name_plural = "Paper Versions"
        unique_together = [("paper", "version_label")]

    def __str__(self) -> str:
        tier_tag = f" [{self.proficiency_label}]" if self.proficiency_tier else ""
        return f"{self.paper.title} — Version {self.version_label}{tier_tag} ({self.total_marks} marks)"

    @property
    def proficiency_label(self) -> str:
        return get_proficiency_label(self.proficiency_tier) if self.proficiency_tier else ""

    def clean(self) -> None:
        super().clean()
        if self.pk:
            original = PaperVersion.objects.filter(pk=self.pk).first()
            if original and original.status == VersionStatus.FINALIZED:
                if original.question_snapshot != self.question_snapshot:
                    raise ValidationError(
                        "Cannot modify question_snapshot of a finalized PaperVersion."
                    )

    def save(self, *args: Any, **kwargs: Any) -> None:
        # Recompute total_marks from question_snapshot
        if self.question_snapshot:
            self.total_marks = int(
                round(sum(float(q.get("marks", 0)) for q in self.question_snapshot))
            )
        else:
            self.total_marks = 0

        self.full_clean()
        super().save(*args, **kwargs)


class Delivery(TimestampedModel):
    """
    A delivery record configuring how a PaperVersion is given to students.
    Supports both PRINT and ONLINE modes.
    """

    paper_version = models.ForeignKey(
        PaperVersion,
        on_delete=models.CASCADE,
        related_name="deliveries",
        help_text="The specific PaperVersion being delivered.",
    )
    mode = models.CharField(
        max_length=20,
        choices=DeliveryMode.choices,
        db_index=True,
        help_text="PRINT | ONLINE",
    )
    target_class = models.ForeignKey(
        "schools.ClassSection",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deliveries",
        help_text="Class section division targeted for this delivery.",
    )
    assigned_students = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="assigned_deliveries",
        help_text="Students assigned to this test (required for ONLINE mode).",
    )
    status = models.CharField(
        max_length=20,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.ACTIVE,
        db_index=True,
        help_text="DRAFT | ACTIVE | CLOSED",
    )
    available_from = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Start of the availability window (optional).",
    )
    available_until = models.DateTimeField(
        null=True,
        blank=True,
        help_text="End of the availability window (optional).",
    )
    batch_id = models.UUIDField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Optional shared batch UUID grouping deliveries created in one tiered class dispatch.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_deliveries",
        help_text="The user (teacher/admin) who created this delivery.",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Delivery"
        verbose_name_plural = "Deliveries"
        indexes = [
            models.Index(
                fields=["status", "available_until"],
                name="delivery_status_avail_idx",
            ),
            models.Index(
                fields=["created_by", "status"],
                name="delivery_creator_status_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(available_until__gte=models.F("available_from"))
                    | models.Q(available_from__isnull=True)
                    | models.Q(available_until__isnull=True)
                ),
                name="delivery_dates_valid",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"Delivery #{self.pk} ({self.mode}) — "
            f"{self.paper_version.paper.title} [v{self.paper_version.version_label}]"
        )


class PaperGenerationJob(TimestampedModel):
    """
    Persistent background job for paced multi-chunk AI question generation
    from large PDFs (avoids Render HTTP timeouts and Gemini RPM bursts).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(
        Paper,
        on_delete=models.CASCADE,
        related_name="generation_jobs",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="paper_generation_jobs",
    )
    status = models.CharField(
        max_length=20,
        choices=GenerationJobStatus.choices,
        default=GenerationJobStatus.QUEUED,
        db_index=True,
    )
    constraints = models.JSONField(default=dict, blank=True)
    total_pages = models.PositiveIntegerField(default=0)
    total_chunks = models.PositiveIntegerField(default=1)
    completed_chunks = models.PositiveIntegerField(default=0)
    current_stage = models.CharField(max_length=160, blank=True, default="Queued for paced AI generation...")
    current_page_range = models.CharField(max_length=64, blank=True, default="")
    eta_seconds = models.PositiveIntegerField(default=0)
    questions_drafted = models.PositiveIntegerField(default=0)
    result_questions = models.JSONField(default=list, blank=True)
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Paper Generation Job"
        verbose_name_plural = "Paper Generation Jobs"
        indexes = [
            models.Index(fields=["paper", "status"], name="papergenjob_paper_status_idx"),
        ]

    def __str__(self) -> str:
        return f"GenJob {self.id} ({self.status}) for Paper #{self.paper_id}"


class PdfInspectionJob(TimestampedModel):
    """
    Persistent background job for RAM-safe multi-page PDF text, handwriting OCR,
    and diagram extraction across 100+ page documents.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pdf_inspection_jobs",
    )
    filename = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64, blank=True, default="", db_index=True)
    canonical_pdf = models.ForeignKey(
        "content_ingestion.CanonicalPdfDocument",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="inspection_jobs",
    )
    status = models.CharField(
        max_length=20,
        choices=GenerationJobStatus.choices,
        default=GenerationJobStatus.QUEUED,
        db_index=True,
    )
    total_pages = models.PositiveIntegerField(default=0)
    processed_pages = models.PositiveIntegerField(default=0)
    figures_found = models.PositiveIntegerField(default=0)
    ocr_pages_count = models.PositiveIntegerField(default=0)
    current_stage = models.CharField(
        max_length=180,
        blank=True,
        default="Queued for full-document scan...",
    )
    eta_seconds = models.PositiveIntegerField(default=0)
    result_payload = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "PDF Inspection Job"
        verbose_name_plural = "PDF Inspection Jobs"
        indexes = [
            models.Index(fields=["created_by", "status"], name="pdfinspjob_user_status_idx"),
        ]

    def __str__(self) -> str:
        return f"InspectJob {self.id} ({self.status}) — {self.filename}"


class PaperExportJob(TimestampedModel):
    """
    Persistent background job for disk-backed, RAM-safe bulk PDF/DOCX ZIP export.
    Writes each PDF/DOCX sequentially to temporary disk storage so Render's ~100 MB
    RAM headroom is never exceeded even across 50-100+ paper sets.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(
        Paper,
        on_delete=models.CASCADE,
        related_name="export_jobs",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="paper_export_jobs",
    )
    status = models.CharField(
        max_length=20,
        choices=GenerationJobStatus.choices,
        default=GenerationJobStatus.QUEUED,
        db_index=True,
    )
    export_format = models.CharField(max_length=12, default="pdf")
    include_keys = models.BooleanField(default=True)
    lines_per_mark = models.PositiveSmallIntegerField(default=2)
    line_style = models.CharField(max_length=16, default="dotted")
    version_ids = models.JSONField(default=list, blank=True)
    total_items = models.PositiveIntegerField(default=1)
    completed_items = models.PositiveIntegerField(default=0)
    current_stage = models.CharField(
        max_length=180,
        blank=True,
        default="Queued for print pack export...",
    )
    file_path = models.CharField(max_length=512, blank=True, default="")
    filename = models.CharField(max_length=255, blank=True, default="")
    file_size_bytes = models.BigIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Paper Export Job"
        verbose_name_plural = "Paper Export Jobs"
        indexes = [
            models.Index(fields=["paper", "status"], name="paperexport_paper_status_idx"),
        ]

    def __str__(self) -> str:
        return f"ExportJob {self.id} ({self.status}, {self.export_format}) for Paper #{self.paper_id}"


