"""
Disk-Backed, Ultra-Low-RAM Print Pack (.zip) Export Service & Async Runner.

Designed specifically for ~100 MB free RAM containers on Render:
- Generates each PDF/DOCX one at a time onto temporary disk storage and streams directly
  into an on-disk ZIP file (`zipfile.ZipFile(disk_path, "w")`), never holding a
  full multi-set ZIP buffer inside Python memory.
- Shares one decoded/resized diagram image cache folder across all sets in a batch.
- Runs heavy multi-set exports in a serialized background thread (`_EXPORT_LOCK`) with
  live progress tracking and cancellation support (`PaperExportJob`).
"""

from __future__ import annotations

import gc
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from django.db import close_old_connections
from django.utils import timezone

from papers.docx_export import ExamPaperDocxService
from papers.models import GenerationJobStatus, Paper, PaperExportJob, PaperVersion
from papers.pdf_export import (
    ExamPaperPdfService,
    build_paper_export_filename,
    format_friendly_version_name,
)
from papers.services.job_utils import JobCancelledError, start_job_heartbeat
from users.tiers import get_proficiency_label

logger = logging.getLogger(__name__)

# Serialize bulk print-pack generation on single-instance Render containers so concurrent
# exports never compete for limited container RAM.
_EXPORT_SERIAL_LOCK = threading.Lock()
_EXPORT_TTL_SECONDS = 25 * 60


def cleanup_expired_export_files(ttl_seconds: int = _EXPORT_TTL_SECONDS) -> int:
    """Remove abandoned qgs_pack_*.zip files older than ttl_seconds from temp storage."""
    tmp_root = tempfile.gettempdir()
    cutoff = time.time() - ttl_seconds
    removed = 0
    try:
        for entry in os.listdir(tmp_root):
            if entry.startswith("qgs_pack_") and entry.endswith(".zip"):
                full_p = os.path.join(tmp_root, entry)
                try:
                    if os.path.getmtime(full_p) < cutoff:
                        os.remove(full_p)
                        removed += 1
                except OSError:
                    pass
    except Exception:
        pass
    return removed


