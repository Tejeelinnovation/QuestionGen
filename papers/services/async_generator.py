"""
Async Large-PDF Paced Paper Generation Runner.

Executes multi-chunk LLM question generation in a single-concurrency
background worker thread so:
- HTTP requests return immediately (no Render ~100s 502/504 timeouts)
- All PDF pages (60-150+) are processed in ~18k-token chunks
- Consecutive Gemini calls are paced (~4.5s gap) to protect Free Tier RPM
- Progress is persisted to PostgreSQL (`PaperGenerationJob`) for live frontend polling
"""

from __future__ import annotations

import gc
import logging
import re
import threading
from datetime import timedelta
from typing import Any, Dict, List

from django.db import close_old_connections
from django.utils import timezone

from papers.models import GenerationJobStatus, Paper, PaperGenerationJob
from papers.services.job_utils import JobCancelledError, is_job_cancelled, start_job_heartbeat

logger = logging.getLogger(__name__)

# Single-worker semaphore keeps Render 512 MB RAM flat across concurrent teachers
_GENERATION_SEMAPHORE = threading.Semaphore(1)
_STALE_JOB_MINUTES = 10


def format_drafts_for_review(drafts: List[Any], paper: Paper) -> List[Dict[str, Any]]:
    """Convert QuestionDraft list into the exact review payload expected by QuestionReviewPage."""
    formatted: List[Dict[str, Any]] = []
    pdf_filename = (paper.specifications or {}).get("pdf_filename", "Custom Document")
    for idx, d in enumerate(drafts):
        q_dict = d.to_dict()
        q_dict["id"] = idx + 1
        q_dict["question_type_display"] = q_dict.get("question_type")
        q_dict["difficulty_display"] = q_dict.get("difficulty")
        q_dict["learner_level_display"] = q_dict.get("learner_level")
        q_dict["topic_name"] = paper.title
        q_dict["chapter_title"] = pdf_filename
        formatted.append(q_dict)
    return formatted


def serialize_generation_job(job: PaperGenerationJob, *, include_questions: bool = False) -> Dict[str, Any]:
    """Serialize a PaperGenerationJob for REST responses."""
    # Auto-recover stale jobs if worker dyno restarted mid-run
    if job.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING):
        stale_cutoff = timezone.now() - timedelta(minutes=_STALE_JOB_MINUTES)
        waiting_behind_active = (
            job.status == GenerationJobStatus.QUEUED
            and PaperGenerationJob.objects.filter(status=GenerationJobStatus.RUNNING)
            .exclude(pk=job.pk)
            .exists()
        )
        if not waiting_behind_active and job.updated_at and job.updated_at < stale_cutoff:
            job.status = GenerationJobStatus.FAILED
            job.error_message = (
                "Background generation was interrupted (server restart or timeout). Please try again."
            )
            job.completed_at = timezone.now()
            job.eta_seconds = 0
            job.save(update_fields=["status", "error_message", "completed_at", "eta_seconds", "updated_at"])

    constraints_cfg = job.constraints if isinstance(job.constraints, dict) else {}
    paper_specs = job.paper.specifications if (job.paper and isinstance(job.paper.specifications, dict)) else {}
    payload: Dict[str, Any] = {
        "job_id": str(job.id),
        "paper_id": job.paper_id,
        "mode": constraints_cfg.get("mode", "single"),
        "source_mode": paper_specs.get("source_mode") or ("pdf" if paper_specs.get("extracted_text") else "syllabus"),
        "status": job.status,
        "total_pages": job.total_pages,
        "total_chunks": job.total_chunks,
        "completed_chunks": job.completed_chunks,
        "current_stage": job.current_stage,
        "current_page_range": job.current_page_range,
        "eta_seconds": job.eta_seconds,
        "questions_drafted": job.questions_drafted,
        "tier_summary": constraints_cfg.get("created_versions_summary", []),
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }
    if include_questions and job.status == GenerationJobStatus.COMPLETED:
        payload["questions"] = job.result_questions or []
        payload["count"] = len(payload["questions"])
    return payload


