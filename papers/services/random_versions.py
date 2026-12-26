"""
Random Versions Service — Mode 2 (Untiered Multi-Version Distribution).

Allows teachers to either:
  1. Generate N shuffled versions from a base paper (0 extra LLM calls; shuffles
     question order within each section and MCQ options while preserving exact
     correct_answer mappings).
  2. Randomly and evenly distribute N finalized versions across all students in
     a class/roster, grouped under one shared `batch_id` UUID so they open cleanly
     inside the unified Results Hub.
"""

from __future__ import annotations

import copy
import random
import uuid
from typing import Any, Dict, List, Optional

from django.db import transaction

from papers.models import (
    Delivery,
    DeliveryMode,
    DeliveryStatus,
    Paper,
    PaperVersion,
    VersionStatus,
)
from papers.services.tiered_delivery import resolve_scoped_students


def random_version_label(index_1based: int) -> str:
    """Friendly version label: Set A .. Set Z, then Set 27+."""
    if 1 <= index_1based <= 26:
        return f"Set {chr(64 + index_1based)}"
    return f"Set {index_1based}"


def _shuffle_question_snapshot(snapshot: List[Dict[str, Any]], rng: random.Random, *, shuffle_options: bool = True) -> List[Dict[str, Any]]:
    """
    Shuffle question order (preserving section grouping if present) and optionally
    shuffle MCQ option keys while strictly remapping `correct_answer`.
    """
    items = copy.deepcopy(snapshot or [])

    # Preserve order of sections while shuffling questions within each section
    section_order: List[str] = []
    by_section: Dict[str, List[Dict[str, Any]]] = {}
    for q in items:
        sec = str(q.get("section") or q.get("question_type") or "GENERAL")
        if sec not in by_section:
            section_order.append(sec)
            by_section[sec] = []
        by_section[sec].append(q)

    shuffled_all: List[Dict[str, Any]] = []
    for sec in section_order:
        group = by_section[sec]
        rng.shuffle(group)
        for q in group:
            if shuffle_options and str(q.get("question_type", "")).upper() in ("MCQ", "MSQ"):
                opts = q.get("options")
                if isinstance(opts, dict) and len(opts) >= 2:
                    keys = list(opts.keys())
                    values = list(opts.values())
                    # Map old key -> value text so we can locate new key cleanly
                    old_correct_raw = str(q.get("correct_answer") or "").strip()
                    old_correct_keys = [k.strip().upper() for k in old_correct_raw.replace(";", ",").split(",") if k.strip()]

                    pairs = list(zip(keys, values))
                    rng.shuffle(pairs)

                    new_opts = {}
                    old_to_new: Dict[str, str] = {}
                    for new_key, (old_key, val_text) in zip(keys, pairs):
                        new_opts[new_key] = val_text
                        old_to_new[old_key.upper()] = new_key

                    q["options"] = new_opts
                    if old_correct_keys and all(k in old_to_new for k in old_correct_keys):
                        mapped = [old_to_new[k] for k in old_correct_keys]
                        q["correct_answer"] = mapped[0] if len(mapped) == 1 else ", ".join(sorted(mapped))
            shuffled_all.append(q)

    return shuffled_all


def create_shuffled_versions(
    *,
    paper: Paper,
    source_version: PaperVersion,
    count: int,
    shuffle_options: bool = True,
    auto_finalize: bool = True,
    seed: Optional[int] = None,
) -> List[PaperVersion]:
    """
    Create `count` total shuffled variants from `source_version` (zero LLM calls).
    Returns the list of created/reused PaperVersions labeled 'Set A', 'Set B', ...
    """
    safe_count = max(1, min(26, int(count)))
    if safe_count == 1:
        if auto_finalize and source_version.status != VersionStatus.FINALIZED:
            source_version.status = VersionStatus.FINALIZED
            source_version.save(update_fields=["status", "updated_at"])
        return [source_version]

    existing_labels = set(paper.versions.values_list("version_label", flat=True))
    rng = random.Random(seed)
    created: List[PaperVersion] = []

    with transaction.atomic():
        next_idx = 1
        while len(created) < safe_count:
            label = random_version_label(next_idx)
            next_idx += 1
            if label in existing_labels:
                continue
            existing_labels.add(label)

            # First shuffled version can keep order or shuffle cleanly; shuffle all for anti-cheating fairness
            shuffled_qs = _shuffle_question_snapshot(
                source_version.question_snapshot,
                rng,
                shuffle_options=shuffle_options,
            )
            ver = PaperVersion.objects.create(
                paper=paper,
                version_label=label,
                proficiency_tier=None,
                variant_index=len(created) + 1,
                total_marks=source_version.total_marks,
                question_snapshot=shuffled_qs,
                constraints_used=dict(source_version.constraints_used or {}, random_version_mode="shuffle"),
                status=VersionStatus.FINALIZED if auto_finalize else VersionStatus.DRAFT,
            )
            created.append(ver)

    return created


