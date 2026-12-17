"""
Automated Student Tier Progression Engine ("Friendly Challenge" & Protected Downgrade).

Evaluates a student's steady mastery whenever an Attempt enters `EVALUATED` status:
- Multi-signal: combines exam percentage, substantive marks check, optional peer curve
  calibration on hard papers, proctoring integrity check, EWMA rolling weighted average,
  and exam-tier alignment.
- Asymmetric rules:
  * Friendly Challenge Upgrade (+1 tier max per transition):
    - Requires 3 consecutive qualifying strong exams (>= 82%) OR
      4+ substantive exams since last change with rolling average >= 85% and latest >= 78%.
    - Blocks upgrade credit if proctoring warnings >= 3 or if the test belongs to an
      easier tier below the student's current tier.
  * Protected Step-Down (-1 tier max per transition, much slower):
    - First 3 consecutive low exams (< 40%) only raise an early teacher support flag
      (`tier_support_flag=True`) without dropping the student's tier.
    - Actual -1 step-down triggers only after 5 consecutive low exams (< 40%) AND
      rolling average < 42%, giving struggling students a slow, fair recovery window.
- Respects `user.tier_locked` so teachers can freeze progression anytime.
- Idempotent per Attempt via `attempt.progression_evaluated`.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional

from django.db import transaction
from django.utils import timezone

from attempts.models import Attempt, AttemptStatus
from core.audit import log_action
from users.models import TierChangeDirection, TierProgressionLog, User
from users.tiers import get_proficiency_label

# Default rules (can be overridden per school via school.config["tier_progression"])
DEFAULT_MIN_SUBSTANTIVE_MARKS = 10.0
DEFAULT_UPGRADE_THRESHOLD_PCT = 82.0
DEFAULT_UPGRADE_STREAK_REQUIRED = 3
DEFAULT_UPGRADE_ROLLING_AVG_MIN = 85.0
DEFAULT_UPGRADE_ROLLING_LATEST_MIN = 78.0
DEFAULT_UPGRADE_ROLLING_EXAMS_MIN = 4
DEFAULT_MAX_WARNINGS_FOR_UPGRADE = 2

DEFAULT_STEADY_THRESHOLD_PCT = 55.0
DEFAULT_DOWNGRADE_THRESHOLD_PCT = 40.0
DEFAULT_SUPPORT_FLAG_STREAK = 3
DEFAULT_DOWNGRADE_STREAK_REQUIRED = 5
DEFAULT_DOWNGRADE_ROLLING_AVG_MAX = 42.0

EWMA_WEIGHTS = (0.35, 0.25, 0.20, 0.12, 0.08)


@dataclass
class ProgressionPolicy:
    min_substantive_marks: float = DEFAULT_MIN_SUBSTANTIVE_MARKS
    upgrade_threshold_pct: float = DEFAULT_UPGRADE_THRESHOLD_PCT
    upgrade_streak_required: int = DEFAULT_UPGRADE_STREAK_REQUIRED
    upgrade_rolling_avg_min: float = DEFAULT_UPGRADE_ROLLING_AVG_MIN
    upgrade_rolling_latest_min: float = DEFAULT_UPGRADE_ROLLING_LATEST_MIN
    upgrade_rolling_exams_min: int = DEFAULT_UPGRADE_ROLLING_EXAMS_MIN
    max_warnings_for_upgrade: int = DEFAULT_MAX_WARNINGS_FOR_UPGRADE
    steady_threshold_pct: float = DEFAULT_STEADY_THRESHOLD_PCT
    downgrade_threshold_pct: float = DEFAULT_DOWNGRADE_THRESHOLD_PCT
    support_flag_streak: int = DEFAULT_SUPPORT_FLAG_STREAK
    downgrade_streak_required: int = DEFAULT_DOWNGRADE_STREAK_REQUIRED
    downgrade_rolling_avg_max: float = DEFAULT_DOWNGRADE_ROLLING_AVG_MAX

    @classmethod
    def for_student(cls, student: User) -> "ProgressionPolicy":
        school_cfg = getattr(getattr(student, "school", None), "config", None) or {}
        tp = school_cfg.get("tier_progression") or {}
        return cls(
            min_substantive_marks=float(tp.get("min_substantive_marks", DEFAULT_MIN_SUBSTANTIVE_MARKS)),
            upgrade_threshold_pct=float(tp.get("upgrade_threshold_pct", DEFAULT_UPGRADE_THRESHOLD_PCT)),
            upgrade_streak_required=int(tp.get("upgrade_streak_required", DEFAULT_UPGRADE_STREAK_REQUIRED)),
            upgrade_rolling_avg_min=float(tp.get("upgrade_rolling_avg_min", DEFAULT_UPGRADE_ROLLING_AVG_MIN)),
            upgrade_rolling_latest_min=float(tp.get("upgrade_rolling_latest_min", DEFAULT_UPGRADE_ROLLING_LATEST_MIN)),
            upgrade_rolling_exams_min=int(tp.get("upgrade_rolling_exams_min", DEFAULT_UPGRADE_ROLLING_EXAMS_MIN)),
            max_warnings_for_upgrade=int(tp.get("max_warnings_for_upgrade", DEFAULT_MAX_WARNINGS_FOR_UPGRADE)),
            steady_threshold_pct=float(tp.get("steady_threshold_pct", DEFAULT_STEADY_THRESHOLD_PCT)),
            downgrade_threshold_pct=float(tp.get("downgrade_threshold_pct", DEFAULT_DOWNGRADE_THRESHOLD_PCT)),
            support_flag_streak=int(tp.get("support_flag_streak", DEFAULT_SUPPORT_FLAG_STREAK)),
            downgrade_streak_required=int(tp.get("downgrade_streak_required", DEFAULT_DOWNGRADE_STREAK_REQUIRED)),
            downgrade_rolling_avg_max=float(tp.get("downgrade_rolling_avg_max", DEFAULT_DOWNGRADE_ROLLING_AVG_MAX)),
        )


def compute_rolling_weighted_average(
    student: User,
    *,
    min_marks: float = DEFAULT_MIN_SUBSTANTIVE_MARKS,
    max_attempts: int = 5,
) -> float:
    """
    Compute recency-weighted average percentage across the student's recent
    substantive evaluated attempts on the current tier (most recent carries highest weight).
    """
    limit = max(1, min(5, int(max_attempts or 5)))
    recent = list(
        Attempt.objects.filter(
            student=student,
            status=AttemptStatus.EVALUATED,
            max_score__gte=Decimal(str(min_marks)),
        )
        .exclude(score__isnull=True)
        .order_by("-submitted_at", "-id")[:limit]
    )
    if not recent:
        return 0.0

    weighted_sum = 0.0
    total_w = 0.0
    for idx, att in enumerate(recent):
        m_score = float(att.max_score or 0)
        if m_score <= 0:
            continue
        pct = min(100.0, max(0.0, (float(att.score or 0) / m_score) * 100.0))
        w = EWMA_WEIGHTS[idx] if idx < len(EWMA_WEIGHTS) else EWMA_WEIGHTS[-1]
        weighted_sum += pct * w
        total_w += w

    return round(weighted_sum / total_w, 2) if total_w > 0 else 0.0


def _compute_peer_calibrated_pct(attempt: Attempt, raw_pct: float) -> float:
    """
    Add a bounded (+5 pt) toughness adjustment when >= 3 peers took the same
    delivery and class average was low (< 55%), provided student clearly beat peers (+20 pts).
    Never lowers raw_pct.
    """
    peer_qs = Attempt.objects.filter(
        delivery_id=attempt.delivery_id,
        status=AttemptStatus.EVALUATED,
        max_score__gt=0,
    ).exclude(score__isnull=True)
    peer_pcts: List[float] = []
    for p in peer_qs.only("score", "max_score"):
        ms = float(p.max_score or 0)
        if ms > 0:
            peer_pcts.append((float(p.score or 0) / ms) * 100.0)
    if len(peer_pcts) < 3:
        return raw_pct
    peer_mean = sum(peer_pcts) / len(peer_pcts)
    if peer_mean < 55.0 and raw_pct >= peer_mean + 20.0 and raw_pct >= 75.0:
        return round(min(100.0, raw_pct + 5.0), 2)
    return raw_pct


def _base_outcome(
    *,
    status_code: str,
    from_tier: int,
    to_tier: int,
    streak_up: int,
    streak_needed_up: int,
    streak_down: int,
    downgrade_needed: int,
    support_flag: bool,
    rolling_average: float,
    exam_percentage: float,
    message: str,
    direction: Optional[str] = None,
) -> Dict[str, Any]:
    next_tier = min(10, to_tier + 1) if to_tier < 10 else None
    return {
        "status": status_code,
        "direction": direction,
        "from_tier": from_tier,
        "to_tier": to_tier,
        "from_label": get_proficiency_label(from_tier),
        "to_label": get_proficiency_label(to_tier),
        "next_tier": next_tier,
        "next_tier_label": get_proficiency_label(next_tier) if next_tier else None,
        "streak_up": streak_up,
        "streak_needed_up": streak_needed_up,
        "streak_down": streak_down,
        "downgrade_needed": downgrade_needed,
        "support_flag": support_flag,
        "rolling_average": rolling_average,
        "exam_percentage": exam_percentage,
        "message": message,
    }


@transaction.atomic
def evaluate_student_progression(attempt_or_id: Attempt | int) -> Optional[Dict[str, Any]]:
    """
    Evaluate automated tier progression after an Attempt finishes grading (`EVALUATED`).

    Safe to call multiple times: exits early if already evaluated (`progression_evaluated=True`)
    or if the attempt is not yet `EVALUATED`.
    """
    att_id = attempt_or_id.pk if isinstance(attempt_or_id, Attempt) else int(attempt_or_id)
    attempt = (
        Attempt.objects.select_for_update()
        .select_related("student", "student__school", "delivery", "delivery__paper_version")
        .filter(pk=att_id)
        .first()
    )
    if not attempt or attempt.status != AttemptStatus.EVALUATED or attempt.progression_evaluated:
        return getattr(attempt, "progression_outcome", None) or None

    student = User.objects.select_for_update().select_related("school").get(pk=attempt.student_id)
    current_tier = max(1, min(10, int(student.proficiency_tier or 1)))
    policy = ProgressionPolicy.for_student(student)

    max_score = float(attempt.max_score or 0)
    score = float(attempt.score or 0)
    raw_pct = round(min(100.0, max(0.0, (score / max_score) * 100.0)), 2) if max_score > 0 else 0.0

    attempt.progression_evaluated = True

    if student.tier_locked:
        rolling_avg = compute_rolling_weighted_average(
            student,
            min_marks=policy.min_substantive_marks,
            max_attempts=max(1, student.tier_exams_since_change),
        )
        outcome = _base_outcome(
            status_code="LOCKED",
            from_tier=current_tier,
            to_tier=current_tier,
            streak_up=student.tier_streak_up,
            streak_needed_up=policy.upgrade_streak_required,
            streak_down=student.tier_streak_down,
            downgrade_needed=policy.downgrade_streak_required,
            support_flag=student.tier_support_flag,
            rolling_average=rolling_avg,
            exam_percentage=raw_pct,
            message="Tier progression is currently paused by your teacher.",
        )
        attempt.progression_outcome = outcome
        attempt.save(update_fields=["progression_evaluated", "progression_outcome"])
        return outcome

    if max_score < policy.min_substantive_marks:
        rolling_avg = compute_rolling_weighted_average(
            student,
            min_marks=policy.min_substantive_marks,
            max_attempts=max(1, student.tier_exams_since_change),
        )
        outcome = _base_outcome(
            status_code="BELOW_MIN_MARKS",
            from_tier=current_tier,
            to_tier=current_tier,
            streak_up=student.tier_streak_up,
            streak_needed_up=policy.upgrade_streak_required,
            streak_down=student.tier_streak_down,
            downgrade_needed=policy.downgrade_streak_required,
            support_flag=student.tier_support_flag,
            rolling_average=rolling_avg,
            exam_percentage=raw_pct,
            message="Practice exercise recorded without impacting milestone streaks.",
        )
        attempt.progression_outcome = outcome
        attempt.save(update_fields=["progression_evaluated", "progression_outcome"])
        return outcome

    effective_pct = _compute_peer_calibrated_pct(attempt, raw_pct)
    version = attempt.delivery.paper_version
    exam_tier = getattr(version, "proficiency_tier", None)
    proctoring_ok = int(attempt.warning_count or 0) <= policy.max_warnings_for_upgrade
    tier_aligned_for_upgrade = exam_tier is None or int(exam_tier) >= current_tier

    student.tier_exams_since_change += 1
    rolling_avg = compute_rolling_weighted_average(
        student,
        min_marks=policy.min_substantive_marks,
        max_attempts=min(5, max(1, student.tier_exams_since_change)),
    )

    direction: Optional[str] = None
    new_tier = current_tier
    status_code = "STEADY"
    reason_msg = f"Completed exam with {raw_pct:.0f}% on {get_proficiency_label(current_tier)} track."

    # 1. Evaluate Upgrade Qualification
    qualifies_strong = (
        effective_pct >= policy.upgrade_threshold_pct
        and tier_aligned_for_upgrade
        and proctoring_ok
    )

    if qualifies_strong:
        student.tier_streak_up += 1
        student.tier_streak_down = 0
        student.tier_support_flag = False
    elif raw_pct >= policy.steady_threshold_pct or not proctoring_ok:
        # Solid middle performance OR integrity pause resets streaks safely without punishing
        student.tier_streak_up = 0
        if raw_pct >= policy.steady_threshold_pct:
            student.tier_streak_down = 0
            student.tier_support_flag = False
    elif raw_pct < policy.downgrade_threshold_pct:
        student.tier_streak_up = 0
        student.tier_streak_down += 1
        if student.tier_streak_down >= policy.support_flag_streak:
            student.tier_support_flag = True
    else:
        # 40%..54.9%: soft pause — breaks downgrade streak without raising support flag or earning upgrade
        student.tier_streak_up = 0
        student.tier_streak_down = 0
        student.tier_support_flag = False

    # 2. Check Friendly Challenge Upgrade Transition (+1 max)
    cooldown_passed = student.tier_exams_since_change >= policy.upgrade_streak_required
    rolling_upgrade_ok = (
        student.tier_exams_since_change >= policy.upgrade_rolling_exams_min
        and rolling_avg >= policy.upgrade_rolling_avg_min
        and raw_pct >= policy.upgrade_rolling_latest_min
        and tier_aligned_for_upgrade
        and proctoring_ok
    )
    if current_tier < 10 and cooldown_passed and (
        student.tier_streak_up >= policy.upgrade_streak_required or rolling_upgrade_ok
    ):
        new_tier = min(10, current_tier + 1)
        direction = TierChangeDirection.UP
        status_code = "UPGRADED"
        applied_streak = max(student.tier_streak_up, student.tier_exams_since_change)
        reason_msg = (
            f"Friendly Challenge Unlocked! {get_proficiency_label(current_tier)} -> "
            f"{get_proficiency_label(new_tier)} after steady mastery "
            f"({raw_pct:.0f}% latest, {rolling_avg:.0f}% rolling avg)."
        )
        student.proficiency_tier = new_tier
        student.tier_streak_up = 0
        student.tier_streak_down = 0
        student.tier_exams_since_change = 0
        student.tier_support_flag = False
        student.tier_last_changed_at = timezone.now()

        TierProgressionLog.objects.create(
            student=student,
            from_tier=current_tier,
            to_tier=new_tier,
            direction=TierChangeDirection.UP,
            reason=reason_msg,
            trigger_attempt=attempt,
            exam_percentage=Decimal(str(raw_pct)),
            rolling_average=Decimal(str(rolling_avg)),
            streak_count=applied_streak,
        )
        log_action(
            user=student,
            action="user.tier_progressed_up",
            target=student,
            metadata={
                "from_tier": current_tier,
                "to_tier": new_tier,
                "attempt_id": attempt.id,
                "exam_percentage": raw_pct,
                "rolling_average": rolling_avg,
                "streak": applied_streak,
            },
        )

    # 3. Check Protected Step-Down Transition (-1 max, slower & stricter)
    elif (
        current_tier > 1
        and student.tier_exams_since_change >= policy.downgrade_streak_required
        and student.tier_streak_down >= policy.downgrade_streak_required
        and rolling_avg < policy.downgrade_rolling_avg_max
    ):
        new_tier = max(1, current_tier - 1)
        direction = TierChangeDirection.DOWN
        status_code = "ADJUSTED_DOWN"
        applied_streak = student.tier_streak_down
        reason_msg = (
            f"Adjusted to {get_proficiency_label(new_tier)} practice track to rebuild core fluency "
            f"({applied_streak} consecutive exams below {policy.downgrade_threshold_pct:.0f}%, "
            f"{rolling_avg:.0f}% rolling avg)."
        )
        student.proficiency_tier = new_tier
        student.tier_streak_up = 0
        student.tier_streak_down = 0
        student.tier_exams_since_change = 0
        student.tier_support_flag = False
        student.tier_last_changed_at = timezone.now()

        TierProgressionLog.objects.create(
            student=student,
            from_tier=current_tier,
            to_tier=new_tier,
            direction=TierChangeDirection.DOWN,
            reason=reason_msg,
            trigger_attempt=attempt,
            exam_percentage=Decimal(str(raw_pct)),
            rolling_average=Decimal(str(rolling_avg)),
            streak_count=applied_streak,
        )
        log_action(
            user=student,
            action="user.tier_adjusted_down",
            target=student,
            metadata={
                "from_tier": current_tier,
                "to_tier": new_tier,
                "attempt_id": attempt.id,
                "exam_percentage": raw_pct,
                "rolling_average": rolling_avg,
                "streak": applied_streak,
            },
        )
    else:
        # Helpful progress message without exposing numeric tiers
        if student.tier_streak_up > 0 and current_tier < 10:
            remaining = max(1, policy.upgrade_streak_required - student.tier_streak_up)
            next_lbl = get_proficiency_label(current_tier + 1)
            status_code = "STREAK_BUILDING"
            reason_msg = (
                f"Challenge Streak: {student.tier_streak_up} of {policy.upgrade_streak_required} "
                f"strong exams complete ({remaining} more to unlock {next_lbl})!"
            )
        elif student.tier_support_flag:
            status_code = "SUPPORT_BUFFER"
            reason_msg = (
                f"Keep building fundamentals on {get_proficiency_label(current_tier)} "
                "— guided review recommended."
            )
        elif not proctoring_ok:
            status_code = "PROCTORING_HOLD"
            reason_msg = "Attempt excluded from milestone streak due to proctoring warnings."

    student.save(
        update_fields=[
            "proficiency_tier",
            "tier_streak_up",
            "tier_streak_down",
            "tier_exams_since_change",
            "tier_support_flag",
            "tier_last_changed_at",
        ]
    )

    outcome = _base_outcome(
        status_code=status_code,
        from_tier=current_tier,
        to_tier=new_tier,
        streak_up=student.tier_streak_up,
        streak_needed_up=policy.upgrade_streak_required,
        streak_down=student.tier_streak_down,
        downgrade_needed=policy.downgrade_streak_required,
        support_flag=student.tier_support_flag,
        rolling_average=rolling_avg,
        exam_percentage=raw_pct,
        message=reason_msg,
        direction=direction,
    )
    attempt.progression_outcome = outcome
    attempt.save(update_fields=["progression_evaluated", "progression_outcome"])
    return outcome


@transaction.atomic
def record_manual_tier_change(
    *,
    student: User,
    new_tier: int,
    changed_by: Optional[User] = None,
    reason: str = "",
) -> Optional[TierProgressionLog]:
    """
    Record an explicit teacher/admin tier change and reset automated cooldown streaks
    so automation does not immediately undo the teacher's placement.
    """
    old_tier = max(1, min(10, int(student.proficiency_tier or 1)))
    target_tier = max(1, min(10, int(new_tier)))
    if old_tier == target_tier:
        return None

    student.proficiency_tier = target_tier
    student.tier_streak_up = 0
    student.tier_streak_down = 0
    student.tier_exams_since_change = 0
    student.tier_support_flag = False
    student.tier_last_changed_at = timezone.now()
    student.save(
        update_fields=[
            "proficiency_tier",
            "tier_streak_up",
            "tier_streak_down",
            "tier_exams_since_change",
            "tier_support_flag",
            "tier_last_changed_at",
        ]
    )

    msg = reason.strip() or (
        f"Updated by instructor from {get_proficiency_label(old_tier)} "
        f"to {get_proficiency_label(target_tier)}."
    )
    return TierProgressionLog.objects.create(
        student=student,
        from_tier=old_tier,
        to_tier=target_tier,
        direction=TierChangeDirection.TEACHER_MANUAL,
        reason=msg,
        changed_by=changed_by,
        rolling_average=Decimal(str(compute_rolling_weighted_average(student))),
        streak_count=0,
    )
