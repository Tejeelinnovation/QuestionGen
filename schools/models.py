"""
Schools app models.

`School` is the multi-tenancy boundary — every user except Super Admins
belongs to exactly one School. All content (papers, questions, students)
is implicitly scoped within the school that owns it.
"""

from django.conf import settings
from django.db import models


class InstitutionType(models.TextChoices):
    SCHOOL = "SCHOOL", "School (K-12)"
    COLLEGE = "COLLEGE", "College / University"
    COACHING = "COACHING", "Coaching / Competitive"
    HYBRID = "HYBRID", "Multi-Track (School + College + Coaching)"


class ClassLevelType(models.TextChoices):
    SCHOOL = "SCHOOL", "School (Class 1-12)"
    COLLEGE = "COLLEGE", "College / Degree (Semester / Year)"
    COACHING = "COACHING", "Coaching / Competitive Batch"
    CUSTOM = "CUSTOM", "Custom Program / Cohort"


class School(models.Model):
    """
    Represents an educational institution / organisation.

    Acts as the primary tenant boundary: School Admins, Teachers, and
    Students all have a FK to their School. Super Admins have no School
    (school=None) and can see across all schools.
    """

    name = models.CharField(
        max_length=255,
        unique=True,
        help_text="Full legal / display name of the school.",
    )
    institution_type = models.CharField(
        max_length=20,
        choices=InstitutionType.choices,
        default=InstitutionType.SCHOOL,
        help_text="Primary institution track: School, College, Coaching, or Multi-Track.",
    )

    # Super Admin configurable capacity limits
    max_students = models.PositiveIntegerField(
        default=500,
        help_text="Maximum student enrollment capacity permitted by Super Admin.",
    )
    max_teachers = models.PositiveIntegerField(
        default=50,
        help_text="Maximum teacher accounts capacity permitted by Super Admin.",
    )

    # Organization-level Question Bank capability configuration
    question_bank_enabled = models.BooleanField(
        default=False,
        help_text="Whether Question Bank capability is enabled for this organization by Super Admin.",
    )

    # Super Admin configurable validation workflow toggle (DEO -> Validator -> Approved Question Bank)
    validation_workflow_enabled = models.BooleanField(
        default=False,
        help_text="Controls whether the school uses the DEO -> Validator validation workflow or direct question generation.",
    )

    # Super Admin configurable PYQ Trend & Summary Notes Analyzer toggle
    pyq_analysis_enabled = models.BooleanField(
        default=False,
        help_text="Whether Previous Year Paper (PYQ) Trend & Summary Notes Analyzer is enabled for this organization by Super Admin.",
    )

    # Reserved for future school-level configuration (e.g. logo URL, timezone,
    # feature flags). Stored as JSON so schema changes don't require migrations.
    config = models.JSONField(
        default=dict,
        blank=True,
        help_text="Arbitrary school-level configuration (feature flags, etc.).",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "School"
        verbose_name_plural = "Schools"

    def __str__(self) -> str:
        return self.name


class ClassSection(models.Model):
    """
    Represents an academic class, college program/semester, coaching batch,
    or custom cohort within an institution
    (e.g. 'Class 10-A', 'B.Tech CSE — Sem 3 (A)', 'JEE — 2026 Target (Batch 1)').
    """

    school = models.ForeignKey(
        School,
        on_delete=models.CASCADE,
        related_name="classes",
        help_text="School tenant owning this class division.",
    )
    level_type = models.CharField(
        max_length=20,
        choices=ClassLevelType.choices,
        default=ClassLevelType.SCHOOL,
        db_index=True,
        help_text="Academic track type: SCHOOL, COLLEGE, COACHING, or CUSTOM.",
    )
    standard = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Standard / Grade level for school classes (1-12). Optional for college/coaching/custom.",
    )
    program = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Degree, course, or exam track (e.g. 'B.Tech CSE', 'B.Com', 'JEE', 'NEET', 'GATE', 'UPSC').",
    )
    academic_term = models.CharField(
        max_length=60,
        blank=True,
        default="",
        help_text="Semester, year, or batch target (e.g. 'Sem 3', 'Year 2', '2026 Target', 'Dropper').",
    )
    section = models.CharField(
        max_length=20,
        default="A",
        help_text="Division, section, or batch code (e.g. 'A', 'B', 'Batch-1').",
    )
    custom_label = models.CharField(
        max_length=160,
        blank=True,
        default="",
        help_text="Optional custom display label overriding the auto-generated cohort name.",
    )
    max_students = models.PositiveIntegerField(
        default=40,
        help_text="Maximum student capacity allowed in this division (set by School Admin).",
    )
    class_teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="managed_class",
        help_text="Main faculty instructor acting as the Class Teacher.",
    )
    class_teacher_subject = models.CharField(
        max_length=100,
        blank=True,
        default="General",
        help_text="Primary subject taught by the Class Teacher (e.g., Mathematics).",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["level_type", "standard", "program", "academic_term", "section"]
        verbose_name = "Class Section"
        verbose_name_plural = "Class Sections"

    @property
    def academic_level(self) -> str:
        """Canonical level string without division suffix (e.g. 'Class 10', 'B.Tech CSE - Sem 3', 'JEE - 2026 Target')."""
        if self.custom_label and self.custom_label.strip():
            return self.custom_label.strip()
        if self.level_type == ClassLevelType.SCHOOL and self.standard:
            return f"Class {self.standard}"
        parts = [p.strip() for p in (self.program, self.academic_term) if p and p.strip()]
        if parts:
            return " - ".join(parts)
        if self.standard:
            return f"Class {self.standard}"
        return "General Cohort"

    @property
    def name(self) -> str:
        if self.custom_label and self.custom_label.strip():
            label = self.custom_label.strip()
            sec = (self.section or "").strip()
            if sec and sec.lower() not in label.lower():
                return f"{label} ({sec})"
            return label
        if self.level_type == ClassLevelType.SCHOOL and self.standard:
            return f"Class {self.standard}-{self.section}"
        base = self.academic_level
        sec = (self.section or "").strip()
        return f"{base} ({sec})" if sec else base

    def __str__(self) -> str:
        return f"{self.name} ({self.school.name})"


class ClassSubjectTeacher(models.Model):
    """
    Mapping between a ClassSection, an academic subject, and the assigned faculty teacher.
    """

    class_section = models.ForeignKey(
        ClassSection,
        on_delete=models.CASCADE,
        related_name="subject_teachers",
        help_text="Class division receiving instruction.",
    )
    subject = models.CharField(
        max_length=100,
        help_text="Subject name (e.g., Mathematics, Science, English, Social Science).",
    )
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="teaching_assignments",
        help_text="Assigned faculty instructor for this subject.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["subject"]
        unique_together = ("class_section", "subject")
        verbose_name = "Class Subject Teacher"
        verbose_name_plural = "Class Subject Teachers"

    def __str__(self) -> str:
        return f"{self.class_section.name} — {self.subject} ({self.teacher.username})"