def build_print_pack_zip_to_disk(
    *,
    paper: Paper,
    versions: List[PaperVersion],
    export_format: str = "pdf",
    include_keys: bool = True,
    lines_per_mark: int = 2,
    line_style: str = "dotted",
    dest_zip_path: Optional[str] = None,
    job_id_hint: str = "",
    should_cancel: Optional[Any] = None,
    progress_callback: Optional[Any] = None,
) -> Tuple[str, str, int]:
    """
    Build a structured ZIP of PDF or DOCX question papers (+ optional answer keys)
    directly on disk without buffering all sets in RAM.

    Returns `(zip_path, zip_filename, total_files_written)`.
    """
    cleanup_expired_export_files()

    fmt = "docx" if str(export_format).lower().strip() == "docx" else "pdf"
    docx_svc = ExamPaperDocxService()
    clean_title = docx_svc.clean_paper_title(paper.title, subjects=paper.subjects)
    safe_title = re.sub(r"[^a-zA-Z0-9_\-]+", "_", clean_title).strip("_")
    safe_title = re.sub(r"_+", "_", safe_title) or "Exam"

    suffix_tag = "_PDF_Print_Pack.zip" if fmt == "pdf" else "_Word_Print_Pack.zip"
    zip_filename = f"{safe_title}{suffix_tag}"

    if dest_zip_path:
        zip_path = dest_zip_path
    else:
        tag = re.sub(r"[^a-zA-Z0-9_-]", "", job_id_hint)[:16] or "sync"
        fd, zip_path = tempfile.mkstemp(prefix=f"qgs_pack_{tag}_", suffix=".zip")
        os.close(fd)

    asset_dir = tempfile.mkdtemp(prefix="qgs_pack_assets_") if fmt == "pdf" else None
    diagram_cache: Dict[str, Any] = {}
    pdf_svc = (
        ExamPaperPdfService(asset_dir=asset_dir, diagram_cache=diagram_cache)
        if fmt == "pdf"
        else None
    )

    total_expected = len(versions) * (2 if include_keys else 1)
    files_done = 0

    try:
        with _EXPORT_SERIAL_LOCK:
            with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                for idx, ver in enumerate(versions, start=1):
                    if should_cancel and should_cancel():
                        raise JobCancelledError("Export cancelled by user.")

                    if ver.proficiency_tier is not None:
                        safe_label = re.sub(
                            r"[^a-zA-Z0-9]+", "_", get_proficiency_label(ver.proficiency_tier)
                        ).strip("_")
                        folder = f"Tier_{int(ver.proficiency_tier):02d}_{safe_label}"
                    else:
                        folder = "Exam_Sets"

                    friendly_name, friendly_slug = format_friendly_version_name(
                        ver.version_label,
                        proficiency_tier=ver.proficiency_tier,
                        proficiency_label=ver.proficiency_label,
                        variant_index=ver.variant_index,
                    )

                    if fmt == "pdf":
                        assert pdf_svc is not None
                        _, pdf_paper_name = build_paper_export_filename(
                            paper.title,
                            ver.version_label,
                            subjects=paper.subjects,
                            target="paper",
                            ext="pdf",
                            proficiency_tier=ver.proficiency_tier,
                            proficiency_label=ver.proficiency_label,
                            variant_index=ver.variant_index,
                        )
                        fd_p, tmp_p = tempfile.mkstemp(prefix="qgs_item_p_", suffix=".pdf")
                        os.close(fd_p)
                        try:
                            pdf_svc.generate_student_paper_to_file(
                                ver,
                                tmp_p,
                                lines_per_mark=lines_per_mark,
                                line_style=line_style,
                            )
                            zf.write(tmp_p, arcname=f"{folder}/{pdf_paper_name}")
                        finally:
                            if os.path.exists(tmp_p):
                                try:
                                    os.remove(tmp_p)
                                except OSError:
                                    pass
                        files_done += 1
                        if progress_callback:
                            progress_callback(files_done, total_expected, f"Bundled {friendly_name} Paper ({idx}/{len(versions)})", zip_path)

                        if include_keys:
                            if should_cancel and should_cancel():
                                raise JobCancelledError("Export cancelled by user.")
                            _, pdf_key_name = build_paper_export_filename(
                                paper.title,
                                ver.version_label,
                                subjects=paper.subjects,
                                target="answer-key",
                                ext="pdf",
                                proficiency_tier=ver.proficiency_tier,
                                proficiency_label=ver.proficiency_label,
                                variant_index=ver.variant_index,
                            )
                            fd_k, tmp_k = tempfile.mkstemp(prefix="qgs_item_k_", suffix=".pdf")
                            os.close(fd_k)
                            try:
                                pdf_svc.generate_answer_key_to_file(ver, tmp_k)
                                zf.write(tmp_k, arcname=f"{folder}/{pdf_key_name}")
                            finally:
                                if os.path.exists(tmp_k):
                                    try:
                                        os.remove(tmp_k)
                                    except OSError:
                                        pass
                            files_done += 1
                            if progress_callback:
                                progress_callback(files_done, total_expected, f"Bundled {friendly_name} Key ({idx}/{len(versions)})", zip_path)
                    else:
                        paper_buf = docx_svc.generate_student_paper(
                            version=ver,
                            lines_per_mark=lines_per_mark,
                            line_style=line_style,
                        )
                        zf.writestr(
                            f"{folder}/{safe_title}_{friendly_slug}_Question_Paper.docx",
                            paper_buf.getvalue(),
                        )
                        paper_buf.close()
                        del paper_buf
                        files_done += 1
                        if progress_callback:
                            progress_callback(files_done, total_expected, f"Bundled {friendly_name} DOCX ({idx}/{len(versions)})", zip_path)

                        if include_keys:
                            if should_cancel and should_cancel():
                                raise JobCancelledError("Export cancelled by user.")
                            key_buf = docx_svc.generate_answer_key(ver)
                            zf.writestr(
                                f"{folder}/{safe_title}_{friendly_slug}_Answer_Key.docx",
                                key_buf.getvalue(),
                            )
                            key_buf.close()
                            del key_buf
                            files_done += 1
                            if progress_callback:
                                progress_callback(files_done, total_expected, f"Bundled {friendly_name} Key DOCX ({idx}/{len(versions)})", zip_path)

                    if idx % 2 == 0:
                        gc.collect()

        gc.collect()
        return zip_path, zip_filename, files_done
    except Exception:
        if not dest_zip_path and os.path.exists(zip_path):
            try:
                os.remove(zip_path)
            except OSError:
                pass
        raise
    finally:
        if asset_dir and os.path.isdir(asset_dir):
            shutil.rmtree(asset_dir, ignore_errors=True)
        diagram_cache.clear()


