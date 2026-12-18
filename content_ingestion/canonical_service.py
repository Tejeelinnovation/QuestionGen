"""
Canonical PDF Deduplication & Cross-Pipeline Sync Service (Phase 1).

Bridges Data Ingestion (`content_ingestion`) and Paper Creation (`papers`) via
`CanonicalPdfDocument` and `PageFingerprint`:
- Computes streaming SHA-256 file hashes without RAM spikes.
- Computes normalized per-page fingerprints (`text_hash` + `page_hash`) for O(1)
  indexed partial-diff lookups across 100,000+ PDFs.
- Syncs completed Paper Creation PDF inspections into Data Ingestion (`PAPER_CREATION`
  origin, `COMPLETED` status) without re-running the GitHub extraction worker.
- Syncs completed Data Ingestion jobs into `CanonicalPdfDocument` so Paper Creation
  can reuse already-extracted text and Google Drive diagrams.
"""

from __future__ import annotations

import gc
import hashlib
import logging
import os
import re
from typing import Any, Dict, List, Optional

import pymupdf
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import (
    CanonicalPdfDocument,
    DocumentKind,
    ExtractedChapter,
    ExtractedItem,
    ExtractedPage,
    GranularityDetected,
    IngestionJob,
    IngestionSourceOrigin,
    ItemType,
    JobStatus,
    PageFingerprint,
)

logger = logging.getLogger(__name__)