class AsyncPaperGenerationRunner:
    """Schedules and executes paced PDF paper generation jobs in background."""

    @classmethod
    def _resolve_extracted_text(cls, paper: Paper) -> tuple[str, int]:
        specs = dict(paper.specifications or {})
        extracted_text = specs.get("extracted_text", "") or ""
        insp_id = specs.get("inspection_id")

        if not extracted_text and insp_id:
            try:
                from papers.services.pdf_harvester import PdfInspectionService

                cached_insp = PdfInspectionService.get_inspection_data(insp_id)
                if cached_insp:
                    extracted_text = cached_insp.get("full_text", "") or ""
                    specs["extracted_text"] = extracted_text
                    if not specs.get("pdf_filename"):
                        specs["pdf_filename"] = cached_insp.get("filename", "")
                    if not specs.get("pdf_page_count") and cached_insp.get("page_count"):
                        specs["pdf_page_count"] = cached_insp.get("page_count")
                    paper.specifications = specs
                    paper.save(update_fields=["specifications"])
            except Exception as exc:
                logger.debug("Could not recover inspection text for paper %s: %s", paper.pk, exc)

        page_count = int(specs.get("pdf_page_count") or 0)
        if not page_count and extracted_text:
            markers = re.findall(r"---\s*\[Page\s+(\d+)(?:\s+OCR)?\]\s*---", extracted_text)
            if markers:
                page_count = max(int(m) for m in markers)
        return extracted_text, page_count

    @classmethod
    def start_job(
        cls,
        *,
        paper: Paper,
        user: Any,
        constraints_data: Dict[str, Any],
        spawn_thread: bool = True,
    ) -> PaperGenerationJob:
        from generation.services.llm_generation import LLMQuestionGenerationService

        extracted_text, total_pages = cls._resolve_extracted_text(paper)
        target_quantity = (
            constraints_data.get("total_question_count")
            or constraints_data.get("quantity")
            or paper.total_question_count
            or 5
        )
        mark_dist = constraints_data.get("mark_distribution") or []
        if mark_dist:
            target_quantity = sum(int(t.get("count", 0)) for t in mark_dist)

        llm_service = LLMQuestionGenerationService()
        chunks = llm_service._split_text_into_page_chunks(extracted_text, max_tokens_per_chunk=18000)
        planned = llm_service._plan_batches(
            {
                "mark_distribution": mark_dist,
                "attached_figures": (paper.specifications or {}).get("attached_diagrams", []),
            },
            int(target_quantity),
            page_chunks=chunks,
        )
        total_chunks = max(1, len(planned))

        # Convert Decimals cleanly for JSON persistence
        sanitized_constraints = dict(constraints_data)
        if sanitized_constraints.get("marks_per_question") is not None:
            sanitized_constraints["marks_per_question"] = float(sanitized_constraints["marks_per_question"])

        job = PaperGenerationJob.objects.create(
            paper=paper,
            created_by=user if getattr(user, "is_authenticated", False) else None,
            status=GenerationJobStatus.QUEUED,
            constraints=sanitized_constraints,
            total_pages=total_pages,
            total_chunks=total_chunks,
            completed_chunks=0,
            current_stage=f"Queued ({total_chunks} paced AI batch{'es' if total_chunks > 1 else ''})...",
            current_page_range=chunks[0]["label"] if chunks else "",
            eta_seconds=0,
        )

        if spawn_thread:
            worker = threading.Thread(
                target=cls.execute_job,
                args=(str(job.id),),
                daemon=True,
                name=f"AsyncPaperGen-{str(job.id)[:8]}",
            )
            worker.start()

        return job

    @classmethod
    def execute_job(cls, job_id: str) -> None:
        close_old_connections()
        acquired = False
        heartbeat_stop: threading.Event | None = None
        try:
            _GENERATION_SEMAPHORE.acquire()
            acquired = True

            job = PaperGenerationJob.objects.select_related("paper", "paper__chapter").filter(pk=job_id).first()
            if not job or job.status == GenerationJobStatus.CANCELLED:
                return

            def should_cancel() -> bool:
                return is_job_cancelled(PaperGenerationJob, job_id)

            paper = job.paper
            data = dict(job.constraints or {})
            extracted_text, total_pages = cls._resolve_extracted_text(paper)

            job.status = GenerationJobStatus.RUNNING
            job.started_at = timezone.now()
            job.total_pages = total_pages or job.total_pages
            job.current_stage = "Starting paced multi-page PDF question generation..."
            job.save(update_fields=["status", "started_at", "total_pages", "current_stage", "updated_at"])
            heartbeat_stop = start_job_heartbeat(
                PaperGenerationJob,
                job_id,
                interval_sec=45.0,
                thread_prefix="GenHB",
            )

            from generation.services.llm_generation import LLMQuestionGenerationService

            llm_service = LLMQuestionGenerationService()
            mark_dist = data.get("mark_distribution") or []
            target_quantity = (
                data.get("total_question_count")
                or data.get("quantity")
                or paper.total_question_count
                or 5
            )
            if mark_dist:
                target_quantity = sum(int(t.get("count", 0)) for t in mark_dist)

            llm_constraints = {
                "source_text": extracted_text,
                "inspection_id": (paper.specifications or {}).get("inspection_id"),
                "attached_figures": (paper.specifications or {}).get("attached_diagrams", []),
                "output_language": (
                    data.get("output_language")
                    or (paper.specifications or {}).get("output_language")
                    or "en"
                ),
                "difficulty": data.get("difficulty") or "MEDIUM",
                "question_type": data.get("question_type") or "ANY",
                "learner_level": data.get("learner_level") or "INTERMEDIATE",
                "marks_per_question": data.get("marks_per_question") or 2.0,
                "quantity": int(target_quantity),
                "total_marks": data.get("total_marks"),
                "mark_distribution": mark_dist,
                "difficulty_distribution": data.get("difficulty_distribution") or {},
            }

            def on_progress(info: Dict[str, Any]) -> None:
                if should_cancel():
                    return
                PaperGenerationJob.objects.filter(pk=job.pk).exclude(
                    status=GenerationJobStatus.CANCELLED
                ).update(
                    completed_chunks=int(info.get("completed_chunks", 0)),
                    total_chunks=max(1, int(info.get("total_chunks", job.total_chunks))),
                    current_page_range=str(info.get("page_range") or "")[:64],
                    current_stage=str(info.get("stage") or "")[:160],
                    questions_drafted=int(info.get("questions_drafted", 0)),
                    eta_seconds=int(info.get("eta_seconds", 0)),
                    updated_at=timezone.now(),
                )

            from content_ingestion.question_pool_service import (
                resolve_canonical_pdf_for_paper,
                resolve_questions_with_pool,
            )

            canon_doc = resolve_canonical_pdf_for_paper(paper)

            def _run_llm_async(req_constraints: Dict[str, Any]) -> List[Dict[str, Any]]:
                drafts = llm_service.generate_questions(
                    chapter=paper.chapter,
                    constraints=req_constraints,
                    progress_callback=on_progress,
                    paced=True,
                    paced_delay_sec=4.5,
                    should_cancel=should_cancel,
                )
                if should_cancel():
                    raise JobCancelledError("Cancelled by user.")
                return format_drafts_for_review(drafts, paper)

            formatted_questions, _pool_stats = resolve_questions_with_pool(
                canonical_pdf=canon_doc,
                constraints=llm_constraints,
                llm_generator_fn=_run_llm_async,
                default_qty=int(target_quantity),
                paper=paper,
            )

            if should_cancel():
                raise JobCancelledError("Cancelled by user.")
            job.refresh_from_db()
            if job.status == GenerationJobStatus.CANCELLED:
                return
            job.status = GenerationJobStatus.COMPLETED
            job.result_questions = formatted_questions
            job.questions_drafted = len(formatted_questions)
            job.completed_chunks = job.total_chunks
            job.current_stage = f"Completed: {len(formatted_questions)} questions ready for review."
            job.eta_seconds = 0
            job.completed_at = timezone.now()
            job.save()
        except JobCancelledError:
            logger.info("Async paper generation job %s cancelled cleanly by user.", job_id)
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
            logger.error("Async paper generation job %s failed: %s", job_id, exc, exc_info=True)
            try:
                PaperGenerationJob.objects.filter(pk=job_id).update(
                    status=GenerationJobStatus.FAILED,
                    error_message=str(exc)[:500],
                    current_stage="Generation failed.",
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
