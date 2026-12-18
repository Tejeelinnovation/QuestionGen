"""
Async RAM-Safe PDF Inspection Runner (Step 1).

Streams uploaded PDFs to temporary disk storage (`file_obj.chunks()`), returns
HTTP 202 immediately, and scans EVERY page (digital, scanned, or 100+ page
handwritten notes) in the background with `pymupdf.TOOLS.store_shrink(100)`
after every page and Gemini RPM pacing.
"""

from __future__ import annotations

import gc
import logging
import os
import tempfile
import threading
from datetime import timedelta
from typing import Any, Dict

import pymupdf
from django.db import close_old_connections
from django.utils import timezone

from papers.models import GenerationJobStatus, PdfInspectionJob
from papers.services.job_utils import JobCancelledError, is_job_cancelled, start_job_heartbeat

logger = logging.getLogger(__name__)

_INSPECT_SEMAPHORE = threading.Semaphore(1)
_STALE_MINUTES = 6


def stream_upload_to_tempfile(file_obj: Any) -> str:
    """Write an uploaded Django file to disk chunk-by-chunk with minimal RAM footprint."""
    tmp = tempfile.NamedTemporaryFile(prefix="qgs_upload_", suffix=".pdf", delete=False)
    try:
        if hasattr(file_obj, "chunks"):
            for chunk in file_obj.chunks():
                tmp.write(chunk)
        else:
            tmp.write(file_obj.read())
        tmp.flush()
        return tmp.name
    finally:
        tmp.close()


def serialize_inspection_job(job: PdfInspectionJob, *, include_result: bool = False) -> Dict[str, Any]:
    """Serialize PdfInspectionJob and detect dead worker restarts cleanly."""
    if job.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING):
        stale_cutoff = timezone.now() - timedelta(minutes=_STALE_MINUTES)
        waiting_behind_active = (
            job.status == GenerationJobStatus.QUEUED
            and PdfInspectionJob.objects.filter(status=GenerationJobStatus.RUNNING)
            .exclude(pk=job.pk)
            .exists()
        )
        if not waiting_behind_active and job.updated_at and job.updated_at < stale_cutoff:
            job.status = GenerationJobStatus.FAILED
            job.error_message = (
                "PDF scan was interrupted (server restart). Please re-upload your PDF to try again."
            )
            job.completed_at = timezone.now()
            job.eta_seconds = 0
            job.save(update_fields=["status", "error_message", "completed_at", "eta_seconds", "updated_at"])

    payload: Dict[str, Any] = {
        "job_id": str(job.id),
        "filename": job.filename,
        "status": job.status,
        "total_pages": job.total_pages,
        "processed_pages": job.processed_pages,
        "figures_found": job.figures_found,
        "ocr_pages_count": job.ocr_pages_count,
        "current_stage": job.current_stage,
        "eta_seconds": job.eta_seconds,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }
    if include_result and job.status == GenerationJobStatus.COMPLETED:
        payload["result"] = job.result_payload or {}
    return payload