def compute_file_sha256(file_path: Optional[str] = None, file_bytes: Optional[bytes] = None) -> str:
    """Compute SHA-256 hex digest via 64 KB streaming chunks (zero RAM spike)."""
    hasher = hashlib.sha256()
    if file_path and os.path.exists(file_path):
        with open(file_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    if file_bytes is not None:
        hasher.update(file_bytes)
        return hasher.hexdigest()
    return ""


def normalize_page_text_for_hash(raw_text: str) -> str:
    """Normalize text for deterministic content hashing across trivial re-saves."""
    cleaned = re.sub(r"---\s*\[Page\s+\d+(?:\s+OCR)?\]\s*---", " ", raw_text or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned


def compute_text_sha256(raw_text: str) -> str:
    norm = normalize_page_text_for_hash(raw_text)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def extract_page_signatures_from_pdf(file_path: str) -> List[Dict[str, Any]]:
    """
    Extract lightweight per-page hashes (`text_hash`, `page_hash`) from a PDF file
    using streaming PyMuPDF store shrink to keep RAM bounded.
    """
    if not file_path or not os.path.exists(file_path):
        return []

    signatures: List[Dict[str, Any]] = []
    doc = pymupdf.open(file_path)
    try:
        for idx in range(len(doc)):
            page = doc[idx]
            try:
                raw_text = page.get_text("text") or ""
                norm_text = normalize_page_text_for_hash(raw_text)
                text_hash = hashlib.sha256(norm_text.encode("utf-8")).hexdigest()

                # Include embedded image sizes/dimensions so diagram-only edits change page_hash
                img_parts: List[str] = []
                try:
                    for img_info in page.get_images(full=True):
                        # img_info tuple: (xref, smask, width, height, bpc, colorspace, ...)
                        w = img_info[2] if len(img_info) > 2 else 0
                        h = img_info[3] if len(img_info) > 3 else 0
                        bpc = img_info[4] if len(img_info) > 4 else 0
                        img_parts.append(f"{w}x{h}:{bpc}")
                except Exception:
                    pass
                img_sig = "|".join(sorted(img_parts))
                page_payload = f"{norm_text}||{img_sig}"
                page_hash = hashlib.sha256(page_payload.encode("utf-8")).hexdigest()

                signatures.append({
                    "page_number": idx + 1,
                    "text_hash": text_hash,
                    "page_hash": page_hash,
                    "raw_text": raw_text,
                })
            finally:
                page = None
                try:
                    pymupdf.TOOLS.store_shrink(100)
                except Exception:
                    pass
    finally:
        doc.close()
        gc.collect()

    return signatures


def _split_full_text_by_page(full_text: str, total_pages: int) -> Dict[int, str]:
    """Parse `--- [Page N] ---` / `--- [Page N OCR] ---` sections from Paper full_text."""
    by_page: Dict[int, str] = {}
    if not full_text:
        return by_page

    pattern = re.compile(r"---\s*\[Page\s+(\d+)(?:\s+OCR)?\]\s*---", re.IGNORECASE)
    matches = list(pattern.finditer(full_text))
    if not matches:
        if total_pages <= 1:
            by_page[1] = full_text.strip()
        return by_page

    for i, m in enumerate(matches):
        page_num = int(m.group(1))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(full_text)
        chunk = full_text[start:end].strip()
        if chunk:
            by_page[page_num] = chunk
    return by_page


def sync_paper_inspection_to_canonical_and_ingestion(
    *,
    inspection_job: Any,
    summary: Dict[str, Any],
    file_sha256: str,
    page_signatures: List[Dict[str, Any]],
    user: Any,
) -> tuple[Optional[CanonicalPdfDocument], Optional[IngestionJob]]:
    """
    Persist a completed Paper-Creation PDF inspection into:
    1) `CanonicalPdfDocument` + `PageFingerprint` (shared global record)
    2) A `COMPLETED` `IngestionJob` (`source_origin=PAPER_CREATION`) so Super Admin
       sees the PDF in Data Ingestion without re-running the GitHub worker.
    """
    if not file_sha256:
        return None, None

    filename = summary.get("filename") or getattr(inspection_job, "filename", "document.pdf")
    clean_title = (
        summary.get("detected_title")
        or os.path.splitext(os.path.basename(filename))[0].replace("_", " ").strip()
        or "Paper PDF"
    )[:255]
    subject = (summary.get("detected_subject") or "")[:120]
    full_text = summary.get("full_text") or summary.get("extracted_text") or ""
    page_count = int(summary.get("page_count") or len(page_signatures) or 1)
    word_count = int(summary.get("word_count") or len(full_text.split()))
    detected_figures = list(summary.get("detected_figures") or summary.get("figures") or [])

    # Strip heavy base64 thumbnails before long-term JSON persistence? Keep lightweight thumbnail_b64
    # only if no Drive URL yet, or normalize keys cleanly.
    figs_by_page: Dict[int, List[Dict[str, Any]]] = {}
    canonical_diagrams: List[Dict[str, Any]] = []
    for fig in detected_figures:
        p_num = int(fig.get("page_number") or 1)
        fig_entry = {
            "figure_id": fig.get("figure_id", ""),
            "page_number": p_num,
            "width": fig.get("width", 0),
            "height": fig.get("height", 0),
            "caption": fig.get("caption", ""),
            "image_url": fig.get("image_url") or (f"/api/papers/diagram-asset/{fig.get('figure_id')}/" if fig.get("figure_id") else ""),
            "drive_file_id": fig.get("drive_file_id", ""),
            "web_view_link": fig.get("web_view_link", ""),
        }
        figs_by_page.setdefault(p_num, []).append(fig_entry)
        canonical_diagrams.append(fig_entry)

    page_text_map = _split_full_text_by_page(full_text, page_count)

    with transaction.atomic():
        canonical_doc = CanonicalPdfDocument.objects.filter(file_sha256=file_sha256).first()
        if not canonical_doc:
            try:
                canonical_doc = CanonicalPdfDocument.objects.create(
                    file_sha256=file_sha256,
                    title=clean_title,
                    subject=subject,
                    total_pages=page_count,
                    word_count=word_count,
                    full_text=full_text,
                    diagrams_json=canonical_diagrams,
                    source_origin=IngestionSourceOrigin.PAPER_CREATION,
                    is_fully_extracted=True,
                    metadata={
                        "filename": filename,
                        "inspection_id": summary.get("inspection_id", ""),
                    },
                )
            except IntegrityError:
                canonical_doc = CanonicalPdfDocument.objects.get(file_sha256=file_sha256)
        else:
            # Enrich canonical doc if previously incomplete
            updated_fields: List[str] = []
            if not canonical_doc.full_text and full_text:
                canonical_doc.full_text = full_text
                updated_fields.append("full_text")
            if not canonical_doc.diagrams_json and canonical_diagrams:
                canonical_doc.diagrams_json = canonical_diagrams
                updated_fields.append("diagrams_json")
            if not canonical_doc.is_fully_extracted and full_text:
                canonical_doc.is_fully_extracted = True
                updated_fields.append("is_fully_extracted")
            if updated_fields:
                canonical_doc.save(update_fields=updated_fields + ["updated_at"])

        # Populate PageFingerprint rows if not already present
        existing_fp_pages = set(
            PageFingerprint.objects.filter(canonical_pdf=canonical_doc).values_list("page_number", flat=True)
        )
        sig_by_page = {int(s["page_number"]): s for s in page_signatures}
        fps_to_create: List[PageFingerprint] = []
        for p_num in range(1, page_count + 1):
            if p_num in existing_fp_pages:
                continue
            sig = sig_by_page.get(p_num, {})
            p_raw = page_text_map.get(p_num) or sig.get("raw_text") or ""
            t_hash = sig.get("text_hash") or compute_text_sha256(p_raw)
            p_hash = sig.get("page_hash") or t_hash
            p_figs = figs_by_page.get(p_num, [])
            sections: List[Dict[str, Any]] = []
            if p_raw:
                sections.append({"type": "PARAGRAPH", "heading": "", "text": p_raw})
            for pf in p_figs:
                sections.append({
                    "type": "DIAGRAM",
                    "heading": pf.get("caption") or f"Figure (Page {p_num})",
                    "text": "",
                    "image_path": pf.get("web_view_link") or pf.get("image_url") or "",
                    "image_caption": pf.get("caption") or "",
                })
            fps_to_create.append(
                PageFingerprint(
                    canonical_pdf=canonical_doc,
                    page_number=p_num,
                    page_hash=p_hash,
                    text_hash=t_hash,
                    raw_text=p_raw,
                    structured_content=sections,
                    diagrams_json=p_figs,
                )
            )
        if fps_to_create:
            PageFingerprint.objects.bulk_create(fps_to_create, ignore_conflicts=True)

        # Link inspection_job -> canonical_doc
        if inspection_job is not None:
            inspection_job.file_sha256 = file_sha256
            inspection_job.canonical_pdf = canonical_doc
            inspection_job.save(update_fields=["file_sha256", "canonical_pdf", "updated_at"])

        # Ensure an IngestionJob exists so Super Admin can view it in Data Ingestion
        existing_ing_job = (
            IngestionJob.objects.filter(canonical_pdf=canonical_doc, status=JobStatus.COMPLETED)
            .order_by("id")
            .first()
        )
        if existing_ing_job:
            if not canonical_doc.primary_ingestion_job_id:
                canonical_doc.primary_ingestion_job = existing_ing_job
                canonical_doc.save(update_fields=["primary_ingestion_job", "updated_at"])
            return canonical_doc, existing_ing_job

        uploader = user if (user and getattr(user, "is_authenticated", False)) else None
        school = getattr(uploader, "school", None) if uploader else None

        ing_job = IngestionJob.objects.create(
            uploaded_by=uploader,
            school=school,
            source_origin=IngestionSourceOrigin.PAPER_CREATION,
            file_sha256=file_sha256,
            canonical_pdf=canonical_doc,
            title=clean_title,
            subject=subject or None,
            document_kind=DocumentKind.WORKSHEET_OR_EXAM,
            granularity=GranularityDetected.CHAPTER if page_count > 1 else GranularityDetected.TOPIC,
            status=JobStatus.COMPLETED,
            total_pages=page_count,
            processed_pages=page_count,
            current_stage=f"Synced from Paper Creation ({page_count} pages, {len(canonical_diagrams)} figures)",
            table_of_contents=[{
                "chapter_number": 1,
                "title": clean_title,
                "start_page": 1,
                "end_page": page_count,
            }],
            metadata={
                "extraction_engine": "Paper Creation Inspector",
                "source_origin": IngestionSourceOrigin.PAPER_CREATION,
                "filename": filename,
                "word_count": word_count,
                "figure_count": len(canonical_diagrams),
                "inspection_id": summary.get("inspection_id", ""),
            },
        )

        ch_obj = ExtractedChapter.objects.create(
            job=ing_job,
            chapter_number=1,
            title=clean_title,
            start_page=1,
            end_page=page_count,
            summary=f"Extracted during paper creation ({word_count} words, {len(canonical_diagrams)} figures).",
        )

        fps_all = list(PageFingerprint.objects.filter(canonical_pdf=canonical_doc).order_by("page_number"))
        pages_to_create: List[ExtractedPage] = []
        for fp in fps_all:
            pages_to_create.append(
                ExtractedPage(
                    job=ing_job,
                    chapter=ch_obj,
                    page_number=fp.page_number,
                    layout_type="SINGLE_COLUMN",
                    raw_text=fp.raw_text,
                    structured_content=fp.structured_content,
                )
            )
        created_pages = ExtractedPage.objects.bulk_create(pages_to_create)

        items_to_create: List[ExtractedItem] = []
        for pg in created_pages:
            for sec in pg.structured_content or []:
                raw_type = sec.get("type", "PARAGRAPH")
                item_type = raw_type if raw_type in ItemType.values else ItemType.PARAGRAPH
                items_to_create.append(
                    ExtractedItem(
                        job=ing_job,
                        page=pg,
                        chapter=ch_obj,
                        item_type=item_type,
                        heading=sec.get("heading") or "",
                        content=sec.get("text") or sec.get("image_caption") or "",
                        image_path=sec.get("image_path") or "",
                        image_caption=sec.get("image_caption") or "",
                    )
                )
        if items_to_create:
            ExtractedItem.objects.bulk_create(items_to_create, batch_size=500)

        canonical_doc.primary_ingestion_job = ing_job
        canonical_doc.save(update_fields=["primary_ingestion_job", "updated_at"])
        return canonical_doc, ing_job


def sync_explicit_ingestion_job_to_canonical(job: IngestionJob) -> Optional[CanonicalPdfDocument]:
    """
    Sync a completed explicit Data Ingestion `IngestionJob` (processed by the GitHub
    worker) into `CanonicalPdfDocument` + `PageFingerprint` so Paper Creation can
    reuse its text and Google Drive diagrams without re-extracting.
    """
    if not job or job.status != JobStatus.COMPLETED:
        return None

    file_sha256 = (job.file_sha256 or "").strip()
    if not file_sha256:
        try:
            if job.source_file and hasattr(job.source_file, "path") and os.path.exists(job.source_file.path):
                file_sha256 = compute_file_sha256(file_path=job.source_file.path)
                job.file_sha256 = file_sha256
                job.save(update_fields=["file_sha256", "updated_at"])
        except Exception:
            file_sha256 = ""

    if not file_sha256:
        return None

    pages = list(job.pages.all().order_by("page_number"))
    text_parts: List[str] = []
    diagrams_all: List[Dict[str, Any]] = []
    for p in pages:
        p_txt = (p.raw_text or "").strip()
        if not p_txt and p.structured_content:
            p_txt = "\n".join(
                str(sec.get("text") or "").strip()
                for sec in p.structured_content
                if isinstance(sec, dict) and sec.get("text")
            ).strip()
        if p_txt:
            text_parts.append(f"--- [Page {p.page_number}] ---\n{p_txt}")

        for idx, sec in enumerate(p.structured_content or [], start=1):
            if not isinstance(sec, dict):
                continue
            img_path = sec.get("image_path") or ""
            if sec.get("type") == "DIAGRAM" or img_path:
                diagrams_all.append({
                    "figure_id": f"ing_{job.pk}_p{p.page_number}_{idx}",
                    "page_number": p.page_number,
                    "caption": sec.get("image_caption") or sec.get("heading") or f"Figure (Page {p.page_number})",
                    "image_url": img_path,
                    "web_view_link": img_path if str(img_path).startswith("http") else "",
                })

    full_text = "\n\n".join(text_parts)
    word_count = len(full_text.split())
    total_pages = job.total_pages or len(pages)

    with transaction.atomic():
        canonical_doc = CanonicalPdfDocument.objects.filter(file_sha256=file_sha256).first()
        if not canonical_doc:
            try:
                canonical_doc = CanonicalPdfDocument.objects.create(
                    file_sha256=file_sha256,
                    title=job.title[:255],
                    subject=(job.subject or "")[:120],
                    academic_level=(job.academic_level or (f"Class {job.standard}" if job.standard else ""))[:120],
                    board=(job.board or "")[:100],
                    total_pages=total_pages,
                    word_count=word_count,
                    full_text=full_text,
                    diagrams_json=diagrams_all,
                    source_origin=job.source_origin,
                    primary_ingestion_job=job,
                    google_drive_file_id=job.google_drive_file_id or "",
                    google_drive_url=job.google_drive_url or "",
                    is_fully_extracted=True,
                )
            except IntegrityError:
                canonical_doc = CanonicalPdfDocument.objects.get(file_sha256=file_sha256)
        else:
            canonical_doc.full_text = full_text or canonical_doc.full_text
            canonical_doc.diagrams_json = diagrams_all or canonical_doc.diagrams_json
            canonical_doc.word_count = word_count or canonical_doc.word_count
            canonical_doc.total_pages = total_pages or canonical_doc.total_pages
            canonical_doc.primary_ingestion_job = job
            canonical_doc.google_drive_file_id = job.google_drive_file_id or canonical_doc.google_drive_file_id
            canonical_doc.google_drive_url = job.google_drive_url or canonical_doc.google_drive_url
            canonical_doc.is_fully_extracted = True
            canonical_doc.save()

        if job.canonical_pdf_id != canonical_doc.id:
            job.canonical_pdf = canonical_doc
            job.save(update_fields=["canonical_pdf", "updated_at"])

        # Upsert PageFingerprints from ExtractedPages (preserving existing page_hash if computed from PDF)
        for p in pages:
            p_raw = (p.raw_text or "").strip()
            t_hash = compute_text_sha256(p_raw)
            p_diags = [d for d in diagrams_all if int(d.get("page_number") or 0) == p.page_number]
            fp = PageFingerprint.objects.filter(canonical_pdf=canonical_doc, page_number=p.page_number).first()
            if fp:
                fp.raw_text = p_raw or fp.raw_text
                fp.structured_content = p.structured_content or fp.structured_content
                fp.diagrams_json = p_diags or fp.diagrams_json
                if not fp.text_hash:
                    fp.text_hash = t_hash
                if not fp.page_hash:
                    fp.page_hash = t_hash
                fp.save()
            else:
                PageFingerprint.objects.create(
                    canonical_pdf=canonical_doc,
                    page_number=p.page_number,
                    page_hash=t_hash,
                    text_hash=t_hash,
                    raw_text=p_raw,
                    structured_content=p.structured_content or [],
                    diagrams_json=p_diags,
                )

    return canonical_doc


def update_canonical_diagrams_from_paper(
    canonical_pdf_id: Any,
    uploaded_diagrams: List[Dict[str, Any]],
) -> None:
    """
    When PaperCreateView finishes uploading selected diagrams to Google Drive in the
    background, persist their permanent Drive URLs onto CanonicalPdfDocument and its
    linked Paper-Creation IngestionJob.
    """
    if not canonical_pdf_id or not uploaded_diagrams:
        return

    canonical_doc = CanonicalPdfDocument.objects.filter(pk=canonical_pdf_id).first()
    if not canonical_doc:
        return

    by_fig_id = {
        str(d.get("figure_id")): d
        for d in uploaded_diagrams
        if d.get("figure_id") and (d.get("web_view_link") or d.get("drive_file_id"))
    }
    if not by_fig_id:
        return

    updated_list: List[Dict[str, Any]] = []
    seen_ids = set()
    for existing in canonical_doc.diagrams_json or []:
        fid = str(existing.get("figure_id") or "")
        if fid in by_fig_id:
            merged = {**existing, **by_fig_id[fid]}
            updated_list.append(merged)
            seen_ids.add(fid)
        else:
            updated_list.append(existing)
    for fid, d in by_fig_id.items():
        if fid not in seen_ids:
            updated_list.append(d)

    canonical_doc.diagrams_json = updated_list
    canonical_doc.save(update_fields=["diagrams_json", "updated_at"])

    if canonical_doc.primary_ingestion_job_id:
        job_id = canonical_doc.primary_ingestion_job_id
        for fid, diag in by_fig_id.items():
            url = diag.get("web_view_link") or diag.get("image_url") or ""
            p_num = int(diag.get("page_number") or 1)
            if not url:
                continue
            pg = ExtractedPage.objects.filter(job_id=job_id, page_number=p_num).first()
            if pg and pg.structured_content:
                changed = False
                sc = list(pg.structured_content)
                for sec in sc:
                    if isinstance(sec, dict) and sec.get("type") == "DIAGRAM":
                        old_path = sec.get("image_path") or ""
                        if fid in old_path or not str(old_path).startswith("http"):
                            sec["image_path"] = url
                            changed = True
                if changed:
                    pg.structured_content = sc
                    pg.save(update_fields=["structured_content"])
            ExtractedItem.objects.filter(
                job_id=job_id,
                page__page_number=p_num,
                item_type=ItemType.DIAGRAM,
                image_path__contains=fid,
            ).update(image_path=url)
