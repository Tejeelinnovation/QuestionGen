"""
Tiered Multi-Variant Paper Generation Service (Phase 3).

Generates exact difficulty-calibrated question sets for any teacher-selected
subset of proficiency tiers (e.g., Tiers [2, 5, 6, 10] kept strictly as
2, 5, 6, 10) from BOTH:
1. Already-scanned PDF text (`Paper.specifications['extracted_text']`) -> 0 PDF re-scans
2. Curriculum Syllabus question banks (`Question` model)

For each tier, generates 1 master set + N customizable paraphrased /
selectively Q<->A-inverted PaperVersion records using `tier_variant_engine`
with ~0 MB extra RAM and live PostgreSQL progress updates.
"""

from __future__ import annotations

import copy
import gc
import logging
import queue
import re
import threading
import time
from contextlib import nullcontext
from typing import Any, Callable, Dict, List, Optional, Tuple

from django.db import close_old_connections, connection, transaction
from django.db.models import Q
from django.utils import timezone

from core.audit import log_action
from generation.services.llm_generation import LLMQuestionGenerationService
from generation.services.tier_variant_engine import (
    ParaphraseAndInversionService,
    VariantPaperBuilder,
    build_tier_constraints,
)
from papers.models import (
    GenerationJobStatus,
    Paper,
    PaperGenerationJob,
    PaperVersion,
    VersionStatus,
    get_next_version_label,
)
from papers.services.async_generator import _GENERATION_SEMAPHORE, format_drafts_for_review
from papers.services.job_utils import JobCancelledError, is_job_cancelled, start_job_heartbeat
from users.tiers import get_proficiency_label

logger = logging.getLogger(__name__)


def _clean_constraints_for_storage(constraints: Dict[str, Any]) -> Dict[str, Any]:
    """Strip large `source_text` and normalize Decimals before saving to JSONField."""
    clean = copy.deepcopy(constraints or {})
    clean.pop("source_text", None)
    if clean.get("marks_per_question") is not None:
        clean["marks_per_question"] = float(clean["marks_per_question"])
    return clean


def _select_bank_questions_for_tier(
    *,
    paper: Paper,
    tier_constraints: Dict[str, Any],
    user: Any,
) -> List[Dict[str, Any]]:
    """
    Select curriculum bank questions calibrated toward `tier_constraints`.
    Falls back smoothly from exact (difficulty + learner_level) -> difficulty-only
    -> full chapter pool so any selected tier succeeds if questions exist.
    """
    from content.filters import filter_questions
    from content.models import Question
    from papers.selection import select_questions_for_specification
    from papers.serializers import QuestionPreviewSerializer

    target_school = paper.school or getattr(user, "school", None)
    target_school_id = target_school.id if target_school else None
    scope_filter = Q(bank_source="GLOBAL")
    if target_school_id:
        scope_filter |= Q(school_id=target_school_id)

    qs = (
        Question.objects.select_related("topic", "topic__chapter", "topic__chapter__book")
        .prefetch_related("variants", "topics")
        .filter(scope_filter, is_active=True)
    )
    if target_school and getattr(target_school, "validation_workflow_enabled", False):
        qs = qs.filter(validation_status="APPROVED")

    chapter_ids = tier_constraints.get("chapter_ids")
    if chapter_ids:
        qs = qs.filter(topic__chapter_id__in=chapter_ids)
    elif paper.chapter_id:
        qs = qs.filter(topic__chapter=paper.chapter)

    subjects_filter = tier_constraints.get("subjects") or paper.subjects
    if subjects_filter:
        qs = qs.filter(topic__chapter__book__subject__in=subjects_filter)

    topic_ids = tier_constraints.get("topic_ids")
    if topic_ids:
        qs = qs.filter(topic_id__in=topic_ids)

    base_spec = dict(tier_constraints)
    if paper.specifications:
        for k, v in paper.specifications.items():
            if k not in ("extracted_text", "tiered_base_constraints") and (k not in base_spec or base_spec[k] is None):
                base_spec[k] = v
    if paper.total_question_count and not base_spec.get("total_question_count") and not base_spec.get("quantity"):
        base_spec["total_question_count"] = paper.total_question_count

    # Try progressive filter relaxation so strict tier difficulty/level works cleanly
    # while partial banks still assemble a complete exam.
    attempts: List[Dict[str, Any]] = []
    strict_filter: Dict[str, Any] = {}
    if tier_constraints.get("difficulty"):
        strict_filter["difficulty"] = tier_constraints["difficulty"]
    if tier_constraints.get("question_type"):
        strict_filter["question_type"] = tier_constraints["question_type"]
    if tier_constraints.get("learner_level"):
        strict_filter["learner_level"] = tier_constraints["learner_level"]
    if tier_constraints.get("marks_per_question") is not None:
        strict_filter["marks"] = tier_constraints["marks_per_question"]

    attempts.append(strict_filter)
    if "learner_level" in strict_filter:
        f2 = dict(strict_filter)
        f2.pop("learner_level", None)
        attempts.append(f2)
    if "difficulty" in strict_filter:
        f3 = {k: v for k, v in strict_filter.items() if k not in ("difficulty", "learner_level")}
        attempts.append(f3)

    last_err = "No matching questions found in the curriculum question bank."
    for f_params in attempts:
        filtered_qs = filter_questions(qs, f_params).order_by("topic_id", "difficulty", "id")
        pool = list(filtered_qs)
        selected, err_msg = select_questions_for_specification(pool, base_spec)
        if not err_msg and selected:
            return list(QuestionPreviewSerializer(selected, many=True).data)
        if err_msg:
            last_err = err_msg

    raise ValueError(last_err)


