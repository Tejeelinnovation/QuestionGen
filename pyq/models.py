"""
PYQ (Previous Year Question Paper) & Topic Revision Notes models.

Design Principles:
- Zero raw PDF/DOCX file storage: uploaded files are extracted in a temporary
  file that is deleted immediately, persisting only structured JSON in PostgreSQL.
- Supports both Global Board Stock (school=None, seeded by Super Admin) and
  Organization-Private Stock (school=<School>, uploaded by enabled institutions).
- Stores deterministic frequency metrics alongside synthesized topic revision notes.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import TimestampedModel


class PyqSourceType(models.TextChoices):
    GLOBAL_SEED = "GLOBAL_SEED", _("Global Board Stock")
    SCHOOL_UPLOAD = "SCHOOL_UPLOAD", _("Institution Upload")
    INTERNAL_PAPER = "INTERNAL_PAPER", _("Platform Paper Snapshot")


class PyqReportStatus(models.TextChoices):
    DRAFT = "DRAFT", _("Draft")
    PUBLISHED = "PUBLISHED", _("Published")


class PastPaperDocument(TimestampedModel):
    """
    Structured JSON representation of a past-year question paper.
    Never stores the source PDF/DOCX binary on disk or cloud storage.
    """

    school = models.ForeignKey(
        "schools.School",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="past_papers",
        help_text="Null for Global Board Stock; set for school/coaching uploaded papers.",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="uploaded_past_papers",
    )
    source_type = models.CharField(
        max_length=25,
        choices=PyqSourceType.choices,
        default=PyqSourceType.SCHOOL_UPLOAD,
        db_index=True,
    )
    source_paper_version = models.ForeignKey(
        "papers.PaperVersion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pyq_exports",
    )
    title = models.CharField(max_length=255)
    board = models.CharField(max_length=100, default="CBSE", db_index=True)
    standard = models.PositiveSmallIntegerField(null=True, blank=True, default=10, db_index=True)
    academic_level = models.CharField(
        max_length=120,
        blank=True,
        default="",
        db_index=True,
        help_text="Flexible academic level/program (e.g. 'Class 10', 'B.Tech CSE - Sem 3', 'JEE', 'GATE').",
    )
    subject = models.CharField(max_length=120, db_index=True)
    medium = models.CharField(max_length=60, default="English", db_index=True)
    exam_year = models.PositiveSmallIntegerField(db_index=True)
    exam_session = models.CharField(max_length=60, blank=True, default="")
    content_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        help_text="SHA-256 hash of normalized extracted text to prevent duplicate JSON storage.",
    )
    questions_json = models.JSONField(
        default=list,
        help_text="Extracted structured questions: [{question_no, question_text, marks, question_type, topic_name, concept_tag}].",
    )
    question_count = models.PositiveIntegerField(default=0)
    total_marks = models.FloatField(default=0.0)
    extraction_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-exam_year", "-created_at"]
        verbose_name = "Past Paper Document"
        verbose_name_plural = "Past Paper Documents"
        indexes = [
            models.Index(
                fields=["board", "standard", "subject", "medium", "exam_year"],
                name="pyq_doc_curriculum_idx",
            ),
            models.Index(
                fields=["school", "standard", "subject"],
                name="pyq_doc_school_subj_idx",
            ),
        ]

    @property
    def academic_level_display(self) -> str:
        if self.academic_level and self.academic_level.strip():
            return self.academic_level.strip()
        if self.standard is not None:
            return f"Class {self.standard}"
        return "General"

    def __str__(self) -> str:
        scope = self.school.name if self.school_id else "Global"
        return f"[{scope}] {self.board} {self.academic_level_display} {self.subject} ({self.exam_year})"


class PyqAnalysisReport(TimestampedModel):
    """
    Persisted frequency analysis & topic-wise summary notes generated from
    multiple PastPaperDocument JSON records (optionally enriched from textbooks).
    """

    school = models.ForeignKey(
        "schools.School",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="pyq_reports",
        help_text="Null for global reports; set for institution-scoped reports.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_pyq_reports",
    )
    title = models.CharField(max_length=255)
    board = models.CharField(max_length=100, default="CBSE", db_index=True)
    standard = models.PositiveSmallIntegerField(null=True, blank=True, default=10, db_index=True)
    academic_level = models.CharField(
        max_length=120,
        blank=True,
        default="",
        db_index=True,
        help_text="Flexible academic level/program (e.g. 'Class 10', 'B.Tech CSE - Sem 3', 'JEE', 'GATE').",
    )
    subject = models.CharField(max_length=120, db_index=True)
    medium = models.CharField(max_length=60, default="English", db_index=True)
    include_global_stock = models.BooleanField(default=True)
    textbook_enriched = models.BooleanField(default=False)
    matched_textbook_titles = models.JSONField(default=list, blank=True)
    paper_ids = models.JSONField(default=list, blank=True)
    years_covered = models.JSONField(default=list, blank=True)
    papers_analyzed_count = models.PositiveIntegerField(default=0)
    total_questions_analyzed = models.PositiveIntegerField(default=0)
    topic_stats_json = models.JSONField(default=list, blank=True)
    repeated_clusters_json = models.JSONField(default=list, blank=True)
    summary_notes_json = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=20,
        choices=PyqReportStatus.choices,
        default=PyqReportStatus.PUBLISHED,
        db_index=True,
    )

    class Meta:
        ordering = ["-updated_at", "-created_at"]
        verbose_name = "PYQ Analysis Report"
        verbose_name_plural = "PYQ Analysis Reports"
        indexes = [
            models.Index(
                fields=["school", "status", "standard", "subject"],
                name="pyq_report_scope_idx",
            ),
        ]

    @property
    def academic_level_display(self) -> str:
        if self.academic_level and self.academic_level.strip():
            return self.academic_level.strip()
        if self.standard is not None:
            return f"Class {self.standard}"
        return "General"

    def __str__(self) -> str:
        return f"{self.title} ({self.papers_analyzed_count} papers)"
