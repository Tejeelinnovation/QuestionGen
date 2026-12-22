"""
Core app models.

Provides:
  - TimestampedModel  — abstract base with created_at / updated_at
  - AuditLog          — immutable audit trail for security-sensitive actions
"""

from django.db import models
from django.conf import settings


class TimestampedModel(models.Model):
    """
    Abstract base model that adds created_at / updated_at timestamps.

    All domain models should extend this so we get consistent audit fields
    without repeating the definition.
    """

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """
    Append-only audit trail.

    Every security-sensitive action (user creation, capability grant/revoke,
    login, etc.) MUST write an entry here. Rows must never be updated or
    deleted — they are evidence.

    Fields
    ------
    user        : Who performed the action. Nullable so system-initiated
                  actions (e.g. bootstrap) can be recorded.
    action      : Short snake_case verb, e.g. "user.created",
                  "capability.granted", "capability.revoked", "user.login".
    target_type : Django content-type label of the affected object,
                  e.g. "users.user", "schools.school".
    target_id   : String representation of the affected object's PK.
    timestamp   : When the action occurred (set automatically).
    metadata    : Arbitrary JSON for extra context (old value, new value,
                  IP address, etc.).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
        help_text="User who performed the action; null for system actions.",
    )
    action = models.CharField(
        max_length=100,
        db_index=True,
        help_text='Short snake_case verb, e.g. "user.created".',
    )
    target_type = models.CharField(
        max_length=100,
        db_index=True,
        help_text='App-label.model-name, e.g. "users.user".',
    )
    target_id = models.CharField(
        max_length=255,
        db_index=True,
        help_text="String PK of the affected object.",
    )
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Arbitrary extra context (old/new values, IP, etc.).",
    )

    class Meta:
        ordering = ["-timestamp"]
        verbose_name = "Audit Log"
        verbose_name_plural = "Audit Logs"
        # Composite index for common "show all actions on object X" query.
        indexes = [
            models.Index(fields=["target_type", "target_id"], name="auditlog_target_idx"),
        ]

    def __str__(self) -> str:
        actor = self.user_id or "system"
        return f"[{self.timestamp}] {actor} → {self.action} on {self.target_type}:{self.target_id}"


class AIModelDailyUsage(models.Model):
    """
    Aggregated daily Gemini API telemetry per model aligned to Google's
    Pacific Time (America/Los_Angeles) quota reset day.
    """

    model_name = models.CharField(max_length=120, db_index=True)
    quota_date = models.DateField(db_index=True)
    requests_total = models.PositiveIntegerField(default=0)
    requests_succeeded = models.PositiveIntegerField(default=0)
    requests_rate_limited = models.PositiveIntegerField(default=0)
    requests_errored = models.PositiveIntegerField(default=0)
    baseline_used_offset = models.PositiveIntegerField(default=0)
    prompt_tokens = models.BigIntegerField(default=0)
    output_tokens = models.BigIntegerField(default=0)
    total_tokens = models.BigIntegerField(default=0)
    last_status = models.CharField(max_length=32, default="IDLE")
    last_error = models.CharField(max_length=255, blank=True, default="")
    last_feature = models.CharField(max_length=64, blank=True, default="")
    feature_counts = models.JSONField(default=dict, blank=True)
    last_called_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("model_name", "quota_date")
        ordering = ["-quota_date", "model_name"]
        verbose_name = "AI Model Daily Usage"
        verbose_name_plural = "AI Model Daily Usages"

    def __str__(self) -> str:
        return f"{self.quota_date} | {self.model_name}: {self.requests_total} reqs ({self.last_status})"


class AIModelQuotaOverride(models.Model):
    """
    Super Admin configurable RPM/RPD/TPM limits per Gemini model so the
    quota meter stays accurate across Free Tier changes or Paid Tier upgrades.
    """

    model_name = models.CharField(max_length=120, unique=True)
    rpm_limit = models.PositiveIntegerField(default=15)
    rpd_limit = models.PositiveIntegerField(default=1000)
    tpm_limit = models.PositiveIntegerField(default=250000)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["model_name"]
        verbose_name = "AI Model Quota Override"
        verbose_name_plural = "AI Model Quota Overrides"

    def __str__(self) -> str:
        return f"{self.model_name} (RPM={self.rpm_limit}, RPD={self.rpd_limit})"


class NotificationCategory(models.TextChoices):
    EXAM = "EXAM", "Exam"
    RESULT = "RESULT", "Result"
    TRACK = "TRACK", "Subject Track"
    REQUEST = "REQUEST", "Track Request"
    VALIDATION = "VALIDATION", "Question Validation"
    INTEGRITY = "INTEGRITY", "Proctoring Alert"
    ASSIGNMENT = "ASSIGNMENT", "Class Assignment"
    JOB = "JOB", "Background Job"
    PYQ = "PYQ", "PYQ Insights"
    SYSTEM = "SYSTEM", "System"


class Notification(TimestampedModel):
    """
    In-app notification for every role EXCEPT Super Admin.
    Supports smart auto-read when a user directly opens the related page/item
    and keeps read history for 30 days.
    """

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    category = models.CharField(
        max_length=24,
        choices=NotificationCategory.choices,
        default=NotificationCategory.SYSTEM,
        db_index=True,
    )
    event_type = models.CharField(
        max_length=80,
        db_index=True,
        help_text='Event key e.g. "tier_request.created", "attempt.submitted".',
    )
    title = models.CharField(max_length=160)
    message = models.TextField(blank=True, default="")
    action_url = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Frontend route navigated to on click (also used for auto-read matching).",
    )
    target_type = models.CharField(
        max_length=50,
        blank=True,
        default="",
        db_index=True,
        help_text='Entity key e.g. "tier_request", "attempt", "delivery", "question", "paper".',
    )
    target_id = models.CharField(
        max_length=64,
        blank=True,
        default="",
    )
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Notification"
        verbose_name_plural = "Notifications"
        indexes = [
            models.Index(
                fields=["recipient", "is_read", "-created_at"],
                name="notif_recip_read_created_idx",
            ),
            models.Index(
                fields=["recipient", "target_type", "target_id", "is_read"],
                name="notif_recip_target_read_idx",
            ),
        ]

    def __str__(self) -> str:
        state = "READ" if self.is_read else "UNREAD"
        return f"[{state}] {self.recipient_id} — {self.title}"