def create_paraphrased_random_versions(
    *,
    paper: Paper,
    source_version: PaperVersion,
    count: int,
    auto_finalize: bool = True,
    shuffle_options: bool = True,
    seed: Optional[int] = None,
) -> tuple[List[PaperVersion], bool]:
    """
    Create `count` distinct untiered paraphrased versions reusing the existing
    ParaphraseAndInversionService + VariantPaperBuilder.
    Falls back cleanly to shuffled versions if the AI paraphraser fails so
    teachers are never blocked; returns (versions, used_fallback).
    """
    safe_count = max(1, min(26, int(count)))
    if safe_count == 1:
        if auto_finalize and source_version.status != VersionStatus.FINALIZED:
            source_version.status = VersionStatus.FINALIZED
            source_version.save(update_fields=["status", "updated_at"])
        return [source_version], False

    master_qs = copy.deepcopy(source_version.question_snapshot or [])
    used_fallback = False
    bundles: List[Dict[str, Any]] = []

    try:
        from generation.services.tier_variant_engine import (
            ParaphraseAndInversionService,
            VariantPaperBuilder,
        )

        variants_per_q = ParaphraseAndInversionService.recommended_variants_per_question(
            safe_count, is_sibling=False
        )
        variants_map = ParaphraseAndInversionService.generate_question_variants_map(
            master_qs,
            variants_per_question=variants_per_q,
            paced_delay_sec=0.8,
        )
        bundles = VariantPaperBuilder.build_paper_variants(
            master_qs,
            variant_count=safe_count,
            variants_map=variants_map,
            proficiency_tier=None,
        )
    except Exception:
        used_fallback = True
        return (
            create_shuffled_versions(
                paper=paper,
                source_version=source_version,
                count=safe_count,
                shuffle_options=shuffle_options,
                auto_finalize=auto_finalize,
                seed=seed,
            ),
            True,
        )

    if not bundles:
        return (
            create_shuffled_versions(
                paper=paper,
                source_version=source_version,
                count=safe_count,
                shuffle_options=shuffle_options,
                auto_finalize=auto_finalize,
                seed=seed,
            ),
            True,
        )

    existing_labels = set(paper.versions.values_list("version_label", flat=True))
    rng = random.Random(seed)
    created: List[PaperVersion] = []

    with transaction.atomic():
        next_idx = 1
        for bundle in bundles[:safe_count]:
            while True:
                label = random_version_label(next_idx)
                next_idx += 1
                if label not in existing_labels:
                    existing_labels.add(label)
                    break

            qs = bundle.get("questions") or master_qs
            if shuffle_options:
                qs = _shuffle_question_snapshot(qs, rng, shuffle_options=True)

            ver = PaperVersion.objects.create(
                paper=paper,
                version_label=label,
                proficiency_tier=None,
                variant_index=len(created) + 1,
                total_marks=source_version.total_marks,
                question_snapshot=qs,
                constraints_used=dict(source_version.constraints_used or {}, random_version_mode="paraphrased"),
                status=VersionStatus.FINALIZED if auto_finalize else VersionStatus.DRAFT,
            )
            created.append(ver)

    return created, used_fallback


def execute_random_versions_delivery(
    *,
    paper: Paper,
    user: Any,
    versions: List[PaperVersion],
    class_section: Any = None,
    student_ids: Optional[List[int]] = None,
    mode: str = DeliveryMode.ONLINE,
    available_from=None,
    available_until=None,
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Randomly shuffle students and distribute `versions` evenly round-robin across
    the class, grouping all created Deliveries under one shared `batch_id` UUID.
    """
    finalized = [v for v in versions if v.status == VersionStatus.FINALIZED]
    if not finalized:
        raise ValueError("At least one finalized paper version is required for delivery.")

    students = resolve_scoped_students(user=user, class_section=class_section, student_ids=student_ids)
    if not students:
        raise ValueError("No eligible students found in the selected class or roster.")

    rng = random.Random(seed)
    shuffled_students = list(students)
    rng.shuffle(shuffled_students)

    buckets: Dict[int, List[Any]] = {v.id: [] for v in finalized}
    for idx, st in enumerate(shuffled_students):
        target_v = finalized[idx % len(finalized)]
        buckets[target_v.id].append(st)

    batch_id = uuid.uuid4()
    created_deliveries: List[Dict[str, Any]] = []

    with transaction.atomic():
        for v in finalized:
            group = buckets[v.id]
            if mode == DeliveryMode.ONLINE and not group:
                continue
            delivery = Delivery.objects.create(
                paper_version=v,
                mode=mode,
                status=DeliveryStatus.ACTIVE,
                created_by=user,
                target_class=class_section,
                batch_id=batch_id,
                available_from=available_from,
                available_until=available_until,
            )
            if group:
                delivery.assigned_students.set(group)
            created_deliveries.append(
                {
                    "delivery_id": delivery.id,
                    "version_id": v.id,
                    "version_label": v.version_label,
                    "assigned_count": len(group),
                }
            )

    return {
        "batch_id": str(batch_id),
        "paper_id": paper.id,
        "paper_title": paper.title,
        "total_students_assigned": len(shuffled_students),
        "version_count": len(created_deliveries),
        "deliveries": created_deliveries,
    }
