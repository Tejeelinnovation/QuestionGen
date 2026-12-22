"""
Users app models.

Three models live here:
  - User          — the single user entity for all roles
  - Capability    — an atomic permission right (fixed set, stored in DB)
  - UserCapability — the many-to-many grant record (source of truth for authz)

DESIGN PRINCIPLE: There is NO separate model per role. "Role" (Super Admin /
School Admin / Teacher / Student) is only a computed display label derived from
which Capabilities a User has been granted.  All access-control decisions MUST
check UserCapability — never branch on a stored role field.
"""

from __future__ import annotations

from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from .managers import UserManager
from .tiers import DEFAULT_PROFICIENCY_TIER, get_proficiency_label
from core.models import TimestampedModel


# ---------------------------------------------------------------------------
# Capability choices — the complete, bounded set of atomic permissions.
# Additions must be documented in PROJECT_CONTEXT.md before landing.
# ---------------------------------------------------------------------------
class CapabilityName(models.TextChoices):
    CREATE_SCHOOL = "CREATE_SCHOOL", _("Create School")
    CREATE_SCHOOL_ADMIN = "CREATE_SCHOOL_ADMIN", _("Create School Admin")
    CREATE_TEACHER = "CREATE_TEACHER", _("Create Teacher")
    CREATE_STUDENT = "CREATE_STUDENT", _("Create Student")
    GENERATE_SELECT_QUESTIONS = "GENERATE_SELECT_QUESTIONS", _("Generate / Select Questions")
    CREATE_PAPER = "CREATE_PAPER", _("Create Paper")
    ASSIGN_TEST = "ASSIGN_TEST", _("Assign Test")
    ATTEMPT_TEST = "ATTEMPT_TEST", _("Attempt Test")
    VIEW_OWN_RESULT = "VIEW_OWN_RESULT", _("View Own Result")
    VIEW_SCHOOL_WIDE_CONTROLS = "VIEW_SCHOOL_WIDE_CONTROLS", _("View School-Wide Controls")
    INGEST_GLOBAL_QUESTIONS = "INGEST_GLOBAL_QUESTIONS", _("Ingest Global Questions")
    DATA_ENTRY_OPERATOR = "DATA_ENTRY_OPERATOR", _("Data Entry Operator (QBM)")
    VALIDATOR = "VALIDATOR", _("Question Validator (QBM)")
    UPLOAD_STUDY_MATERIAL = "UPLOAD_STUDY_MATERIAL", _("Upload Study Material")
    VIEW_PYQ_INSIGHTS = "VIEW_PYQ_INSIGHTS", _("View PYQ Insights & Summary Notes")
    MANAGE_PYQ_PAPERS = "MANAGE_PYQ_PAPERS", _("Upload & Analyze Past Year Papers")