class AsyncPackExportRunner:
    """
    Launches background threads for low-memory disk-backed Print Pack (.zip) creation
    and cleanly manages cancellation and cleanup.
    """

    @staticmethod
    def start_job(
        *,
        paper: Paper,
        user: Any,
        versions: List[PaperVersion],
        export_format: str = "pdf",
        include_keys: bool = True,
        lines_per_mark: int = 2,
        line_style: str = "dotted",
    ) -> PaperExportJob:
        cleanup_expired_export_files()
        fmt = "docx" if str(export_format).lower().strip() == "docx" else "pdf"
        v_ids = [v.id for v in versions]
        total_items = max(1, len(v_ids) * (2 if include_keys else 1))

        job = PaperExportJob.objects.create(
            paper=paper,
            created_by=user if getattr(user, "is_authenticated", False) else None,
            status=GenerationJobStatus.QUEUED,
            export_format=fmt,
            include_keys=include_keys,
            lines_per_mark=lines_per_mark,
            line_style=line_style,
            version_ids=v_ids,
            total_items=total_items,
            completed_items=0,
            current_stage=f"Queued {len(v_ids)} set(s) ({fmt.upper()})...",
        )

        worker = threading.Thread(
            target=AsyncPackExportRunner.execute_job,
            args=(str(job.id),),
            daemon=True,
            name=f"PackExport-{str(job.id)[:8]}",
        )
        worker.start()
        return job

    @staticmethod
    def execute_job(job_id: str) -> None:
        close_old_connections()
        job = None
        heartbeat_stop = None
        dest_zip_path = ""
        try:
            job = PaperExportJob.objects.select_related("paper", "created_by").get(pk=job_id)
            if job.status == GenerationJobStatus.CANCELLED:
                return

            job.status = GenerationJobStatus.RUNNING
            job.started_at = timezone.now()
            job.current_stage = f"Preparing {len(job.version_ids)} set(s) ({job.export_format.upper()})..."
            job.save(update_fields=["status", "started_at", "current_stage", "updated_at"])

            heartbeat_stop = start_job_heartbeat(
                PaperExportJob,
                job_id,
                interval_sec=35.0,
                thread_prefix="ExportHB",
            )

            v_ids = list(job.version_ids or [])
            versions_by_id = {
                v.id: v
                for v in PaperVersion.objects.filter(paper=job.paper, id__in=v_ids).select_related("paper", "paper__school")
            }
            ordered_versions = [versions_by_id[vid] for vid in v_ids if vid in versions_by_id]
            if not ordered_versions:
                raise ValueError("No matching paper versions found to export.")

            tag = re.sub(r"[^a-zA-Z0-9_-]", "", str(job.id))[:16]
            fd, dest_zip_path = tempfile.mkstemp(prefix=f"qgs_pack_{tag}_", suffix=".zip")
            os.close(fd)

            def _should_cancel() -> bool:
                return PaperExportJob.objects.filter(pk=job_id, status=GenerationJobStatus.CANCELLED).exists()

            last_update_at = [0.0]

            def _on_progress(done_cnt: int, tot_cnt: int, stage_msg: str, zpath: str) -> None:
                now_t = time.monotonic()
                if done_cnt < tot_cnt and (now_t - last_update_at[0]) < 0.7:
                    return
                last_update_at[0] = now_t
                cur_size = os.path.getsize(zpath) if (zpath and os.path.exists(zpath)) else 0
                PaperExportJob.objects.filter(pk=job_id).exclude(
                    status=GenerationJobStatus.CANCELLED
                ).update(
                    completed_items=done_cnt,
                    total_items=tot_cnt,
                    current_stage=stage_msg[:180],
                    file_size_bytes=cur_size,
                    updated_at=timezone.now(),
                )

            zip_path, zip_filename, files_written = build_print_pack_zip_to_disk(
                paper=job.paper,
                versions=ordered_versions,
                export_format=job.export_format,
                include_keys=job.include_keys,
                lines_per_mark=job.lines_per_mark,
                line_style=job.line_style,
                dest_zip_path=dest_zip_path,
                job_id_hint=str(job.id),
                should_cancel=_should_cancel,
                progress_callback=_on_progress,
            )

            if _should_cancel():
                raise JobCancelledError("Cancelled by user.")

            final_size = os.path.getsize(zip_path) if os.path.exists(zip_path) else 0
            updated = PaperExportJob.objects.filter(pk=job_id).exclude(
                status=GenerationJobStatus.CANCELLED
            ).update(
                status=GenerationJobStatus.COMPLETED,
                completed_items=files_written,
                total_items=max(1, files_written),
                current_stage=f"Ready! {len(ordered_versions)} set(s) bundled into ZIP.",
                file_path=zip_path,
                filename=zip_filename,
                file_size_bytes=final_size,
                completed_at=timezone.now(),
                updated_at=timezone.now(),
            )
            if not updated and os.path.exists(zip_path):
                try:
                    os.remove(zip_path)
                except OSError:
                    pass
        except JobCancelledError:
            if dest_zip_path and os.path.exists(dest_zip_path):
                try:
                    os.remove(dest_zip_path)
                except OSError:
                    pass
            PaperExportJob.objects.filter(pk=job_id).update(
                status=GenerationJobStatus.CANCELLED,
                current_stage="Export cancelled by user.",
                completed_at=timezone.now(),
                updated_at=timezone.now(),
            )
        except Exception as exc:
            logger.exception(f"AsyncPackExportRunner failed for job {job_id}: {exc}")
            if dest_zip_path and os.path.exists(dest_zip_path):
                try:
                    os.remove(dest_zip_path)
                except OSError:
                    pass
            if job is not None:
                PaperExportJob.objects.filter(pk=job_id).exclude(
                    status=GenerationJobStatus.CANCELLED
                ).update(
                    status=GenerationJobStatus.FAILED,
                    error_message=str(exc)[:1000],
                    current_stage="Export failed.",
                    completed_at=timezone.now(),
                    updated_at=timezone.now(),
                )
        finally:
            if heartbeat_stop is not None:
                heartbeat_stop.set()
            close_old_connections()
