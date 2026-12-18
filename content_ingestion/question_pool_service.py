"""
Global Format-Aware & Multi-Set PDF Question Pool Service (Phase 3).

Provides cross-tenant (school-agnostic, silent) caching and incremental
assembly of generated questions per `CanonicalPdfDocument`:
1. Format-Aware Match & Deficit Splitting:
   - 10 MCQ cached & 5 MCQ requested -> returns 5 cached MCQs (0 LLM calls).
   - 5 MCQ cached & 10 MCQ requested -> reuses 5 cached MCQs, calls LLM for
     only the 5 missing MCQs (avoiding duplicates), stores the new 5, returns 10.
   - 10 SHORT_ANSWER cached & 10 LONG_ANSWER requested -> 0 mismatched reuse,
     generates 10 LONG_ANSWER from extracted PDF text and caches them too.
2. Multi-Set Incremental Reuse:
   - 3 sets cached & 6 sets requested -> reuses Sets 1..3 from `PdfQuestionPoolItem`,
     generates only Sets 4..6, stores Sets 4..6 linked via `parent_pool_item`,
     and returns all 6 sets.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import random
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from django.db import IntegrityError

from .models import CanonicalPdfDocument, PdfQuestionPoolItem

logger = logging.getLogger(__name__)

_SAFE_QUESTION_FIELDS = (
    "question_text",
    "question_type",
    "marks",
    "difficulty",
    "learner_level",
    "options",
    "correct_answer",
    "explanation",
    "source_reference",
    "diagram",
    "topic_name",
    "chapter_title",
    "subject",
    "question_type_display",
    "difficulty_display",
    "learner_level_display",
    "variant_mode",
    "inversion_applied",
)


def resolve_canonical_pdf_for_paper(paper: Any) -> Optional[CanonicalPdfDocument]:
    """Locate the shared `CanonicalPdfDocument` linked to a PDF-mode `Paper`."""
    specs = getattr(paper, "specifications", None) or {}
    if not isinstance(specs, dict):
        return None

    canonical_id = specs.get("canonical_pdf_id")
    if canonical_id:
        doc = CanonicalPdfDocument.objects.filter(pk=canonical_id).first()
        if doc:
            return doc

    file_sha = str(specs.get("file_sha256") or "").strip()
    if file_sha:
        return CanonicalPdfDocument.objects.filter(file_sha256=file_sha).first()

    return None


def _normalize_text(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip().lower())


def compute_question_hash(
    q_dict: Dict[str, Any],
    *,
    set_group_index: int = 1,
    parent_pool_item_id: Optional[int] = None,
) -> str:
    """
    Deterministic SHA-256 fingerprint for deduplicating questions inside a
    `CanonicalPdfDocument`. Set >= 2 variants scope by `(set_group_index, parent_id)`
    so distinct sets never collide even if deterministic fallback phrasing repeats.
    """
    q_type = str(q_dict.get("question_type") or "SHORT_ANSWER").strip().upper()
    marks = round(float(q_dict.get("marks") or 1.0), 2)
    diff = str(q_dict.get("difficulty") or "MEDIUM").strip().upper()
    stem = _normalize_text(q_dict.get("question_text"))
    ans = _normalize_text(q_dict.get("correct_answer"))
    opts = q_dict.get("options")
    opts_part = ""
    if isinstance(opts, dict):
        opts_part = "|".join(f"{k}:{_normalize_text(v)}" for k, v in sorted(opts.items()))

    payload = f"{q_type}|{marks}|{diff}|{stem}|{opts_part}|{ans}"
    if int(set_group_index) > 1:
        payload += f"|set:{int(set_group_index)}|parent:{parent_pool_item_id or 0}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def sanitize_pool_question_payload(
    q_dict: Dict[str, Any],
    *,
    display_index: Optional[int] = None,
    difficulty_default: str = "MEDIUM",
    learner_level_default: str = "INTERMEDIATE",
) -> Dict[str, Any]:
    """
    Return a clean question dict stripped of any donor paper/school/user info.
    """
    clean: Dict[str, Any] = {}
    for key in _SAFE_QUESTION_FIELDS:
        if key in q_dict:
            clean[key] = copy.deepcopy(q_dict[key])

    clean["question_text"] = str(clean.get("question_text") or "").strip()
    clean["question_type"] = str(clean.get("question_type") or "SHORT_ANSWER").strip().upper()
    clean["marks"] = float(clean.get("marks") or 1.0)
    clean["difficulty"] = str(clean.get("difficulty") or difficulty_default).strip().upper()
    clean["learner_level"] = str(clean.get("learner_level") or learner_level_default).strip().upper()
    clean["correct_answer"] = str(clean.get("correct_answer") or "")
    clean["explanation"] = str(clean.get("explanation") or "")
    clean["source_reference"] = str(clean.get("source_reference") or "")
    clean["question_type_display"] = clean.get("question_type_display") or clean["question_type"]
    clean["difficulty_display"] = clean.get("difficulty_display") or clean["difficulty"]
    clean["learner_level_display"] = clean.get("learner_level_display") or clean["learner_level"]

    if display_index is not None:
        clean["id"] = int(display_index)
        clean["question_id"] = int(display_index)
    return clean


def _allocate_counts_by_percentage(total: int, dist: Dict[str, Any]) -> List[Tuple[str, int]]:
    """Split `total` across keys using largest-remainder allocation."""
    active: List[Tuple[str, float]] = []
    for k, v in (dist or {}).items():
        try:
            weight = float(v or 0)
        except (TypeError, ValueError):
            weight = 0.0
        if weight > 0:
            active.append((str(k).strip().upper(), weight))
    if not active or total <= 0:
        return []

    weight_sum = sum(w for _, w in active)
    if weight_sum <= 0:
        return []

    raw = [(k, (w / weight_sum) * total) for k, w in active]
    floored = [(k, int(val)) for k, val in raw]
    remainder = total - sum(c for _, c in floored)
    order = sorted(range(len(raw)), key=lambda i: raw[i][1] - floored[i][1], reverse=True)
    for idx in order[:remainder]:
        k, c = floored[idx]
        floored[idx] = (k, c + 1)
    return [(k, c) for k, c in floored if c > 0]


def parse_requested_buckets(
    constraints: Dict[str, Any],
    *,
    default_qty: int = 5,
) -> List[Dict[str, Any]]:
    """
    Convert request constraints (`mark_distribution` or flat `question_type`/`quantity`)
    into normalized format buckets for matching `PdfQuestionPoolItem`.
    """
    diff_default = str(constraints.get("difficulty") or "MEDIUM").strip().upper()
    level_default = str(constraints.get("learner_level") or "INTERMEDIATE").strip().upper()
    diff_dist = constraints.get("difficulty_distribution") or {}
    mark_dist = constraints.get("mark_distribution") or []

    base_buckets: List[Dict[str, Any]] = []
    if mark_dist:
        for tier in mark_dist:
            cnt = int(tier.get("count") or 0)
            if cnt <= 0:
                continue
            raw_types = tier.get("question_types") or [tier.get("question_type") or "ANY"]
            if isinstance(raw_types, str):
                raw_types = [raw_types]
            q_types = [str(t or "ANY").strip().upper() for t in raw_types if t]
            if not q_types:
                q_types = ["ANY"]
            tier_marks = float(tier["marks"]) if tier.get("marks") is not None else None
            tier_diff = str(tier.get("difficulty") or diff_default).strip().upper()
            base_buckets.append(
                {
                    "question_types": q_types,
                    "marks": tier_marks,
                    "difficulty": tier_diff,
                    "learner_level": level_default,
                    "count": cnt,
                }
            )
    else:
        qty = int(
            constraints.get("total_question_count")
            or constraints.get("quantity")
            or default_qty
            or 5
        )
        raw_qt = str(constraints.get("question_type") or "ANY").strip().upper()
        req_marks = (
            float(constraints["marks_per_question"])
            if constraints.get("marks_per_question") is not None
            else None
        )
        base_buckets.append(
            {
                "question_types": [raw_qt or "ANY"],
                "marks": req_marks,
                "difficulty": diff_default,
                "learner_level": level_default,
                "count": max(1, qty),
            }
        )

    # Expand across difficulty_distribution if multiple difficulty levels specified
    expanded: List[Dict[str, Any]] = []
    for b in base_buckets:
        alloc = _allocate_counts_by_percentage(b["count"], diff_dist)
        if len(alloc) > 1:
            for d_key, sub_cnt in alloc:
                expanded.append({**b, "difficulty": d_key, "count": sub_cnt})
        elif len(alloc) == 1:
            expanded.append({**b, "difficulty": alloc[0][0]})
        else:
            expanded.append(b)
    return expanded


def _item_matches_bucket(
    item: PdfQuestionPoolItem,
    bucket: Dict[str, Any],
    *,
    allowed_figure_ids: Optional[set] = None,
) -> bool:
    q_types = [t.upper() for t in (bucket.get("question_types") or ["ANY"])]
    if "ANY" not in q_types and item.question_type.upper() not in q_types:
        return False

    req_marks = bucket.get("marks")
    if req_marks is not None and abs(float(item.marks) - float(req_marks)) >= 0.01:
        return False

    req_diff = str(bucket.get("difficulty") or "").strip().upper()
    if req_diff and req_diff != "ANY" and item.difficulty.upper() != req_diff:
        return False

    # Do not reuse a diagram-bound cached question unless that exact diagram is selected by the current teacher
    if allowed_figure_ids is not None:
        q_diag = (item.question_data or {}).get("diagram")
        if isinstance(q_diag, dict) and q_diag.get("figure_id"):
            if str(q_diag.get("figure_id")) not in allowed_figure_ids:
                return False

    return True


def store_master_questions_to_pool(
    *,
    canonical_pdf: CanonicalPdfDocument,
    questions: List[Dict[str, Any]],
    difficulty_default: str = "MEDIUM",
    learner_level_default: str = "INTERMEDIATE",
) -> List[PdfQuestionPoolItem]:
    """
    Persist generated or formatted master questions (`set_group_index=1`) into
    `PdfQuestionPoolItem` idempotently, returning the ordered list of pool rows.
    """
    if not canonical_pdf or not questions:
        return []

    hashes: List[str] = []
    normalized_items: List[Tuple[str, Dict[str, Any]]] = []
    for q in questions:
        clean_q = sanitize_pool_question_payload(
            q,
            difficulty_default=difficulty_default,
            learner_level_default=learner_level_default,
        )
        if not clean_q["question_text"]:
            continue
        q_hash = compute_question_hash(clean_q, set_group_index=1)
        hashes.append(q_hash)
        normalized_items.append((q_hash, clean_q))

    if not normalized_items:
        return []

    existing_map: Dict[str, PdfQuestionPoolItem] = {
        row.question_hash: row
        for row in PdfQuestionPoolItem.objects.filter(
            canonical_pdf=canonical_pdf,
            question_hash__in=hashes,
        )
    }

    to_create: List[PdfQuestionPoolItem] = []
    pending_hashes = set()
    for q_hash, clean_q in normalized_items:
        if q_hash in existing_map or q_hash in pending_hashes:
            continue
        pending_hashes.add(q_hash)
        to_create.append(
            PdfQuestionPoolItem(
                canonical_pdf=canonical_pdf,
                question_hash=q_hash,
                question_type=clean_q["question_type"][:40],
                difficulty=clean_q["difficulty"][:20],
                learner_level=clean_q["learner_level"][:20],
                marks=float(clean_q["marks"]),
                set_group_index=1,
                parent_pool_item=None,
                question_data=clean_q,
            )
        )

    if to_create:
        PdfQuestionPoolItem.objects.bulk_create(to_create, ignore_conflicts=True)
        existing_map = {
            row.question_hash: row
            for row in PdfQuestionPoolItem.objects.filter(
                canonical_pdf=canonical_pdf,
                question_hash__in=hashes,
            )
        }

    return [existing_map[q_hash] for q_hash, _ in normalized_items if q_hash in existing_map]


def _build_deficit_constraints(
    *,
    base_constraints: Dict[str, Any],
    deficit_buckets: List[Dict[str, Any]],
    reused_questions: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Build narrow constraints asking the LLM ONLY for the missing questions."""
    deficit_total = sum(int(b["count"]) for b in deficit_buckets)
    dc = copy.deepcopy(base_constraints)
    dc["quantity"] = deficit_total
    dc["total_question_count"] = deficit_total

    # Pass reused questions as already-covered so LLM produces brand-new non-duplicate ones
    prev = list(dc.get("previously_generated") or [])
    for rq in reused_questions:
        prev.append(
            f"[{rq.get('marks', 1)}m {rq.get('question_type', 'Q')}]: "
            f"{str(rq.get('question_text') or '')[:110].strip()}"
        )
    dc["previously_generated"] = prev

    used_mark_dist = bool(base_constraints.get("mark_distribution"))
    diffs = {b["difficulty"] for b in deficit_buckets if b.get("difficulty")}
    if len(diffs) == 1:
        dc["difficulty"] = next(iter(diffs))

    if used_mark_dist or len(deficit_buckets) > 1:
        md: List[Dict[str, Any]] = []
        missing_marks_sum = 0.0
        for b in deficit_buckets:
            m_val = (
                float(b["marks"])
                if b.get("marks") is not None
                else float(base_constraints.get("marks_per_question") or 2.0)
            )
            missing_marks_sum += m_val * int(b["count"])
            md.append(
                {
                    "marks": m_val,
                    "count": int(b["count"]),
                    "question_types": b["question_types"],
                }
            )
        dc["mark_distribution"] = md
        dc["total_marks"] = int(round(missing_marks_sum)) if missing_marks_sum > 0 else None
        if len(md) == 1 and len(md[0].get("question_types") or []) == 1:
            dc["question_type"] = md[0]["question_types"][0]
    else:
        b0 = deficit_buckets[0]
        dc.pop("mark_distribution", None)
        q_types = b0.get("question_types") or ["ANY"]
        dc["question_type"] = q_types[0] if len(q_types) == 1 else "ANY"
        if b0.get("marks") is not None:
            dc["marks_per_question"] = float(b0["marks"])
            dc["total_marks"] = int(round(float(b0["marks"]) * deficit_total))
        elif dc.get("total_marks") and (reused_questions or deficit_total):
            total_requested = len(reused_questions) + deficit_total
            if total_requested > 0:
                per_q_est = float(dc["total_marks"]) / total_requested
                dc["total_marks"] = max(1, int(round(per_q_est * deficit_total)))

    return dc