def _cognitive_band_for_tier(tier: int) -> Tuple[str, int]:
    """Map tier 1..10 to its canonical Cognitive Band key and preferred anchor tier."""
    if tier <= 3:
        return "FOUNDATION", 2
    if tier <= 7:
        return "CORE", 5
    return "CHALLENGE", 9


def _sanitize_master_questions(
    raw_questions: List[Dict[str, Any]],
    *,
    paper: Paper,
    tier_constraints: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Normalize master question list into clean PaperVersion JSON snapshot format."""
    sanitized: List[Dict[str, Any]] = []
    for idx, q in enumerate(raw_questions):
        sanitized.append(
            {
                "question_id": q.get("question_id") or q.get("id") or (idx + 1),
                "question_text": str(q.get("question_text") or "").strip(),
                "question_type": q.get("question_type") or "SHORT_ANSWER",
                "marks": float(q.get("marks") or 1.0),
                "difficulty": q.get("difficulty") or tier_constraints["difficulty"],
                "learner_level": q.get("learner_level") or tier_constraints["learner_level"],
                "options": copy.deepcopy(q.get("options")),
                "correct_answer": q.get("correct_answer") or "",
                "explanation": q.get("explanation") or "",
                "source_reference": q.get("source_reference") or "",
                "diagram": copy.deepcopy(q.get("diagram")),
                "topic_name": q.get("topic_name") or paper.title,
                "chapter_title": q.get("chapter_title") or "",
                "subject": q.get("subject") or "",
            }
        )
    return sanitized


def build_baseline_master_for_tier(
    *,
    paper: Paper,
    tier: int,
    base_constraints: Dict[str, Any],
    user: Any,
    extracted_text: str = "",
    should_cancel: Optional[Callable[[], bool]] = None,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> List[Dict[str, Any]]:
    """
    Lane 1 (Producer): Build baseline Master questions for one anchor or direct tier
    from saved PDF text (Gemini Vision/Text + batch progress streaming) or Syllabus QBM.
    """
    if should_cancel and should_cancel():
        raise JobCancelledError("Cancelled by user.")

    tier = max(1, min(10, int(tier)))
    tier_constraints = build_tier_constraints(base_constraints, tier)
    is_pdf_mode = bool(
        (paper.specifications or {}).get("source_mode") == "pdf" or (extracted_text or "").strip()
    )

    if is_pdf_mode:
        from content_ingestion.question_pool_service import (
            resolve_canonical_pdf_for_paper,
            resolve_questions_with_pool,
        )

        llm = LLMQuestionGenerationService()
        canon_doc = resolve_canonical_pdf_for_paper(paper)
        mark_dist = tier_constraints.get("mark_distribution") or []
        target_qty = (
            tier_constraints.get("total_question_count")
            or tier_constraints.get("quantity")
            or paper.total_question_count
            or 5
        )
        if mark_dist:
            target_qty = sum(int(t.get("count", 0)) for t in mark_dist)

        llm_constraints = {
            "source_text": extracted_text,
            "inspection_id": (paper.specifications or {}).get("inspection_id"),
            "attached_figures": (paper.specifications or {}).get("attached_diagrams", []),
            "output_language": (
                tier_constraints.get("output_language")
                or (paper.specifications or {}).get("output_language")
                or "en"
            ),
            "difficulty": tier_constraints["difficulty"],
            "question_type": tier_constraints.get("question_type") or "ANY",
            "learner_level": tier_constraints["learner_level"],
            "bloom_level": tier_constraints["bloom_level"],
            "extra_instructions": tier_constraints.get("extra_instructions", ""),
            "marks_per_question": tier_constraints.get("marks_per_question") or 2.0,
            "quantity": int(target_qty),
            "total_marks": tier_constraints.get("total_marks"),
            "mark_distribution": mark_dist,
            "difficulty_distribution": tier_constraints.get("difficulty_distribution") or {},
        }

        def _run_llm_tier(req_constraints: Dict[str, Any]) -> List[Dict[str, Any]]:
            drafts = llm.generate_questions(
                chapter=paper.chapter,
                constraints=req_constraints,
                progress_callback=progress_callback,
                paced=True,
                paced_delay_sec=2.0,
                should_cancel=should_cancel,
            )
            return format_drafts_for_review(drafts, paper)

        raw_questions, _pool_stats = resolve_questions_with_pool(
            canonical_pdf=canon_doc,
            constraints=llm_constraints,
            llm_generator_fn=_run_llm_tier,
            default_qty=int(target_qty),
            paper=paper,
        )
    else:
        raw_questions = _select_bank_questions_for_tier(
            paper=paper,
            tier_constraints=tier_constraints,
            user=user,
        )

    if should_cancel and should_cancel():
        raise JobCancelledError("Cancelled by user.")

    sanitized = _sanitize_master_questions(raw_questions, paper=paper, tier_constraints=tier_constraints)
    if not sanitized:
        raise ValueError(f"Could not assemble questions for {get_proficiency_label(tier)} (Tier {tier}).")
    return sanitized


def finalize_tier_versions_from_baseline(
    *,
    paper: Paper,
    tier: int,
    variant_count: int,
    base_constraints: Dict[str, Any],
    user: Any,
    auto_finalize: bool = False,
    baseline_questions: Optional[List[Dict[str, Any]]] = None,
    anchor_questions: Optional[List[Dict[str, Any]]] = None,
    anchor_tier: Optional[int] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    sub_progress_callback: Optional[Callable[[str, int, int], None]] = None,
    db_lock: Optional[threading.Lock] = None,
    provider_mode: str = "auto",
) -> Dict[str, Any]:
    """
    Lane 2 (Consumer): Generate paraphrased/inverted sets (or combined single-pass
    sibling calibration + paraphrasing when `anchor_questions` is supplied) via
    Groq API or Secondary Gemini (`provider_mode`), assemble sets, and persist PaperVersions.
    """
    if should_cancel and should_cancel():
        raise JobCancelledError("Cancelled by user.")

    tier = max(1, min(10, int(tier)))
    variant_count = max(1, min(200, int(variant_count)))
    tier_constraints = build_tier_constraints(base_constraints, tier)

    from content_ingestion.question_pool_service import (
        resolve_canonical_pdf_for_paper,
        resolve_multi_set_variants_with_pool,
        store_master_questions_to_pool,
        store_variant_bundles_to_pool,
    )

    canon_doc = resolve_canonical_pdf_for_paper(paper)

    if anchor_questions is not None:
        if variant_count > 1:
            variants_per_q = ParaphraseAndInversionService.recommended_variants_per_question(
                variant_count, is_sibling=True
            )
            cal_raw, variants_map = ParaphraseAndInversionService.calibrate_and_paraphrase_for_tier(
                anchor_questions,
                source_tier=anchor_tier or tier,
                target_tier=tier,
                variants_per_question=variants_per_q,
                paced_delay_sec=0.8,
                should_cancel=should_cancel,
                progress_callback=(
                    lambda b_i, b_tot: sub_progress_callback("combined_sibling", b_i, b_tot)
                    if sub_progress_callback
                    else None
                ),
                provider_mode=provider_mode,
            )
            sanitized_master = _sanitize_master_questions(cal_raw, paper=paper, tier_constraints=tier_constraints)
            bundles = VariantPaperBuilder.build_paper_variants(
                sanitized_master,
                variant_count=variant_count,
                variants_map=variants_map,
                proficiency_tier=tier,
            )
            if canon_doc is not None:
                store_variant_bundles_to_pool(canonical_pdf=canon_doc, bundles=bundles)
        else:
            cal_raw = ParaphraseAndInversionService.calibrate_master_for_tier(
                anchor_questions,
                source_tier=anchor_tier or tier,
                target_tier=tier,
                paced_delay_sec=0.8,
                should_cancel=should_cancel,
                progress_callback=(
                    lambda b_i, b_tot: sub_progress_callback("calibrate", b_i, b_tot)
                    if sub_progress_callback
                    else None
                ),
                provider_mode=provider_mode,
            )
            sanitized_master = _sanitize_master_questions(cal_raw, paper=paper, tier_constraints=tier_constraints)
            if canon_doc is not None:
                store_master_questions_to_pool(canonical_pdf=canon_doc, questions=sanitized_master)
            bundles = [{"variant_index": 1, "proficiency_tier": tier, "questions": sanitized_master}]
    else:
        if not baseline_questions:
            raise ValueError(f"Could not assemble baseline questions for {get_proficiency_label(tier)} (Tier {tier}).")
        sanitized_master = _sanitize_master_questions(
            baseline_questions,
            paper=paper,
            tier_constraints=tier_constraints,
        )
        if variant_count > 1:
            def _run_paraphrase_map(
                qs_target: List[Dict[str, Any]], v_per_q: int
            ) -> Dict[int, List[Dict[str, Any]]]:
                return ParaphraseAndInversionService.generate_question_variants_map(
                    qs_target,
                    variants_per_question=v_per_q,
                    paced_delay_sec=0.8,
                    should_cancel=should_cancel,
                    progress_callback=(
                        lambda b_i, b_tot: sub_progress_callback("paraphrase", b_i, b_tot)
                        if sub_progress_callback
                        else None
                    ),
                    provider_mode=provider_mode,
                )

            if canon_doc is not None:
                bundles, _set_stats = resolve_multi_set_variants_with_pool(
                    canonical_pdf=canon_doc,
                    master_questions=sanitized_master,
                    variant_count=variant_count,
                    proficiency_tier=tier,
                    paraphrase_generator_fn=_run_paraphrase_map,
                    should_cancel=should_cancel,
                )
                if should_cancel and should_cancel():
                    raise JobCancelledError("Cancelled by user.")
            else:
                variants_per_q = ParaphraseAndInversionService.recommended_variants_per_question(
                    variant_count, is_sibling=False
                )
                variants_map = _run_paraphrase_map(sanitized_master, variants_per_q)
                if should_cancel and should_cancel():
                    raise JobCancelledError("Cancelled by user.")
                bundles = VariantPaperBuilder.build_paper_variants(
                    sanitized_master,
                    variant_count=variant_count,
                    variants_map=variants_map,
                    proficiency_tier=tier,
                )
        else:
            if canon_doc is not None:
                store_master_questions_to_pool(canonical_pdf=canon_doc, questions=sanitized_master)
            bundles = [{"variant_index": 1, "proficiency_tier": tier, "questions": sanitized_master}]

    if should_cancel and should_cancel():
        raise JobCancelledError("Cancelled by user.")

    target_status = VersionStatus.FINALIZED if auto_finalize else VersionStatus.DRAFT
    stored_constraints = _clean_constraints_for_storage(tier_constraints)

    created_versions: List[Dict[str, Any]] = []
    lock_ctx = db_lock if db_lock is not None else nullcontext()
    with lock_ctx:
        with transaction.atomic():
            master_ver: Optional[PaperVersion] = None
            for b in bundles:
                v_idx = int(b["variant_index"])
                v_label = get_next_version_label(paper, proficiency_tier=tier, variant_index=v_idx)
                ver = PaperVersion(
                    paper=paper,
                    version_label=v_label,
                    proficiency_tier=tier,
                    variant_index=v_idx,
                    master_version=None if v_idx == 1 else master_ver,
                    question_snapshot=b["questions"],
                    constraints_used=stored_constraints,
                    status=target_status,
                )
                ver.save()
                if v_idx == 1:
                    master_ver = ver
                created_versions.append(
                    {
                        "id": ver.id,
                        "version_label": ver.version_label,
                        "proficiency_tier": tier,
                        "proficiency_label": get_proficiency_label(tier),
                        "variant_index": v_idx,
                        "status": ver.status,
                        "total_marks": ver.total_marks,
                        "question_count": len(ver.question_snapshot),
                    }
                )

    if created_versions:
        with lock_ctx:
            log_action(
                user=user,
                action="paper.tiered_versions_generated",
                target=paper,
                metadata={
                    "paper_id": paper.id,
                    "proficiency_tier": tier,
                    "variant_count": len(created_versions),
                    "auto_finalize": auto_finalize,
                },
            )

    gc.collect()
    return {
        "tier": tier,
        "label": get_proficiency_label(tier),
        "variant_count": len(created_versions),
        "versions": created_versions,
        "master_questions": sanitized_master,
    }


def generate_tier_versions_for_paper(
    *,
    paper: Paper,
    tier: int,
    variant_count: int,
    base_constraints: Dict[str, Any],
    user: Any,
    auto_finalize: bool = False,
    extracted_text: str = "",
    should_cancel: Optional[Callable[[], bool]] = None,
    sub_progress_callback: Optional[Callable[[str, int, int], None]] = None,
    anchor_questions: Optional[List[Dict[str, Any]]] = None,
    anchor_tier: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Generate 1 master + `variant_count` paraphrased/inverted PaperVersion records
    for a single exact `tier` (1..10). Uses saved PDF text (or band anchor
    calibration when multi-tier PDF generation runs across bands) or Syllabus QBM.
    """
    if should_cancel and should_cancel():
        raise JobCancelledError("Cancelled by user.")

    is_pdf_mode = bool(
        (paper.specifications or {}).get("source_mode") == "pdf" or (extracted_text or "").strip()
    )

    if is_pdf_mode and anchor_questions:
        return finalize_tier_versions_from_baseline(
            paper=paper,
            tier=tier,
            variant_count=variant_count,
            base_constraints=base_constraints,
            user=user,
            auto_finalize=auto_finalize,
            anchor_questions=anchor_questions,
            anchor_tier=anchor_tier,
            should_cancel=should_cancel,
            sub_progress_callback=sub_progress_callback,
        )

    baseline_questions = build_baseline_master_for_tier(
        paper=paper,
        tier=tier,
        base_constraints=base_constraints,
        user=user,
        extracted_text=extracted_text,
        should_cancel=should_cancel,
    )
    if sub_progress_callback:
        sub_progress_callback("master", 1, 1)

    return finalize_tier_versions_from_baseline(
        paper=paper,
        tier=tier,
        variant_count=variant_count,
        base_constraints=base_constraints,
        user=user,
        auto_finalize=auto_finalize,
        baseline_questions=baseline_questions,
        should_cancel=should_cancel,
        sub_progress_callback=sub_progress_callback,
    )


class AsyncTieredGenerationRunner:
    """
    Executes multi-tier + multi-variant paper generation in a background worker thread
    backed by `PaperGenerationJob` for live UI progress on Render 512 MB RAM.
    """

    @classmethod
    def start_job(
        cls,
        *,
        paper: Paper,
        user: Any,
        tier_configs: List[Dict[str, int]],
        constraints_data: Dict[str, Any],
        auto_finalize: bool = False,
        spawn_thread: bool = True,
    ) -> PaperGenerationJob:
        from papers.services.async_generator import AsyncPaperGenerationRunner

        _, total_pages = AsyncPaperGenerationRunner._resolve_extracted_text(paper)

        # Deduplicate & sort requested tiers cleanly without renumbering them
        cleaned_configs: List[Dict[str, int]] = []
        seen_tiers = set()
        for item in sorted(tier_configs, key=lambda x: int(x["tier"])):
            t = max(1, min(10, int(item["tier"])))
            if t in seen_tiers:
                continue
            seen_tiers.add(t)
            cleaned_configs.append(
                {"tier": t, "variant_count": max(1, min(200, int(item.get("variant_count", 1))))}
            )

        specs = dict(paper.specifications or {})
        saved_base = dict(specs.get("tiered_base_constraints") or {})
        sanitized_base = _clean_constraints_for_storage(constraints_data)

        if sanitized_base:
            # Persist base constraints on paper specifications so Phase 4 missing-tier catch-up
            # can generate additional tiers (e.g. 3 & 4) in 1 click without re-entering rubric.
            specs["tiered_base_constraints"] = sanitized_base
            paper.specifications = specs
            paper.save(update_fields=["specifications"])
        elif saved_base:
            sanitized_base = saved_base
        else:
            # Fallback if existing paper was built via legacy configure without tiered_base_constraints
            first_ver = paper.versions.order_by("id").first()
            if first_ver and first_ver.constraints_used:
                sanitized_base = _clean_constraints_for_storage(first_ver.constraints_used)
            elif paper.total_question_count:
                sanitized_base = {"quantity": int(paper.total_question_count)}
            elif first_ver:
                sanitized_base = {
                    "quantity": max(1, len(first_ver.question_snapshot or [])),
                    "total_marks": int(first_ver.total_marks or 0) or None,
                }

        total_tiers = max(1, len(cleaned_configs))
        first_tier_label = get_proficiency_label(cleaned_configs[0]["tier"]) if cleaned_configs else "Tier"

        job = PaperGenerationJob.objects.create(
            paper=paper,
            created_by=user if getattr(user, "is_authenticated", False) else None,
            status=GenerationJobStatus.QUEUED,
            constraints={
                "mode": "tiered",
                "tier_configs": cleaned_configs,
                "auto_finalize": bool(auto_finalize),
                "base_constraints": sanitized_base,
                "created_versions_summary": [],
            },
            total_pages=total_pages,
            total_chunks=total_tiers,
            completed_chunks=0,
            current_stage=f"Queued {total_tiers} tier(s), starting with {first_tier_label}...",
            current_page_range=f"{total_tiers} Tier(s)",
            eta_seconds=0,
        )

        if spawn_thread:
            worker = threading.Thread(
                target=cls.execute_job,
                args=(str(job.id),),
                daemon=True,
                name=f"AsyncTierGen-{str(job.id)[:8]}",
            )
            worker.start()

        return job

    @classmethod
    def execute_job(cls, job_id: str, *, force_parallel: bool = False) -> None:
        from core.ai_quota import get_groq_api_key
        from papers.services.async_generator import AsyncPaperGenerationRunner

        close_old_connections()
        acquired = False
        heartbeat_stop: Optional[threading.Event] = None
        try:
            _GENERATION_SEMAPHORE.acquire()
            acquired = True

            job = (
                PaperGenerationJob.objects.select_related("paper", "paper__chapter", "created_by")
                .filter(pk=job_id)
                .first()
            )
            if not job or job.status == GenerationJobStatus.CANCELLED:
                return

            stop_event = threading.Event()

            def should_cancel() -> bool:
                return stop_event.is_set() or is_job_cancelled(PaperGenerationJob, job_id)

            paper = job.paper
            cfg = dict(job.constraints or {})
            tier_configs = cfg.get("tier_configs") or []
            auto_finalize = bool(cfg.get("auto_finalize", False))
            base_constraints = dict(cfg.get("base_constraints") or {})

            extracted_text, total_pages = AsyncPaperGenerationRunner._resolve_extracted_text(paper)
            is_pdf_mode = bool(
                (paper.specifications or {}).get("source_mode") == "pdf" or (extracted_text or "").strip()
            )
            use_banded_mode = is_pdf_mode and len(tier_configs) >= 4
            has_groq = bool(get_groq_api_key())

            # Build Producer Plan (Baseline Masters) + Attached Siblings per Anchor
            baseline_groups: List[Dict[str, Any]] = []
            if use_banded_mode:
                by_band: Dict[str, List[Dict[str, int]]] = {"FOUNDATION": [], "CORE": [], "CHALLENGE": []}
                band_center: Dict[str, int] = {"FOUNDATION": 2, "CORE": 5, "CHALLENGE": 9}
                for tc in tier_configs:
                    b_key, b_pref = _cognitive_band_for_tier(int(tc["tier"]))
                    band_center[b_key] = b_pref
                    by_band[b_key].append(tc)
                for b_key in ("FOUNDATION", "CORE", "CHALLENGE"):
                    items = by_band[b_key]
                    if not items:
                        continue
                    pref = band_center[b_key]
                    anchor_tc = min(items, key=lambda x: (abs(int(x["tier"]) - pref), int(x["tier"])))
                    siblings = [s for s in items if s["tier"] != anchor_tc["tier"]]
                    baseline_groups.append(
                        {"anchor": anchor_tc, "siblings": siblings, "band": b_key}
                    )
            else:
                for tc in tier_configs:
                    baseline_groups.append({"anchor": tc, "siblings": [], "band": ""})

            est_qty = int(
                base_constraints.get("total_question_count")
                or base_constraints.get("quantity")
                or paper.total_question_count
                or sum(int(t.get("count", 0)) for t in (base_constraints.get("mark_distribution") or []))
                or 8
            )
            m_batch_est = max(1, (est_qty + 9) // 10) if is_pdf_mode else 1
            paraphrase_batch_div = 10 if has_groq else 15
            combined_batch_div = 8 if has_groq else 12
            p_batch_est = max(1, (est_qty + paraphrase_batch_div - 1) // paraphrase_batch_div)
            c_batch_est = max(1, (est_qty + combined_batch_div - 1) // combined_batch_div)

            total_units = 0
            for grp in baseline_groups:
                a_cnt = int(grp["anchor"].get("variant_count", 1))
                total_units += m_batch_est + (p_batch_est if a_cnt > 1 else 0)
                for sib in grp["siblings"]:
                    s_cnt = int(sib.get("variant_count", 1))
                    total_units += c_batch_est if s_cnt > 1 else p_batch_est
            total_units = max(1, total_units)

            job.status = GenerationJobStatus.RUNNING
            job.started_at = timezone.now()
            job.total_pages = total_pages or job.total_pages
            job.total_chunks = total_units
            job.completed_chunks = 0
            lane2_label = "Groq + Gemini Dual Workers" if has_groq else "Dual-Model Gemini"
            job.current_stage = f"Starting parallel generation (Masters + {lane2_label})..."[:160]
            job.save(
                update_fields=["status", "started_at", "total_pages", "total_chunks", "completed_chunks", "current_stage", "updated_at"]
            )
            heartbeat_stop = start_job_heartbeat(
                PaperGenerationJob,
                job_id,
                interval_sec=45.0,
                thread_prefix="TierGenHB",
            )

            db_lock = threading.Lock()
            state_lock = threading.Lock()
            work_queue: queue.Queue = queue.Queue()
            masters_done_event = threading.Event()

            summary_list: List[Dict[str, Any]] = []
            first_master_questions: List[Dict[str, Any]] = []
            total_sets_created = 0
            completed_units = 0
            lane1_status = "Initializing Masters..."
            lane2_status = "Waiting for first tier..."
            exec_started_at = time.monotonic()
            consumer_errors: List[BaseException] = []
            total_tiers_requested = max(1, len(tier_configs))

            def _compute_eta(done: int, total: int) -> int:
                rem = max(0, total - done)
                if rem == 0:
                    return 0
                elapsed = max(0.0, time.monotonic() - exec_started_at)
                if done >= 3 and elapsed >= 6.0:
                    return max(1, int(round((elapsed / done) * rem)))
                return 0

            def _publish_progress(*, lane1: Optional[str] = None, lane2: Optional[str] = None, tier_tag: Optional[str] = None) -> None:
                nonlocal lane1_status, lane2_status
                if should_cancel():
                    return
                with state_lock:
                    if lane1 is not None:
                        lane1_status = lane1
                    if lane2 is not None:
                        lane2_status = lane2
                    done_snap = min(total_units, completed_units)
                    total_snap = total_units
                    sets_snap = total_sets_created
                    stage_text = f"{lane1_status} • {lane2_status}" if lane2_status else lane1_status
                    eta_val = _compute_eta(done_snap, total_snap)

                update_data: Dict[str, Any] = {
                    "completed_chunks": done_snap,
                    "total_chunks": total_snap,
                    "questions_drafted": sets_snap,
                    "current_stage": stage_text[:160],
                    "eta_seconds": eta_val,
                    "updated_at": timezone.now(),
                }
                if tier_tag:
                    update_data["current_page_range"] = tier_tag[:64]

                with db_lock:
                    PaperGenerationJob.objects.filter(pk=job.pk).exclude(
                        status=GenerationJobStatus.CANCELLED
                    ).update(**update_data)

            def _process_consumer_item(task: Dict[str, Any], *, provider_mode: str = "auto") -> None:
                nonlocal completed_units, total_units, total_sets_created, first_master_questions
                if should_cancel():
                    raise JobCancelledError("Cancelled by user.")

                tc = task["tc"]
                t_num = int(tc["tier"])
                v_cnt = int(tc.get("variant_count", 1))
                t_label = get_proficiency_label(t_num)
                is_sibling = task["kind"] == "sibling"
                if provider_mode == "gemini_secondary":
                    expected_sub = (
                        max(1, (est_qty + 11) // 12) if (is_sibling and v_cnt > 1) else max(1, (est_qty + 14) // 15)
                    )
                else:
                    expected_sub = (c_batch_est if v_cnt > 1 else p_batch_est) if is_sibling else (p_batch_est if v_cnt > 1 else 0)
                sub_done_reported = 0

                def _on_sub(phase: str, step_i: int, step_total: int) -> None:
                    nonlocal completed_units, total_units, sub_done_reported, expected_sub
                    if should_cancel():
                        return
                    with state_lock:
                        if step_total != expected_sub and expected_sub > 0:
                            total_units = max(completed_units + 1, total_units + (step_total - expected_sub))
                            expected_sub = step_total
                        delta = max(0, step_i - sub_done_reported)
                        sub_done_reported = max(sub_done_reported, step_i)
                        completed_units = min(total_units, completed_units + delta)
                    action_word = "Calibrating + writing" if phase == "combined_sibling" else ("Calibrating" if phase == "calibrate" else "Paraphrasing")
                    worker_badge = "Gem" if provider_mode == "gemini_secondary" else ("Groq" if has_groq else "AI")
                    _publish_progress(
                        lane2=f"[{worker_badge}] {action_word} {t_label} (#{t_num}) [{step_i}/{step_total}]",
                    )

                _publish_progress(
                    lane2=(
                        f"Calibrating & creating {v_cnt} set(s) for {t_label} (#{t_num})..."
                        if is_sibling
                        else f"Creating {v_cnt} paraphrased set(s) for {t_label} (#{t_num})..."
                    ),
                )

                tier_res = finalize_tier_versions_from_baseline(
                    paper=paper,
                    tier=t_num,
                    variant_count=v_cnt,
                    base_constraints=base_constraints,
                    user=job.created_by or paper.created_by,
                    auto_finalize=auto_finalize,
                    baseline_questions=task.get("baseline_questions"),
                    anchor_questions=task.get("anchor_questions"),
                    anchor_tier=task.get("anchor_tier"),
                    should_cancel=should_cancel,
                    sub_progress_callback=_on_sub,
                    db_lock=db_lock,
                    provider_mode=provider_mode,
                )

                with state_lock:
                    if expected_sub > sub_done_reported:
                        completed_units = min(total_units, completed_units + (expected_sub - sub_done_reported))
                    total_sets_created += tier_res["variant_count"]
                    if not first_master_questions:
                        first_master_questions = tier_res.get("master_questions") or []
                    summary_list.append(
                        {
                            "tier": tier_res["tier"],
                            "label": tier_res["label"],
                            "variant_count": tier_res["variant_count"],
                            "version_ids": [v["id"] for v in tier_res["versions"]],
                        }
                    )
                    tiers_done = len(summary_list)

                _publish_progress(
                    lane2=f"Saved {tier_res['variant_count']} set(s) for {t_label} ({tiers_done}/{total_tiers_requested} tiers)",
                    tier_tag=f"{tiers_done}/{total_tiers_requested} Tiers Ready",
                )

            def _consumer_worker(provider_mode: str) -> None:
                close_old_connections()
                try:
                    if provider_mode == "gemini_secondary":
                        # Avoid Gemini API contention while Lane 1 builds anchor masters;
                        # Groq Worker 2A processes immediately, and Worker 2B joins right after masters finish.
                        while not masters_done_event.is_set() and not stop_event.is_set() and not should_cancel():
                            masters_done_event.wait(timeout=0.4)
                    while not should_cancel():
                        try:
                            task = work_queue.get(timeout=0.4)
                        except queue.Empty:
                            continue
                        if task is None:
                            work_queue.task_done()
                            break
                        try:
                            _process_consumer_item(task, provider_mode=provider_mode)
                        finally:
                            work_queue.task_done()
                except JobCancelledError:
                    stop_event.set()
                except BaseException as exc:
                    consumer_errors.append(exc)
                    stop_event.set()
                finally:
                    close_old_connections()

            # SQLite inside Django TestCase shares an uncommitted transaction across one connection,
            # so concurrent DB writes across threads run only on PostgreSQL / non-atomic runs (or when force_parallel=True).
            run_concurrent_consumer = (
                len(tier_configs) >= 2
                and (force_parallel or (connection.vendor != "sqlite" and not connection.in_atomic_block))
            )

            consumer_threads: List[threading.Thread] = []
            if run_concurrent_consumer:
                # Worker 2A pulls for Groq (auto->Gemini fallback); when GROQ_API_KEY is active,
                # Worker 2B runs simultaneously on Secondary Gemini (250K TPM) so both APIs execute concurrently!
                worker_modes = ["auto", "gemini_secondary"] if has_groq else ["auto"]
                for w_idx, w_mode in enumerate(worker_modes, start=1):
                    t_worker = threading.Thread(
                        target=_consumer_worker,
                        args=(w_mode,),
                        daemon=True,
                        name=f"ParaphraseLane2-{w_idx}-{str(job_id)[:8]}",
                    )
                    t_worker.start()
                    consumer_threads.append(t_worker)

            try:
                for g_idx, grp in enumerate(baseline_groups, start=1):
                    if should_cancel():
                        raise JobCancelledError("Cancelled by user.")
                    anchor_tc = grp["anchor"]
                    a_num = int(anchor_tc["tier"])
                    a_label = get_proficiency_label(a_num)
                    expected_m = m_batch_est
                    m_done_reported = 0

                    def _on_master_batch(payload: Dict[str, Any]) -> None:
                        nonlocal completed_units, total_units, m_done_reported, expected_m
                        if should_cancel():
                            return
                        b_done = int(payload.get("completed_chunks", 0) or 0)
                        b_tot = int(payload.get("total_chunks", expected_m) or expected_m)
                        with state_lock:
                            if b_tot > 0 and b_tot != expected_m and expected_m > 0:
                                total_units = max(completed_units + 1, total_units + (b_tot - expected_m))
                                expected_m = b_tot
                            delta = max(0, b_done - m_done_reported)
                            m_done_reported = max(m_done_reported, b_done)
                            completed_units = min(total_units, completed_units + delta)
                        stage_txt = payload.get("stage") or f"Batch {b_done}/{b_tot}"
                        _publish_progress(
                            lane1=f"Lane 1: Master {a_label} (#{a_num}) [{b_done}/{b_tot}]",
                            tier_tag=f"{a_label} (#{a_num}) • {stage_txt[:36]}",
                        )

                    _publish_progress(
                        lane1=f"Lane 1: Building Master {a_label} (#{a_num}) [{g_idx}/{len(baseline_groups)}]",
                        tier_tag=f"{a_label} (#{a_num}) • Master {g_idx}/{len(baseline_groups)}",
                    )

                    anchor_questions = build_baseline_master_for_tier(
                        paper=paper,
                        tier=a_num,
                        base_constraints=base_constraints,
                        user=job.created_by or paper.created_by,
                        extracted_text=extracted_text,
                        should_cancel=should_cancel,
                        progress_callback=_on_master_batch,
                    )
                    with state_lock:
                        if expected_m > m_done_reported:
                            completed_units = min(total_units, completed_units + (expected_m - m_done_reported))

                    work_queue.put(
                        {
                            "kind": "anchor",
                            "tc": anchor_tc,
                            "baseline_questions": anchor_questions,
                        }
                    )
                    for sib_tc in grp["siblings"]:
                        work_queue.put(
                            {
                                "kind": "sibling",
                                "tc": sib_tc,
                                "anchor_questions": anchor_questions,
                                "anchor_tier": a_num,
                            }
                        )

                    _publish_progress(
                        lane1=(
                            f"Lane 1: Built {a_label} Master — moving to next tier"
                            if g_idx < len(baseline_groups)
                            else "Lane 1: All Masters built"
                        ),
                    )

                    if not run_concurrent_consumer:
                        # Drain queued sets on same connection safely (single-tier or SQLite TestCase)
                        while not work_queue.empty():
                            if should_cancel():
                                raise JobCancelledError("Cancelled by user.")
                            item = work_queue.get_nowait()
                            try:
                                if item is not None:
                                    _process_consumer_item(item, provider_mode="auto")
                            finally:
                                work_queue.task_done()
                masters_done_event.set()
            finally:
                masters_done_event.set()
                if run_concurrent_consumer:
                    for _ in consumer_threads:
                        work_queue.put(None)
                    for t_worker in consumer_threads:
                        t_worker.join()

            if consumer_errors:
                raise consumer_errors[0]
            if should_cancel():
                raise JobCancelledError("Cancelled by user.")

            job.refresh_from_db()
            if job.status == GenerationJobStatus.CANCELLED:
                return
            summary_list.sort(key=lambda item: int(item["tier"]))
            final_cfg = dict(job.constraints or {})
            final_cfg["created_versions_summary"] = summary_list
            job.constraints = final_cfg
            job.status = GenerationJobStatus.COMPLETED
            job.total_chunks = max(1, total_units)
            job.completed_chunks = max(1, total_units)
            job.questions_drafted = total_sets_created
            job.result_questions = first_master_questions
            job.current_stage = (
                f"Completed {len(summary_list)} tier(s) & {total_sets_created} paraphrased set(s)."
            )
            job.current_page_range = f"{len(summary_list)} Tier(s)"
            job.eta_seconds = 0
            job.completed_at = timezone.now()
            job.save()
        except JobCancelledError:
            logger.info("Async tiered generation job %s cancelled cleanly by user.", job_id)
            try:
                PaperGenerationJob.objects.filter(pk=job_id).update(
                    status=GenerationJobStatus.CANCELLED,
                    current_stage="Cancelled by user — uploaded PDF & settings kept.",
                    eta_seconds=0,
                    completed_at=timezone.now(),
                    updated_at=timezone.now(),
                )
            except Exception:
                pass
        except Exception as exc:
            logger.error("Async tiered generation job %s failed: %s", job_id, exc, exc_info=True)
            try:
                PaperGenerationJob.objects.filter(pk=job_id).update(
                    status=GenerationJobStatus.FAILED,
                    error_message=str(exc)[:500],
                    current_stage="Tiered generation failed.",
                    eta_seconds=0,
                    completed_at=timezone.now(),
                    updated_at=timezone.now(),
                )
            except Exception:
                pass
        finally:
            if heartbeat_stop is not None:
                heartbeat_stop.set()
            if acquired:
                _GENERATION_SEMAPHORE.release()
            gc.collect()
            close_old_connections()