class Capability(models.Model):
    """
    Represents one atomic permission right in the system.

    Rows are pre-populated by a data migration; application code must never
    create new Capability rows at runtime — the set is intentionally fixed
    and bounded. This gives FK-level integrity in UserCapability and lets us
    query "who has capability X?" efficiently.
    """

    name = models.CharField(
        max_length=60,
        unique=True,
        choices=CapabilityName.choices,
        help_text="Identifier for this capability (must match CapabilityName choices).",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Capability"
        verbose_name_plural = "Capabilities"

    def __str__(self) -> str:
        return self.get_name_display()


class User(AbstractUser):
    """
    Single User model for the entire system.

    Added fields
    ------------
    school     : FK to School; null for Super Admins who span all schools.
    created_by : Self-referencing FK tracking which user created this user.
                 Used for scope enforcement: a Teacher can only manage
                 students whose created_by chain leads back to them.

    Role is NEVER stored here.  To determine a user's display role, call
    ``user.role_label``.  To check whether a user can perform an action,
    call ``user.has_capability("CAPABILITY_NAME")``.
    """

    # Null = Super Admin (no school boundary).
    school = models.ForeignKey(
        "schools.School",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="users",
        help_text="School this user belongs to. Null → Super Admin (no school boundary).",
    )

    # Tracks who created this user — used for hierarchical scope enforcement.
    created_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_users",
        help_text="User who created this account (for scope enforcement).",
    )

    # Explicit hierarchical role (Super Admin, School Admin, Teacher, Student)
    role = models.CharField(
        max_length=30,
        blank=True,
        default="",
        help_text="Explicit hierarchical role: Super Admin, School Admin, Teacher, Student.",
    )

    mobile_number = models.CharField(
        max_length=15,
        default="+919876543210",
        help_text="Indian mobile number with +91 country code and 10 digits.",
    )

    class_section = models.ForeignKey(
        "schools.ClassSection",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="students",
        help_text="Class division this student is enrolled in.",
    )

    gr_number = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="General Register (GR) Number / Student Registration ID.",
    )

    roll_number = models.CharField(
        max_length=30,
        blank=True,
        default="",
        help_text="Class Roll Number where applicable.",
    )

    primary_subject = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Subject specialization or subjects taught by this faculty member (e.g. Mathematics, Science).",
    )

    proficiency_tier = models.PositiveSmallIntegerField(
        default=DEFAULT_PROFICIENCY_TIER,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Teacher-assigned student proficiency tier (1-10) mapped to friendly labels.",
    )

    # Automated "Friendly Challenge" Progression & Protected Downgrade State
    tier_locked = models.BooleanField(
        default=False,
        help_text="When True, automated tier upgrades/downgrades pause until unlocked by a teacher.",
    )
    tier_streak_up = models.PositiveSmallIntegerField(
        default=0,
        help_text="Consecutive qualifying strong evaluated exams toward next Friendly Challenge upgrade.",
    )
    tier_streak_down = models.PositiveSmallIntegerField(
        default=0,
        help_text="Consecutive low evaluated exams toward a protected downgrade.",
    )
    tier_exams_since_change = models.PositiveSmallIntegerField(
        default=0,
        help_text="Substantive evaluated exams completed since last tier transition (cooldown counter).",
    )
    tier_support_flag = models.BooleanField(
        default=False,
        help_text="Early support flag triggered after 3 consecutive low exams before any step-down.",
    )
    tier_last_changed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp of last automated or manual tier transition.",
    )

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        verbose_name = "User"
        verbose_name_plural = "Users"

    # ------------------------------------------------------------------
    # Capability helpers
    # ------------------------------------------------------------------

    def has_capability(self, capability_name: str) -> bool:
        """
        Return True if this user has been granted the named capability.

        Parameters
        ----------
        capability_name:
            One of the ``CapabilityName`` string values, e.g.
            ``"CREATE_TEACHER"``.
        """
        return self.user_capabilities.filter(
            capability__name=capability_name
        ).exists()

    def get_capabilities(self):
        """Return QuerySet of Capability objects granted to this user."""
        return Capability.objects.filter(
            user_capabilities__user=self
        ).distinct()

    # ------------------------------------------------------------------
    # Role label — display & scope resolution
    # ------------------------------------------------------------------

    @property
    def role_label(self) -> str:
        """
        Role label resolved from explicit role field if set, or computed
        from capabilities if not set (legacy fallback).
        """
        if self.role:
            role_map = {
                "super_admin": "Super Admin",
                "school_admin": "School Admin",
                "teacher": "Teacher",
                "student": "Student",
                "qbm": "Question Bank Manager",
                "deo": "Data Entry Operator",
                "DEO": "Data Entry Operator",
                "validator": "Validator",
                "Validator": "Validator",
                "deo_validator": "DEO & Validator",
                "DEO & Validator": "DEO & Validator",
                "Super Admin": "Super Admin",
                "School Admin": "School Admin",
                "Teacher": "Teacher",
                "Student": "Student",
                "Question Bank Manager": "Question Bank Manager",
                "Data Entry Operator": "Data Entry Operator",
            }
            return role_map.get(self.role, self.role)

        caps = set(
            self.user_capabilities.select_related("capability")
            .values_list("capability__name", flat=True)
        )

        if CapabilityName.CREATE_SCHOOL in caps:
            return "Super Admin"
        if CapabilityName.INGEST_GLOBAL_QUESTIONS in caps:
            return "Question Bank Manager"
        if CapabilityName.DATA_ENTRY_OPERATOR in caps and CapabilityName.VALIDATOR in caps:
            return "DEO & Validator"
        if CapabilityName.VALIDATOR in caps:
            return "Validator"
        if CapabilityName.DATA_ENTRY_OPERATOR in caps:
            return "Data Entry Operator"
        if CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS in caps and self.school_id:
            return "School Admin"
        if CapabilityName.CREATE_STUDENT in caps and self.school_id:
            return "Teacher"
        if CapabilityName.ATTEMPT_TEST in caps:
            return "Student"
        return "Custom"

    @property
    def proficiency_label(self) -> str:
        """Friendly non-numeric tier badge name for this student."""
        return get_proficiency_label(self.proficiency_tier)