class AsyncPdfInspectionRunner:
    """Runs full-document RAM-safe inspection in background for 1-150+ page PDFs."""

    @classmethod
    def _quick_probe(cls, file_path: str) -> tuple[int, bool]:
        """Inspect page count and sample first 3 pages in < 0.2s without holding RAM."""
        doc = pymupdf.open(file_path)
        try:
            total_pages = len(doc)
            sample_words = 0
            for idx in range(min(3, total_pages)):
                sample_words += len((doc[idx].get_text("text") or "").split())
            is_scanned_likely = total_pages > 0 and (sample_words < 40)
            return total_pages, is_scanned_likely
        finally:
            doc.close()
            try:
                pymupdf.TOOLS.store_shrink(100)
            except Exception:
                pass
            gc.collect()

    @classmethod
    def start_job(
        cls,
        *,
        file_obj: Any,
        user: Any,
        spawn_thread: bool = True,
    ) -> tuple[PdfInspectionJob, str]:
        temp_path = stream_upload_to_tempfile(file_obj)
        filename = getattr(file_obj, "name", "document.pdf")
        try:
            total_pages, is_scanned_likely = cls._quick_probe(temp_path)
        except Exception:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass
            raise

        job = PdfInspectionJob.objects.create(
            created_by=user if getattr(user, "is_authenticated", False) else None,
            filename=filename[:255],
            status=GenerationJobStatus.QUEUED,
            total_pages=total_pages,
            processed_pages=0,
            current_stage=(
                f"Queued full scan of {total_pages} page(s)"
                + (" (Handwritten/Scanned OCR + Diagrams)..." if is_scanned_likely else "...")
            ),
            eta_seconds=0,
        )

        if spawn_thread:
            worker = threading.Thread(
                target=cls.execute_job,
                args=(str(job.id), temp_path),
                daemon=True,
                name=f"AsyncPdfInspect-{str(job.id)[:8]}",
            )
            worker.start()

        return job, temp_path

    @classmethod
    def execute_job(cls, job_id: str, temp_path: str) -> None:
        close_old_connections()
        acquired = False
        heartbeat_stop: threading.Event | None = None
        try:
            _INSPECT_SEMAPHORE.acquire()
            acquired = True

            job = PdfInspectionJob.objects.filter(pk=job_id).first()
            if not job or job.status == GenerationJobStatus.CANCELLED:
                return

            def should_cancel() -> bool:
                return is_job_cancelled(PdfInspectionJob, job_id)

            job.status = GenerationJobStatus.RUNNING
            job.started_at = timezone.now()
            job.current_stage = f"Starting page-by-page scan (0/{job.total_pages})..."
            job.save(update_fields=["status", "started_at", "current_stage", "updated_at"])
            heartbeat_stop = start_job_heartbeat(
                PdfInspectionJob,
                job_id,
                interval_sec=45.0,
                thread_prefix="InspectHB",
            )

            def on_progress(info: Dict[str, Any]) -> None:
                if should_cancel():
                    return
                PdfInspectionJob.objects.filter(pk=job.pk).exclude(
                    status=GenerationJobStatus.CANCELLED
                ).update(
                    processed_pages=int(info.get("processed_pages", 0)),
                    total_pages=max(1, int(info.get("total_pages", job.total_pages))),
                    figures_found=int(info.get("figures_found", 0)),
                    ocr_pages_count=int(info.get("ocr_pages_count", 0)),
                    current_stage=str(info.get("stage") or "")[:180],
                    eta_seconds=int(info.get("eta_seconds", 0)),
                    updated_at=timezone.now(),
                )

            from papers.services.pdf_harvester import PdfInspectionService

            summary = PdfInspectionService.inspect_pdf(
                file_path=temp_path,
                filename=job.filename,
                full_scan=True,
                progress_callback=on_progress,
                paced_vision=True,
                pace_delay_sec=4.2,
                should_cancel=should_cancel,
            )

            if should_cancel():
                raise JobCancelledError("Cancelled by user.")

            # Sync extracted paper PDF into CanonicalPdfDocument + Data Ingestion (Super-Admin-only visibility)
            try:
                from content_ingestion.canonical_service import (
                    compute_file_sha256,
                    extract_page_signatures_from_pdf,
                    sync_paper_inspection_to_canonical_and_ingestion,
                )

                file_sha = compute_file_sha256(file_path=temp_path)
                page_sigs = extract_page_signatures_from_pdf(temp_path)
                canonical_doc, _ing_job = sync_paper_inspection_to_canonical_and_ingestion(
                    inspection_job=job,
                    summary=summary,
                    file_sha256=file_sha,
                    page_signatures=page_sigs,
                    user=job.created_by,
                )
                if canonical_doc:
                    summary["canonical_pdf_id"] = str(canonical_doc.id)
                    summary["file_sha256"] = file_sha
                    insp_id = summary.get("inspection_id")
                    if insp_id:
                        from django.core.cache import cache as dj_cache
                        if insp_id in PdfInspectionService._inspection_cache:
                            PdfInspectionService._inspection_cache[insp_id]["canonical_pdf_id"] = str(canonical_doc.id)
                            PdfInspectionService._inspection_cache[insp_id]["file_sha256"] = file_sha
                        cached_bundle = dj_cache.get(f"pdf_inspection_{insp_id}")
                        if isinstance(cached_bundle, dict):
                            cached_bundle["canonical_pdf_id"] = str(canonical_doc.id)
                            cached_bundle["file_sha256"] = file_sha
                            dj_cache.set(f"pdf_inspection_{insp_id}", cached_bundle, timeout=3600)
            except Exception as sync_err:
                logger.warning("Failed to sync inspected paper PDF to canonical store: %s", sync_err)

            job.refresh_from_db()
            if job.status == GenerationJobStatus.CANCELLED:
                return
            job.status = GenerationJobStatus.COMPLETED
            job.processed_pages = summary.get("page_count", job.total_pages)
            job.figures_found = summary.get("figure_count", 0)
            job.current_stage = (
                f"Completed: {summary.get('page_count', 0)} pages & "
                f"{summary.get('figure_count', 0)} figures extracted."
            )
            job.eta_seconds = 0
            job.result_payload = summary
            job.completed_at = timezone.now()
            job.save()
        except JobCancelledError:
            logger.info("Async PDF inspection job %s cancelled cleanly by user.", job_id)
            try:
                PdfInspectionJob.objects.filter(pk=job_id).update(
                    status=GenerationJobStatus.CANCELLED,
                    current_stage="PDF scan cancelled by user.",
                    eta_seconds=0,
                    completed_at=timezone.now(),
                    updated_at=timezone.now(),
                )
            except Exception:
                pass
        except Exception as exc:
            logger.error("Async PDF inspection job %s failed: %s", job_id, exc, exc_info=True)
            try:
                PdfInspectionJob.objects.filter(pk=job_id).update(
                    status=GenerationJobStatus.FAILED,
                    error_message=str(exc)[:500],
                    current_stage="PDF scan failed.",
                    eta_seconds=0,
                    completed_at=timezone.now(),
                    updated_at=timezone.now(),
                )
            except Exception:
                pass
        finally:
            if heartbeat_stop is not None:
                heartbeat_stop.set()
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass
            if acquired:
                _INSPECT_SEMAPHORE.release()
            gc.collect()
            close_old_connections()
