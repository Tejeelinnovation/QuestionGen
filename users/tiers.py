"""
Canonical 10-tier student proficiency ladder.

Internal numeric tiers (1..10) drive difficulty calibration during paper
generation and class assignment, while student-facing UI renders only the
motivating non-numeric labels (without showing "Level" or raw numbers).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

DEFAULT_PROFICIENCY_TIER = 1

# Ordered 1 (foundational) -> 10 (highest mastery)
PROFICIENCY_TIERS: Tuple[Tuple[int, str, str], ...] = (
    (1, "Starter", "Builds foundational concepts with guided practice."),
    (2, "Explorer", "Practices core ideas with straightforward recall."),
    (3, "Learner", "Reinforces fundamentals through simple applications."),
    (4, "Steady", "Applies core concepts across standard exercises."),
    (5, "Focused", "Handles mixed problem patterns with growing confidence."),
    (6, "Capable", "Connects multi-concept steps and moderate reasoning."),
    (7, "Skilled", "Solves analytical questions independently."),
    (8, "Bright", "Tackles complex reasoning and conceptual twists."),
    (9, "Scholar", "Excels at multi-step synthesis and rigorous logic."),
    (10, "Excellent", "Masters challenge-grade synthesis and edge cases."),
)

TIER_LABELS: Dict[int, str] = {num: label for num, label, _ in PROFICIENCY_TIERS}
TIER_DESCRIPTIONS: Dict[int, str] = {num: desc for num, _, desc in PROFICIENCY_TIERS}
_LABEL_TO_TIER: Dict[str, int] = {label.lower(): num for num, label, _ in PROFICIENCY_TIERS}


def get_proficiency_label(tier: Optional[int]) -> str:
    """Return the friendly non-numeric label for tier 1..10 (defaulting to Starter)."""
    try:
        idx = int(tier) if tier is not None else DEFAULT_PROFICIENCY_TIER
    except (TypeError, ValueError):
        idx = DEFAULT_PROFICIENCY_TIER
    return TIER_LABELS.get(idx, TIER_LABELS[DEFAULT_PROFICIENCY_TIER])


def parse_proficiency_tier(raw: Any) -> Optional[int]:
    """
    Parse a numeric tier (1..10) or friendly tier name ('Starter'..'Excellent').
    Returns None if the input cannot be mapped cleanly to 1..10.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = int(raw)
        return val if 1 <= val <= 10 and val == raw else None
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit():
        val = int(text)
        return val if 1 <= val <= 10 else None
    lower = text.lower()
    if lower in _LABEL_TO_TIER:
        return _LABEL_TO_TIER[lower]
    return None


def list_proficiency_tiers() -> List[Dict[str, Any]]:
    """Return ordered metadata dicts for all 10 proficiency tiers."""
    return [
        {"tier": num, "label": label, "description": desc}
        for num, label, desc in PROFICIENCY_TIERS
    ]