class UserCapability(models.Model):
    """
    Many-to-many grant record between a User and a Capability.

    This is the source of truth for authorisation.  Granting or revoking
    a capability is done by creating or deleting rows here.
    """

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="user_capabilities",
    )
    capability = models.ForeignKey(
        Capability,
        on_delete=models.CASCADE,
        related_name="user_capabilities",
    )
    granted_at = models.DateTimeField(auto_now_add=True)
    granted_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="capabilities_granted",
        help_text="User who granted this capability; null for bootstrap/system grants.",
    )

    class Meta:
        unique_together = [("user", "capability")]
        ordering = ["capability__name"]
        verbose_name = "User Capability"
        verbose_name_plural = "User Capabilities"

    def __str__(self) -> str:
        return f"{self.user.username} → {self.capability.name}"


class TierChangeDirection(models.TextChoices):
    UP = "UP", _("Friendly Challenge Upgrade")
    DOWN = "DOWN", _("Protected Support Adjustment")
    TEACHER_MANUAL = "TEACHER_MANUAL", _("Teacher / Admin Override")
    REQUEST_APPROVED = "REQUEST_APPROVED", _("Approved Tier Request")


class TierProgressionLog(TimestampedModel):
    """
    Immutable log of every student proficiency tier transition (automated or manual).
    Supports transparency for teachers/admins and celebration banners for students.
    """

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="tier_progression_logs",
    )
    from_tier = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    to_tier = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    direction = models.CharField(
        max_length=24,
        choices=TierChangeDirection.choices,
        db_index=True,
    )
    reason = models.TextField(
        help_text="Human-friendly summary explaining why this milestone or adjustment happened.",
    )
    trigger_attempt = models.ForeignKey(
        "attempts.Attempt",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tier_progression_logs",
    )
    changed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tier_changes_applied",
    )
    exam_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    rolling_average = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    streak_count = models.PositiveSmallIntegerField(default=0)
    subject = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Academic subject this tier transition applies to (blank for legacy overall changes).",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Tier Progression Log"
        verbose_name_plural = "Tier Progression Logs"
        indexes = [
            models.Index(
                fields=["student", "-created_at"],
                name="tier_log_student_created_idx",
            ),
        ]

    def __str__(self) -> str:
        prefix = f"[{self.subject}] " if self.subject else ""
        return (
            f"{prefix}{self.student.username}: {get_proficiency_label(self.from_tier)}"
            f" -> {get_proficiency_label(self.to_tier)} ({self.direction})"
        )


class TierRequestType(models.TextChoices):
    UPGRADE_ELIGIBLE = "UPGRADE_ELIGIBLE", _("Eligible Upgrade Request")
    DOWNGRADE_REVIEW = "DOWNGRADE_REVIEW", _("Downgrade Review Request")
    HIGHER_TIER_CHALLENGE = "HIGHER_TIER_CHALLENGE", _("Higher-Tier Challenge Request")


class TierRequestStatus(models.TextChoices):
    PENDING = "PENDING", _("Pending Review")
    IN_EVALUATION = "IN_EVALUATION", _("In Evaluation")
    APPROVED = "APPROVED", _("Approved")
    REJECTED = "REJECTED", _("Rejected")
    CANCELLED = "CANCELLED", _("Cancelled")