def resolve_questions_with_pool(
    *,
    canonical_pdf: Optional[CanonicalPdfDocument],
    constraints: Dict[str, Any],
    llm_generator_fn: Callable[[Dict[str, Any]], List[Dict[str, Any]]],
    default_qty: int = 5,
    paper: Any = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Resolve requested master questions against `PdfQuestionPoolItem` (`set_group_index=1`):
    - Reuses as many matching cached questions as fit each requested format bucket.
    - Generates ONLY missing/unmatched questions via `llm_generator_fn`.
    - Saves newly generated questions into `PdfQuestionPoolItem`.
    """
    if canonical_pdf is None:
        fresh = llm_generator_fn(constraints)
        return fresh, {"reused_count": 0, "generated_count": len(fresh)}

    buckets = parse_requested_buckets(constraints, default_qty=default_qty)
    pool_candidates = list(
        PdfQuestionPoolItem.objects.filter(
            canonical_pdf=canonical_pdf,
            set_group_index=1,
        ).order_by("id")
    )

    used_pool_ids = set()
    bucket_reused: List[List[Dict[str, Any]]] = [[] for _ in buckets]
    deficit_buckets: List[Dict[str, Any]] = []
    deficit_bucket_indices: List[int] = []

    paper_title = getattr(paper, "title", "") or ""
    pdf_filename = ((getattr(paper, "specifications", None) or {}).get("pdf_filename") or "") if paper else ""
    allowed_fig_ids = {
        str(d.get("figure_id"))
        for d in (constraints.get("attached_figures") or [])
        if isinstance(d, dict) and d.get("figure_id")
    }

    for b_idx, bucket in enumerate(buckets):
        need = int(bucket["count"])
        req_level = str(bucket.get("learner_level") or "INTERMEDIATE").upper()
        matching = [
            item
            for item in pool_candidates
            if item.id not in used_pool_ids
            and _item_matches_bucket(item, bucket, allowed_figure_ids=allowed_fig_ids)
        ]
        # Prefer exact learner_level match first, then compatible levels
        matching.sort(key=lambda it: (0 if it.learner_level.upper() == req_level else 1, it.id))

        taken = matching[:need]
        for item in taken:
            used_pool_ids.add(item.id)
            q_copy = sanitize_pool_question_payload(
                item.question_data,
                difficulty_default=bucket["difficulty"],
                learner_level_default=req_level,
            )
            if paper_title and not q_copy.get("topic_name"):
                q_copy["topic_name"] = paper_title
            if pdf_filename and not q_copy.get("chapter_title"):
                q_copy["chapter_title"] = pdf_filename
            bucket_reused[b_idx].append(q_copy)

        missing_cnt = need - len(taken)
        if missing_cnt > 0:
            deficit_buckets.append({**bucket, "count": missing_cnt})
            deficit_bucket_indices.append(b_idx)

    all_reused = [q for sub in bucket_reused for q in sub]
    total_reused = len(all_reused)

    # Full cache hit -> 0 LLM calls
    if not deficit_buckets:
        final_list = []
        for idx, q in enumerate(all_reused, start=1):
            q_out = copy.deepcopy(q)
            q_out["id"] = idx
            q_out["question_id"] = idx
            final_list.append(q_out)
        return final_list, {"reused_count": total_reused, "generated_count": 0}

    # Generate ONLY the deficit
    deficit_constraints = _build_deficit_constraints(
        base_constraints=constraints,
        deficit_buckets=deficit_buckets,
        reused_questions=all_reused,
    )
    generated_raw = llm_generator_fn(deficit_constraints) or []

    # Cache newly generated master questions globally
    store_master_questions_to_pool(
        canonical_pdf=canonical_pdf,
        questions=generated_raw,
        difficulty_default=str(constraints.get("difficulty") or "MEDIUM"),
        learner_level_default=str(constraints.get("learner_level") or "INTERMEDIATE"),
    )

    # Assign newly generated items back into each deficit bucket cleanly (preserving rubric shape)
    remaining_new = [sanitize_pool_question_payload(q) for q in generated_raw]
    bucket_generated: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(buckets))}
    for d_bucket, orig_idx in zip(deficit_buckets, deficit_bucket_indices):
        want = int(d_bucket["count"])
        q_types = [t.upper() for t in d_bucket["question_types"]]
        req_marks = d_bucket.get("marks")
        matched_indices: List[int] = []
        for idx_new, cand in enumerate(remaining_new):
            if len(matched_indices) >= want:
                break
            type_ok = ("ANY" in q_types) or (cand["question_type"].upper() in q_types)
            marks_ok = (req_marks is None) or (abs(float(cand["marks"]) - float(req_marks)) < 0.01)
            if type_ok and marks_ok:
                matched_indices.append(idx_new)
        # Fallback if LLM normalized slightly different type/marks when filling a deficit bucket
        for idx_new in range(len(remaining_new)):
            if len(matched_indices) >= want:
                break
            if idx_new not in matched_indices:
                matched_indices.append(idx_new)

        taken_set = set(matched_indices)
        for idx_new in matched_indices:
            q_item = copy.deepcopy(remaining_new[idx_new])
            # Normalize bucket target marks/type ONLY if LLM returned ANY/compatible item matching request
            if req_marks is not None and len(deficit_buckets) == 1:
                q_item["marks"] = float(req_marks)
            bucket_generated[orig_idx].append(q_item)
        remaining_new = [r for i, r in enumerate(remaining_new) if i not in taken_set]

    merged: List[Dict[str, Any]] = []
    for b_idx in range(len(buckets)):
        merged.extend(bucket_reused[b_idx])
        merged.extend(bucket_generated.get(b_idx, []))
    if remaining_new and len(merged) < sum(int(b["count"]) for b in buckets):
        merged.extend(remaining_new)

    for idx, q in enumerate(merged, start=1):
        q["id"] = idx
        q["question_id"] = idx

    return merged, {"reused_count": total_reused, "generated_count": len(generated_raw)}


def resolve_multi_set_variants_with_pool(
    *,
    canonical_pdf: Optional[CanonicalPdfDocument],
    master_questions: List[Dict[str, Any]],
    variant_count: int,
    proficiency_tier: Optional[int],
    paraphrase_generator_fn: Callable[[List[Dict[str, Any]], int], Dict[int, List[Dict[str, Any]]]],
    should_cancel: Optional[Callable[[], bool]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Assemble `variant_count` distinct sets (`variant_index = 1..variant_count`) using
    cached set variants in `PdfQuestionPoolItem` (`set_group_index = 2..K`, linked via
    `parent_pool_item`) and generating ONLY missing sets!

    Example:
      - 3 sets already cached in pool + 6 sets requested ->
        Sets 1..3 are reused verbatim from `PdfQuestionPoolItem` (0 LLM calls);
        Sets 4..6 are generated incrementally via `paraphrase_generator_fn` and stored.
    """
    from generation.services.tier_variant_engine import (
        ParaphraseAndInversionService,
        VariantPaperBuilder,
        shuffle_mcq_options,
    )

    count = max(1, min(200, int(variant_count)))
    if canonical_pdf is None or not master_questions:
        # Unlinked or non-PDF paper -> fallback to full direct variant generation
        v_per_q = ParaphraseAndInversionService.recommended_variants_per_question(count, is_sibling=False)
        v_map = paraphrase_generator_fn(master_questions, v_per_q) if count > 1 else {}
        bundles = VariantPaperBuilder.build_paper_variants(
            master_questions,
            variant_count=count,
            variants_map=v_map,
            proficiency_tier=proficiency_tier,
        )
        return bundles, {"sets_reused": 1 if count >= 1 else 0, "sets_generated": max(0, count - 1)}

    master_items = store_master_questions_to_pool(
        canonical_pdf=canonical_pdf,
        questions=master_questions,
    )
    master_ids = [m.id for m in master_items]

    # Set 1 is always Master
    bundles_by_idx: Dict[int, Dict[str, Any]] = {
        1: {
            "variant_index": 1,
            "proficiency_tier": proficiency_tier,
            "questions": [
                {**copy.deepcopy(q), "variant_mode": "MASTER"} for q in master_questions
            ],
        }
    }
    if count <= 1 or len(master_items) != len(master_questions):
        if count > 1:
            v_per_q = ParaphraseAndInversionService.recommended_variants_per_question(count, is_sibling=False)
            v_map = paraphrase_generator_fn(master_questions, v_per_q)
            bundles = VariantPaperBuilder.build_paper_variants(
                master_questions,
                variant_count=count,
                variants_map=v_map,
                proficiency_tier=proficiency_tier,
            )
            return bundles, {"sets_reused": 1, "sets_generated": count - 1}
        return [bundles_by_idx[1]], {"sets_reused": 1, "sets_generated": 0}

    cached_rows = list(
        PdfQuestionPoolItem.objects.filter(
            canonical_pdf=canonical_pdf,
            parent_pool_item_id__in=master_ids,
            set_group_index__gte=2,
            set_group_index__lte=count,
        ).order_by("set_group_index", "id")
    )

    cached_by_key: Dict[Tuple[int, int], PdfQuestionPoolItem] = {}
    for row in cached_rows:
        if row.parent_pool_item_id:
            cached_by_key[(row.parent_pool_item_id, int(row.set_group_index))] = row

    complete_cached_sets: List[int] = []
    missing_sets: List[int] = []
    for s_idx in range(2, count + 1):
        if all((m.id, s_idx) in cached_by_key for m in master_items):
            complete_cached_sets.append(s_idx)
            set_qs: List[Tuple[int, Dict[str, Any]]] = []
            for pos, m in enumerate(master_items):
                row = cached_by_key[(m.id, s_idx)]
                q_payload = sanitize_pool_question_payload(row.question_data)
                orig_q = master_questions[pos]
                q_payload["question_id"] = orig_q.get("question_id") or orig_q.get("id") or (pos + 1)
                if orig_q.get("diagram") and not q_payload.get("diagram"):
                    q_payload["diagram"] = copy.deepcopy(orig_q["diagram"])
                order_rank = int((row.question_data or {}).get("set_order_index", pos))
                set_qs.append((order_rank, q_payload))
            set_qs.sort(key=lambda tup: tup[0])
            bundles_by_idx[s_idx] = {
                "variant_index": s_idx,
                "proficiency_tier": proficiency_tier,
                "questions": [item for _, item in set_qs],
            }
        else:
            missing_sets.append(s_idx)

    if not missing_sets:
        return (
            [bundles_by_idx[i] for i in range(1, count + 1)],
            {"sets_reused": count, "sets_generated": 0},
        )

    # Identify ONLY the question indices needing new variants for any missing set
    missing_q_indices = [
        q_idx
        for q_idx, m in enumerate(master_items)
        if any((m.id, s_idx) not in cached_by_key for s_idx in missing_sets)
    ]

    max_missing_sets_per_q = max(
        sum(1 for s_idx in missing_sets if (master_items[q_idx].id, s_idx) not in cached_by_key)
        for q_idx in missing_q_indices
    )
    v_per_q = min(
        4,
        max(
            1,
            ParaphraseAndInversionService.recommended_variants_per_question(
                max_missing_sets_per_q + 1, is_sibling=False
            ),
        ),
    )

    subset_master = [master_questions[i] for i in missing_q_indices]
    raw_sub_map = paraphrase_generator_fn(subset_master, v_per_q) if subset_master else {}
    variants_map: Dict[int, List[Dict[str, Any]]] = {
        orig_q_idx: list(raw_sub_map.get(sub_idx) or [])
        for sub_idx, orig_q_idx in enumerate(missing_q_indices)
    }

    # Pre-seed existing variants from cached_by_key for questions that already have partial sets
    new_pool_rows: List[PdfQuestionPoolItem] = []
    base_seed = int(proficiency_tier or 0) * 1009 + len(master_questions) * 37
    for s_idx in missing_sets:
        rng = random.Random(base_seed + s_idx * 7919)
        assembled: List[Tuple[int, Dict[str, Any]]] = []  # (orig_q_idx, q_dict)

        for q_idx, m in enumerate(master_items):
            cached_row = cached_by_key.get((m.id, s_idx))
            if cached_row is not None:
                q_copy = sanitize_pool_question_payload(cached_row.question_data)
                q_copy["question_id"] = master_questions[q_idx].get("question_id") or (q_idx + 1)
                assembled.append((q_idx, q_copy))
                continue

            q_copy = copy.deepcopy(master_questions[q_idx])
            alt_pool = variants_map.get(q_idx) or []
            if alt_pool:
                offset = (s_idx - 2 + rng.randint(0, len(alt_pool))) % len(alt_pool)
                chosen = alt_pool[offset]
                q_copy["question_text"] = chosen["question_text"]
                q_copy["correct_answer"] = chosen["correct_answer"]
                if chosen.get("options") is not None:
                    q_copy["options"] = copy.deepcopy(chosen["options"])
                q_copy["variant_mode"] = chosen.get("variant_mode", "PARAPHRASED")
                q_copy["inversion_applied"] = bool(chosen.get("inversion_applied", False))

            if str(q_copy.get("question_type") or "").upper() == "MCQ" and isinstance(q_copy.get("options"), dict):
                new_opts, new_ans = shuffle_mcq_options(
                    q_copy["options"],
                    str(q_copy.get("correct_answer") or ""),
                    rng,
                )
                q_copy["options"] = new_opts
                q_copy["correct_answer"] = new_ans

            assembled.append((q_idx, q_copy))

        # Lightly reorder within identical mark tiers just like VariantPaperBuilder
        if len(assembled) > 2:
            grouped_indices: Dict[float, List[int]] = {}
            for idx, (_, item) in enumerate(assembled):
                m_val = float(item.get("marks", 1.0))
                grouped_indices.setdefault(m_val, []).append(idx)
            reordered = list(assembled)
            for idxs in grouped_indices.values():
                if len(idxs) > 1:
                    sub = [reordered[i] for i in idxs]
                    rng.shuffle(sub)
                    for dest_pos, val in zip(idxs, sub):
                        reordered[dest_pos] = val
            assembled = reordered

        final_set_qs: List[Dict[str, Any]] = []
        for pos_in_set, (orig_q_idx, q_item) in enumerate(assembled):
            final_set_qs.append(q_item)
            parent_m = master_items[orig_q_idx]
            if (parent_m.id, s_idx) not in cached_by_key:
                stored_payload = sanitize_pool_question_payload(q_item)
                stored_payload["set_order_index"] = pos_in_set
                q_hash = compute_question_hash(
                    stored_payload,
                    set_group_index=s_idx,
                    parent_pool_item_id=parent_m.id,
                )
                new_pool_rows.append(
                    PdfQuestionPoolItem(
                        canonical_pdf=canonical_pdf,
                        question_hash=q_hash,
                        question_type=stored_payload["question_type"][:40],
                        difficulty=stored_payload["difficulty"][:20],
                        learner_level=stored_payload["learner_level"][:20],
                        marks=float(stored_payload["marks"]),
                        set_group_index=s_idx,
                        parent_pool_item=parent_m,
                        question_data=stored_payload,
                    )
                )

        bundles_by_idx[s_idx] = {
            "variant_index": s_idx,
            "proficiency_tier": proficiency_tier,
            "questions": final_set_qs,
        }

    if new_pool_rows:
        try:
            PdfQuestionPoolItem.objects.bulk_create(new_pool_rows, ignore_conflicts=True)
        except IntegrityError:
            for row in new_pool_rows:
                PdfQuestionPoolItem.objects.get_or_create(
                    canonical_pdf=row.canonical_pdf,
                    question_hash=row.question_hash,
                    defaults={
                        "question_type": row.question_type,
                        "difficulty": row.difficulty,
                        "learner_level": row.learner_level,
                        "marks": row.marks,
                        "set_group_index": row.set_group_index,
                        "parent_pool_item": row.parent_pool_item,
                        "question_data": row.question_data,
                    },
                )

    return (
        [bundles_by_idx[i] for i in range(1, count + 1)],
        {
            "sets_reused": 1 + len(complete_cached_sets),
            "sets_generated": len(missing_sets),
        },
    )


def store_variant_bundles_to_pool(
    *,
    canonical_pdf: Optional[CanonicalPdfDocument],
    bundles: List[Dict[str, Any]],
) -> None:
    """
    Persist already-built multi-set `bundles` (`variant_index = 1..K`) into
    `PdfQuestionPoolItem` so future teachers can incrementally reuse those sets.
    """
    if canonical_pdf is None or not bundles:
        return

    master_bundle = next((b for b in bundles if int(b.get("variant_index") or 1) == 1), bundles[0])
    master_qs = list(master_bundle.get("questions") or [])
    master_items = store_master_questions_to_pool(canonical_pdf=canonical_pdf, questions=master_qs)
    if not master_items:
        return

    master_by_qid: Dict[Any, PdfQuestionPoolItem] = {}
    for idx, q in enumerate(master_qs):
        if idx < len(master_items):
            qid = q.get("question_id") or q.get("id")
            if qid is not None:
                master_by_qid[qid] = master_items[idx]

    rows_to_create: List[PdfQuestionPoolItem] = []
    for b in bundles:
        s_idx = int(b.get("variant_index") or 1)
        if s_idx <= 1:
            continue
        for pos, q_item in enumerate(b.get("questions") or []):
            qid = q_item.get("question_id") or q_item.get("id")
            parent_m = master_by_qid.get(qid) or (master_items[pos] if pos < len(master_items) else None)
            if not parent_m:
                continue
            stored_payload = sanitize_pool_question_payload(q_item)
            stored_payload["set_order_index"] = pos
            q_hash = compute_question_hash(
                stored_payload,
                set_group_index=s_idx,
                parent_pool_item_id=parent_m.id,
            )
            rows_to_create.append(
                PdfQuestionPoolItem(
                    canonical_pdf=canonical_pdf,
                    question_hash=q_hash,
                    question_type=stored_payload["question_type"][:40],
                    difficulty=stored_payload["difficulty"][:20],
                    learner_level=stored_payload["learner_level"][:20],
                    marks=float(stored_payload["marks"]),
                    set_group_index=s_idx,
                    parent_pool_item=parent_m,
                    question_data=stored_payload,
                )
            )
    if rows_to_create:
        PdfQuestionPoolItem.objects.bulk_create(rows_to_create, ignore_conflicts=True)