class StudentSubjectTier(TimestampedModel):
    """
    Per-subject proficiency tier and approval-based progression state for a student.
    Replaces automatic global upgrades/downgrades with subject-scoped eligibility tracking.
    """

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="subject_tiers",
    )
    subject = models.CharField(
        max_length=120,
        help_text="Display name of the subject (e.g. 'Mathematics', 'Physics').",
    )
    subject_key = models.CharField(
        max_length=120,
        db_index=True,
        help_text="Normalized lowercase key used for deduplication and teacher routing.",
    )
    proficiency_tier = models.PositiveSmallIntegerField(
        default=DEFAULT_PROFICIENCY_TIER,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Current tier (1-10) for this student in this subject.",
    )
    tier_locked = models.BooleanField(
        default=False,
        help_text="When True, progression eligibility evaluation is paused for this subject.",
    )
    tier_streak_up = models.PositiveSmallIntegerField(default=0)
    tier_streak_down = models.PositiveSmallIntegerField(default=0)
    tier_exams_since_change = models.PositiveSmallIntegerField(default=0)
    tier_support_flag = models.BooleanField(default=False)

    # Approval-based eligibility flags (set by evaluation engine, never auto-mutated)
    eligible_for_upgrade = models.BooleanField(default=False)
    eligible_upgrade_reason = models.TextField(blank=True, default="")
    eligible_for_downgrade = models.BooleanField(default=False)
    eligible_downgrade_reason = models.TextField(blank=True, default="")
    last_trigger_attempt = models.ForeignKey(
        "attempts.Attempt",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="triggered_subject_tiers",
    )
    cooldown_until = models.DateTimeField(
        null=True,
        blank=True,
        help_text="If set in the future, student cannot submit new tier requests for this subject until then.",
    )
    tier_last_changed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["subject"]
        unique_together = [("student", "subject_key")]
        verbose_name = "Student Subject Tier"
        verbose_name_plural = "Student Subject Tiers"
        indexes = [
            models.Index(
                fields=["student", "subject_key"],
                name="subj_tier_student_key_idx",
            ),
        ]

    @property
    def proficiency_label(self) -> str:
        return get_proficiency_label(self.proficiency_tier)

    def __str__(self) -> str:
        return f"{self.student.username} — {self.subject}: {self.proficiency_label}"


class TierRequest(TimestampedModel):
    """
    Tracks a student's upgrade eligibility request, a system-flagged downgrade review,
    or a student-initiated higher-tier challenge request for a specific subject.
    """

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="tier_requests",
    )
    school = models.ForeignKey(
        "schools.School",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="tier_requests",
    )
    class_section = models.ForeignKey(
        "schools.ClassSection",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tier_requests",
    )
    subject = models.CharField(max_length=120)
    subject_key = models.CharField(max_length=120, db_index=True)
    request_type = models.CharField(
        max_length=32,
        choices=TierRequestType.choices,
        db_index=True,
    )
    status = models.CharField(
        max_length=24,
        choices=TierRequestStatus.choices,
        default=TierRequestStatus.PENDING,
        db_index=True,
    )
    current_tier = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    requested_tier = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    assigned_teacher = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_tier_requests",
        help_text="Specific teacher resolved for this student's class and subject.",
    )
    routing_source = models.CharField(
        max_length=40,
        blank=True,
        default="",
        help_text="How assigned_teacher was resolved: CLASS_SUBJECT_TEACHER | EXAM_CONDUCTOR | CLASS_TEACHER | SCHOOL_ADMIN | UNASSIGNED",
    )
    student_note = models.TextField(blank=True, default="")
    eligibility_snapshot = models.JSONField(default=dict, blank=True)

    teacher_decision_tier = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Exact tier applied when approved (teacher chooses any tier 1..10).",
    )
    teacher_comment = models.TextField(blank=True, default="")
    decided_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="decided_tier_requests",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    cooldown_days = models.PositiveIntegerField(
        default=0,
        help_text="Custom cooldown period (in days) imposed when rejecting a request.",
    )
    cooldown_until = models.DateTimeField(null=True, blank=True)
    evaluation_deliveries = models.ManyToManyField(
        "papers.Delivery",
        blank=True,
        related_name="tier_requests",
        help_text="Challenge or custom follow-up exams assigned to evaluate this request.",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Tier Request"
        verbose_name_plural = "Tier Requests"
        indexes = [
            models.Index(
                fields=["assigned_teacher", "status"],
                name="tier_req_teacher_status_idx",
            ),
            models.Index(
                fields=["student", "subject_key", "status"],
                name="tier_req_stu_subj_status_idx",
            ),
            models.Index(
                fields=["school", "status"],
                name="tier_req_school_status_idx",
            ),
        ]

    @property
    def current_label(self) -> str:
        return get_proficiency_label(self.current_tier)

    @property
    def requested_label(self) -> str:
        return get_proficiency_label(self.requested_tier)

    @property
    def decision_label(self) -> str | None:
        if self.teacher_decision_tier is None:
            return None
        return get_proficiency_label(self.teacher_decision_tier)

    def __str__(self) -> str:
        return (
            f"TierRequest #{self.pk} ({self.student.username}, {self.subject}, "
            f"{self.request_type}, {self.status})"
        )
