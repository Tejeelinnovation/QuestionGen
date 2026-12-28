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
                    "has_images": bool(img_parts),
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
            "thumbnail_b64": fig.get("thumbnail_b64", ""),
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
                drive_id = _extract_drive_file_id(str(img_path))
                fig_id = f"ing_{job.pk}_p{p.page_number}_{idx}"
                diagrams_all.append({
                    "figure_id": fig_id,
                    "page_number": p.page_number,
                    "caption": sec.get("image_caption") or sec.get("heading") or f"Figure (Page {p.page_number})",
                    "image_url": f"/api/papers/diagram-asset/{fig_id}/" if drive_id else img_path,
                    "drive_file_id": drive_id,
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

        # Upsert PageFingerprints from ExtractedPages (prefer upload-time page_signatures so image hashes are preserved)
        meta_sigs = {}
        if isinstance(job.metadata, dict):
            for s in job.metadata.get("page_signatures") or []:
                if isinstance(s, dict) and s.get("page_number"):
                    meta_sigs[int(s["page_number"])] = s

        for p in pages:
            p_raw = (p.raw_text or "").strip()
            sig = meta_sigs.get(p.page_number, {})
            t_hash = sig.get("text_hash") or compute_text_sha256(p_raw)
            p_hash = sig.get("page_hash") or t_hash
            p_diags = [d for d in diagrams_all if int(d.get("page_number") or 0) == p.page_number]
            fp = PageFingerprint.objects.filter(canonical_pdf=canonical_doc, page_number=p.page_number).first()
            if fp:
                fp.raw_text = p_raw or fp.raw_text
                fp.structured_content = p.structured_content or fp.structured_content
                fp.diagrams_json = p_diags or fp.diagrams_json
                if sig.get("text_hash"):
                    fp.text_hash = sig["text_hash"]
                elif not fp.text_hash:
                    fp.text_hash = t_hash
                if sig.get("page_hash"):
                    fp.page_hash = sig["page_hash"]
                elif not fp.page_hash:
                    fp.page_hash = p_hash
                fp.save()
            else:
                PageFingerprint.objects.create(
                    canonical_pdf=canonical_doc,
                    page_number=p.page_number,
                    page_hash=p_hash,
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

    # Also update PageFingerprint.diagrams_json so future page-level reuse gets Drive URLs
    diags_by_page: Dict[int, List[Dict[str, Any]]] = {}
    for d in updated_list:
        diags_by_page.setdefault(int(d.get("page_number") or 1), []).append(d)
    for fp in PageFingerprint.objects.filter(canonical_pdf=canonical_doc):
        new_p_diags = diags_by_page.get(fp.page_number)
        if new_p_diags is not None:
            fp.diagrams_json = new_p_diags
            fp.save(update_fields=["diagrams_json"])


# ---------------------------------------------------------------------------
# Phase 2: Fast Indexed PDF Deduplication & Partial-Diff Reuse Helpers
# ---------------------------------------------------------------------------

def _extract_drive_file_id(url: str) -> str:
    """Extract Google Drive file ID from common view/uc URLs if present."""
    if not url:
        return ""
    m = re.search(r"(?:/d/|id=)([a-zA-Z0-9_-]{5,})", str(url))
    return m.group(1) if m else ""


def _is_fingerprint_meaningful(fp: PageFingerprint) -> bool:
    return bool((fp.raw_text or "").strip() or (fp.diagrams_json or []))


def _clone_diagram_for_page(
    diag: Dict[str, Any],
    target_page_num: int,
    idx: int = 1,
) -> Dict[str, Any]:
    """Normalize a stored diagram dictionary for reuse at `target_page_num`."""
    fig_id = str(diag.get("figure_id") or f"reused_p{target_page_num}_{idx}")
    web_link = str(diag.get("web_view_link") or "").strip()
    img_url = str(diag.get("image_url") or "").strip()
    drive_id = str(diag.get("drive_file_id") or "").strip()
    if not drive_id:
        drive_id = _extract_drive_file_id(web_link) or _extract_drive_file_id(img_url)
    if not web_link and img_url.startswith("http"):
        web_link = img_url
    if (drive_id or not img_url or img_url.startswith("https://drive.google.com")) and fig_id:
        img_url = f"/api/papers/diagram-asset/{fig_id}/"

    return {
        "figure_id": fig_id,
        "page_number": int(target_page_num),
        "width": int(diag.get("width") or 0),
        "height": int(diag.get("height") or 0),
        "caption": str(diag.get("caption") or f"Figure (Page {target_page_num})"),
        "image_url": img_url,
        "drive_file_id": drive_id,
        "web_view_link": web_link,
        "thumbnail_b64": str(diag.get("thumbnail_b64") or ""),
        "reused": True,
    }


def find_reusable_pdf_extraction(
    file_sha256: str,
    page_signatures: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Look up reusable extracted data for a newly uploaded PDF using:
      Tier 1: O(1) exact `CanonicalPdfDocument.file_sha256` lookup.
      Tier 2: Indexed `PageFingerprint.page_hash` batch lookup for renamed /
              slightly edited PDFs (partial-diff reuse across 100k+ PDFs).

    Returns:
      {
        "match_type": "EXACT" | "FULL_PAGE_EQUIVALENT" | "PARTIAL" | "NONE",
        "canonical_doc": CanonicalPdfDocument | None,
        "matched_pages": Dict[int, PageFingerprint],
        "missing_page_numbers": List[int],
        "total_pages": int,
      }
    """
    total_pages = len(page_signatures)

    # Tier 1: Exact whole-file SHA-256 match
    if file_sha256:
        exact_doc = CanonicalPdfDocument.objects.filter(
            file_sha256=file_sha256,
            is_fully_extracted=True,
        ).first()
        if exact_doc:
            fps = list(
                PageFingerprint.objects.filter(canonical_pdf=exact_doc).order_by("page_number")
            )
            matched_pages = {int(fp.page_number): fp for fp in fps}
            if page_signatures:
                missing = [
                    int(s["page_number"])
                    for s in page_signatures
                    if int(s["page_number"]) not in matched_pages
                ]
                expected_total = total_pages
            else:
                expected_total = exact_doc.total_pages or len(fps)
                missing = []
            if matched_pages and not missing:
                return {
                    "match_type": "EXACT",
                    "canonical_doc": exact_doc,
                    "matched_pages": matched_pages,
                    "missing_page_numbers": [],
                    "total_pages": expected_total,
                }

    if not page_signatures:
        return {
            "match_type": "NONE",
            "canonical_doc": None,
            "matched_pages": {},
            "missing_page_numbers": [],
            "total_pages": 0,
        }

    # Tier 2: Indexed page-hash batch lookup
    exact_page_hashes = {s["page_hash"] for s in page_signatures if s.get("page_hash")}
    no_img_text_hashes = {
        s["text_hash"]
        for s in page_signatures
        if not s.get("has_images")
        and len((s.get("raw_text") or "").strip()) >= 25
        and s.get("text_hash")
    }
    lookup_hashes = list(exact_page_hashes | no_img_text_hashes)
    if not lookup_hashes:
        return {
            "match_type": "NONE",
            "canonical_doc": None,
            "matched_pages": {},
            "missing_page_numbers": [int(s["page_number"]) for s in page_signatures],
            "total_pages": total_pages,
        }

    candidates = list(
        PageFingerprint.objects.filter(
            page_hash__in=lookup_hashes,
            canonical_pdf__is_fully_extracted=True,
        )
        .select_related("canonical_pdf")
        .order_by("canonical_pdf_id", "page_number")
    )
    if not candidates:
        return {
            "match_type": "NONE",
            "canonical_doc": None,
            "matched_pages": {},
            "missing_page_numbers": [int(s["page_number"]) for s in page_signatures],
            "total_pages": total_pages,
        }

    by_hash: Dict[str, List[PageFingerprint]] = {}
    doc_scores: Dict[int, int] = {}
    docs_by_id: Dict[int, CanonicalPdfDocument] = {}
    for fp in candidates:
        by_hash.setdefault(fp.page_hash, []).append(fp)
        docs_by_id[fp.canonical_pdf_id] = fp.canonical_pdf
        weight = 10 if _is_fingerprint_meaningful(fp) else 1
        doc_scores[fp.canonical_pdf_id] = doc_scores.get(fp.canonical_pdf_id, 0) + weight

    primary_doc_id = max(doc_scores, key=lambda did: doc_scores[did]) if doc_scores else None
    primary_doc = docs_by_id.get(primary_doc_id) if primary_doc_id else None

    matched_pages: Dict[int, PageFingerprint] = {}
    for sig in page_signatures:
        p_num = int(sig["page_number"])
        cands = list(by_hash.get(sig.get("page_hash", ""), []))
        if (
            not cands
            and not sig.get("has_images")
            and len((sig.get("raw_text") or "").strip()) >= 25
        ):
            cands = [
                c for c in by_hash.get(sig.get("text_hash", ""), [])
                if not (c.diagrams_json or [])
            ]
        if not cands:
            continue

        best_fp = max(
            cands,
            key=lambda fp: (
                1 if fp.canonical_pdf_id == primary_doc_id else 0,
                1 if _is_fingerprint_meaningful(fp) else 0,
                doc_scores.get(fp.canonical_pdf_id, 0),
                -abs(int(fp.page_number) - p_num),
            ),
        )
        matched_pages[p_num] = best_fp

    meaningful_count = sum(1 for fp in matched_pages.values() if _is_fingerprint_meaningful(fp))
    if meaningful_count == 0:
        return {
            "match_type": "NONE",
            "canonical_doc": None,
            "matched_pages": {},
            "missing_page_numbers": [int(s["page_number"]) for s in page_signatures],
            "total_pages": total_pages,
        }

    missing_page_numbers = [
        int(s["page_number"])
        for s in page_signatures
        if int(s["page_number"]) not in matched_pages
    ]
    match_type = "FULL_PAGE_EQUIVALENT" if not missing_page_numbers else "PARTIAL"
    return {
        "match_type": match_type,
        "canonical_doc": primary_doc,
        "matched_pages": matched_pages,
        "missing_page_numbers": missing_page_numbers,
        "total_pages": total_pages,
    }


def build_precomputed_pages_from_match(
    matched_pages: Dict[int, PageFingerprint],
) -> Dict[int, Dict[str, Any]]:
    """
    Convert `{page_num: PageFingerprint}` into the `precomputed_pages` mapping
    consumed by `PdfInspectionService.inspect_pdf(..., precomputed_pages=...)`
    so unchanged pages skip OCR/Vision/cropping entirely during partial extraction.
    """
    precomputed: Dict[int, Dict[str, Any]] = {}
    for p_num, fp in matched_pages.items():
        cloned_diags = [
            _clone_diagram_for_page(d, p_num, idx)
            for idx, d in enumerate(fp.diagrams_json or [], start=1)
            if isinstance(d, dict)
        ]
        precomputed[int(p_num)] = {
            "raw_text": (fp.raw_text or "").strip(),
            "diagrams": cloned_diags,
        }
    return precomputed


def build_inspection_summary_from_canonical(
    *,
    canonical_doc: Optional[CanonicalPdfDocument],
    matched_pages: Dict[int, PageFingerprint],
    filename: str,
    inspection_id: str = "",
    page_count: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Assemble a complete `PdfInspectionService` summary payload directly from cached
    `CanonicalPdfDocument` + `PageFingerprint` rows (zero PDF extraction needed).
    """
    from papers.services.pdf_harvester import PdfInspectionService

    sorted_nums = sorted(matched_pages.keys())
    total_pages = int(page_count or (canonical_doc.total_pages if canonical_doc else 0) or len(sorted_nums) or 1)

    text_parts: List[str] = []
    detected_figures: List[Dict[str, Any]] = []
    for p_num in sorted_nums:
        fp = matched_pages[p_num]
        raw_txt = (fp.raw_text or "").strip()
        if raw_txt:
            if re.match(r"^---\s*\[Page\s+\d+", raw_txt, re.IGNORECASE):
                text_parts.append(raw_txt)
            else:
                text_parts.append(f"--- [Page {p_num}] ---\n{raw_txt}")
        for idx, diag in enumerate(fp.diagrams_json or [], start=1):
            if isinstance(diag, dict):
                detected_figures.append(_clone_diagram_for_page(diag, p_num, idx))

    extracted_full_text = "\n\n".join(text_parts).strip()
    if not extracted_full_text and canonical_doc and canonical_doc.full_text:
        extracted_full_text = canonical_doc.full_text.strip()

    if not detected_figures and canonical_doc and canonical_doc.diagrams_json:
        for idx, diag in enumerate(canonical_doc.diagrams_json, start=1):
            if isinstance(diag, dict):
                detected_figures.append(
                    _clone_diagram_for_page(diag, int(diag.get("page_number") or 1), idx)
                )

    detected_figures.sort(key=lambda f: (int(f.get("page_number") or 0), str(f.get("figure_id") or "")))
    word_count = len(extracted_full_text.split())
    detected_subject, detected_title = PdfInspectionService._detect_subject_and_title(
        extracted_full_text,
        filename or (canonical_doc.title if canonical_doc else "document.pdf"),
    )
    if canonical_doc:
        if canonical_doc.subject and detected_subject in ("General", "General Science", ""):
            detected_subject = canonical_doc.subject
        if canonical_doc.title and (not detected_title or detected_title == filename):
            detected_title = canonical_doc.title

    from generation.services.language_service import analyze_text_languages

    language_report = analyze_text_languages(
        extracted_full_text,
        filename_hint=filename or (canonical_doc.title if canonical_doc else "document.pdf"),
        subject_hint=detected_subject,
    )

    return {
        "inspection_id": inspection_id,
        "filename": filename or "document.pdf",
        "detected_title": detected_title,
        "detected_subject": detected_subject,
        "language_report": language_report,
        "page_count": total_pages,
        "word_count": word_count,
        "full_text": extracted_full_text,
        "extracted_text": extracted_full_text,
        "figure_count": len(detected_figures),
        "figures": [
            {
                "figure_id": fig["figure_id"],
                "page_number": fig["page_number"],
                "width": fig["width"],
                "height": fig["height"],
                "caption": fig["caption"],
                "thumbnail_b64": fig.get("thumbnail_b64", ""),
                "image_url": fig.get("image_url", ""),
                "web_view_link": fig.get("web_view_link", ""),
                "drive_file_id": fig.get("drive_file_id", ""),
            }
            for fig in detected_figures
        ],
        "detected_figures": detected_figures,
        "reused_from_cache": True,
    }


def apply_reuse_match_to_ingestion_job(
    *,
    job: IngestionJob,
    match_result: Dict[str, Any],
    page_signatures: List[Dict[str, Any]],
) -> str:
    """
    Apply a `find_reusable_pdf_extraction` result onto an `IngestionJob`:
    - `EXACT` / `FULL_PAGE_EQUIVALENT`: populates all pages/items immediately and marks
      the job `COMPLETED` without launching the GitHub worker.
    - `PARTIAL`: pre-populates matched pages/items and records `extract_page_numbers`
      in `job.metadata` so the GitHub worker only extracts missing/changed pages.
    - `NONE`: stores compact `page_signatures` metadata for future canonical indexing.

    Returns `"COMPLETED"`, `"PARTIAL"`, or `"NONE"`.
    """
    match_type = match_result.get("match_type", "NONE")
    matched_pages: Dict[int, PageFingerprint] = match_result.get("matched_pages") or {}
    missing_pages: List[int] = sorted(int(p) for p in (match_result.get("missing_page_numbers") or []))
    canonical_doc: Optional[CanonicalPdfDocument] = match_result.get("canonical_doc")

    compact_sigs = [
        {
            "page_number": int(s["page_number"]),
            "page_hash": s.get("page_hash", ""),
            "text_hash": s.get("text_hash", ""),
            "has_images": bool(s.get("has_images", False)),
        }
        for s in page_signatures
    ]
    meta = dict(job.metadata) if isinstance(job.metadata, dict) else {}
    meta["page_signatures"] = compact_sigs

    if match_type == "NONE" or not matched_pages:
        job.metadata = meta
        job.save(update_fields=["metadata", "updated_at"])
        return "NONE"

    total_pages = int(match_result.get("total_pages") or len(page_signatures) or job.total_pages or len(matched_pages))

    with transaction.atomic():
        job.items.all().delete()
        job.pages.all().delete()
        job.chapters.all().delete()

        chapter_by_range: List[ExtractedChapter] = []
        if (
            match_type == "EXACT"
            and canonical_doc
            and canonical_doc.primary_ingestion_job_id
        ):
            src_chapters = list(
                ExtractedChapter.objects.filter(job_id=canonical_doc.primary_ingestion_job_id).order_by("chapter_number")
            )
            for ch in src_chapters:
                chapter_by_range.append(
                    ExtractedChapter.objects.create(
                        job=job,
                        chapter_number=ch.chapter_number,
                        title=ch.title,
                        start_page=ch.start_page,
                        end_page=ch.end_page,
                        summary=ch.summary,
                    )
                )

        if not chapter_by_range and match_type in ("EXACT", "FULL_PAGE_EQUIVALENT"):
            chapter_by_range.append(
                ExtractedChapter.objects.create(
                    job=job,
                    chapter_number=1,
                    title=(job.title or "Extracted Document")[:255],
                    start_page=1,
                    end_page=total_pages,
                    summary=f"Processed {total_pages} pages.",
                )
            )

        def _chapter_for_page(p_n: int) -> Optional[ExtractedChapter]:
            for ch in chapter_by_range:
                if ch.start_page <= p_n <= ch.end_page:
                    return ch
            return chapter_by_range[0] if chapter_by_range else None

        pages_to_create: List[ExtractedPage] = []
        for p_num in sorted(matched_pages.keys()):
            fp = matched_pages[p_num]
            structured = list(fp.structured_content or [])
            if not structured and fp.raw_text:
                structured = [{"type": "PARAGRAPH", "heading": "", "text": fp.raw_text}]
            pages_to_create.append(
                ExtractedPage(
                    job=job,
                    chapter=_chapter_for_page(p_num),
                    page_number=p_num,
                    layout_type="SINGLE_COLUMN",
                    raw_text=fp.raw_text or "",
                    structured_content=structured,
                )
            )

        created_pages = ExtractedPage.objects.bulk_create(pages_to_create)
        items_to_create: List[ExtractedItem] = []
        for pg in created_pages:
            for sec in pg.structured_content or []:
                if not isinstance(sec, dict):
                    continue
                raw_type = sec.get("type", "PARAGRAPH")
                item_type = raw_type if raw_type in ItemType.values else ItemType.PARAGRAPH
                items_to_create.append(
                    ExtractedItem(
                        job=job,
                        page=pg,
                        chapter=pg.chapter,
                        item_type=item_type,
                        heading=sec.get("heading") or "",
                        content=sec.get("text") or sec.get("image_description") or sec.get("image_caption") or "",
                        latex_equations=sec.get("latex_equations") or [],
                        image_path=sec.get("image_path") or "",
                        image_caption=sec.get("image_caption") or "",
                        image_label=sec.get("image_label") or "",
                        image_description=sec.get("image_description") or "",
                        metadata=sec.get("metadata") or {},
                    )
                )
        if items_to_create:
            ExtractedItem.objects.bulk_create(items_to_create, batch_size=500)

        if match_type in ("EXACT", "FULL_PAGE_EQUIVALENT"):
            job.total_pages = total_pages
            job.processed_pages = len(created_pages)
            job.granularity = GranularityDetected.CHAPTER if total_pages > 1 else GranularityDetected.TOPIC
            job.status = JobStatus.COMPLETED
            job.current_stage = f"Extraction complete ({total_pages} pages ready)"
            if chapter_by_range:
                job.table_of_contents = [
                    {
                        "chapter_number": ch.chapter_number,
                        "title": ch.title,
                        "start_page": ch.start_page,
                        "end_page": ch.end_page,
                    }
                    for ch in chapter_by_range
                ]
            if canonical_doc:
                if match_type == "EXACT":
                    job.canonical_pdf = canonical_doc
                if not job.google_drive_file_id and canonical_doc.google_drive_file_id:
                    job.google_drive_file_id = canonical_doc.google_drive_file_id
                    job.google_drive_url = canonical_doc.google_drive_url
            job.metadata = meta
            job.save()
        else:
            # PARTIAL match: pre-populated matched pages; mark missing pages for extraction
            meta["reused_page_numbers"] = sorted(matched_pages.keys())
            meta["extract_page_numbers"] = missing_pages
            job.total_pages = total_pages
            job.processed_pages = len(created_pages)
            job.metadata = meta
            job.current_stage = (
                f"Queued ({len(created_pages)}/{total_pages} unchanged pages prepared; "
                f"{len(missing_pages)} pages to extract)"
            )
            job.save(update_fields=["total_pages", "processed_pages", "metadata", "current_stage", "updated_at"])

    # If FULL_PAGE_EQUIVALENT completed immediately under a brand new file_sha256,
    # register this new file_sha256 in CanonicalPdfDocument for future O(1) exact hits.
    if match_type == "FULL_PAGE_EQUIVALENT":
        sync_explicit_ingestion_job_to_canonical(job)

    return "COMPLETED" if match_type in ("EXACT", "FULL_PAGE_EQUIVALENT") else "PARTIAL"


def inspect_paper_pdf_with_dedup(
    *,
    file_path: str,
    filename: str,
    user: Any,
    full_scan: bool = False,
    progress_callback: Any = None,
    paced_vision: bool = False,
    pace_delay_sec: float = 4.2,
    should_cancel: Any = None,
    inspection_job: Any = None,
) -> tuple[Dict[str, Any], Optional[CanonicalPdfDocument], str]:
    """
    Shared Paper Creation PDF inspection entry point with Phase 2 deduplication:
    - Exact / Full-Page-Equivalent hit: reuses extracted text & diagrams immediately
      without running OCR/Vision on any page.
    - Partial-Diff hit: skips unchanged pages via `precomputed_pages` and inspects
      only the changed/new pages, then saves the merged `CanonicalPdfDocument`.
    - Miss: inspects normally and syncs into `CanonicalPdfDocument` + `IngestionJob`.
    """
    from django.core.cache import cache as dj_cache
    from papers.services.pdf_harvester import PdfInspectionService

    file_sha = compute_file_sha256(file_path=file_path)
    page_sigs = extract_page_signatures_from_pdf(file_path)
    match_res = find_reusable_pdf_extraction(file_sha, page_sigs)
    match_type = match_res["match_type"]

    canonical_doc: Optional[CanonicalPdfDocument] = None
    if match_type in ("EXACT", "FULL_PAGE_EQUIVALENT"):
        canonical_doc = match_res["canonical_doc"]
        summary = build_inspection_summary_from_canonical(
            canonical_doc=canonical_doc,
            matched_pages=match_res["matched_pages"],
            filename=filename,
            page_count=len(page_sigs) or None,
        )
        PdfInspectionService.register_cached_summary(summary)

        if (
            match_type == "EXACT"
            and canonical_doc is not None
            and canonical_doc.primary_ingestion_job_id
        ):
            if inspection_job is not None:
                inspection_job.file_sha256 = file_sha
                inspection_job.canonical_pdf = canonical_doc
                inspection_job.save(update_fields=["file_sha256", "canonical_pdf", "updated_at"])
        else:
            canonical_doc, _ing = sync_paper_inspection_to_canonical_and_ingestion(
                inspection_job=inspection_job,
                summary=summary,
                file_sha256=file_sha,
                page_signatures=page_sigs,
                user=user,
            )

        if progress_callback:
            try:
                progress_callback({
                    "processed_pages": summary.get("page_count", 0),
                    "total_pages": summary.get("page_count", 1),
                    "figures_found": summary.get("figure_count", 0),
                    "ocr_pages_count": 0,
                    "stage": "Completed document scan.",
                    "eta_seconds": 0,
                })
            except Exception:
                pass
    else:
        precomputed = (
            build_precomputed_pages_from_match(match_res["matched_pages"])
            if match_type == "PARTIAL"
            else None
        )
        summary = PdfInspectionService.inspect_pdf(
            file_path=file_path,
            filename=filename,
            full_scan=full_scan,
            progress_callback=progress_callback,
            paced_vision=paced_vision,
            pace_delay_sec=pace_delay_sec,
            should_cancel=should_cancel,
            precomputed_pages=precomputed,
        )
        if should_cancel and should_cancel():
            return summary, None, match_type

        canonical_doc, _ing = sync_paper_inspection_to_canonical_and_ingestion(
            inspection_job=inspection_job,
            summary=summary,
            file_sha256=file_sha,
            page_signatures=page_sigs,
            user=user,
        )

    insp_id = summary.get("inspection_id")
    if canonical_doc:
        summary["canonical_pdf_id"] = str(canonical_doc.id)
        summary["file_sha256"] = file_sha
        if insp_id:
            if insp_id in PdfInspectionService._inspection_cache:
                PdfInspectionService._inspection_cache[insp_id]["canonical_pdf_id"] = str(canonical_doc.id)
                PdfInspectionService._inspection_cache[insp_id]["file_sha256"] = file_sha
            cached_bundle = dj_cache.get(f"pdf_inspection_{insp_id}")
            if isinstance(cached_bundle, dict):
                cached_bundle["canonical_pdf_id"] = str(canonical_doc.id)
                cached_bundle["file_sha256"] = file_sha
                dj_cache.set(f"pdf_inspection_{insp_id}", cached_bundle, timeout=3600)

    # Trigger asynchronous Google Drive archival for ALL newly extracted diagrams
    # (not just ones selected by the first teacher) so future teachers can access every diagram.
    if (
        match_type in ("NONE", "PARTIAL")
        and canonical_doc is not None
        and insp_id
        and summary.get("detected_figures")
    ):
        try:
            from content_ingestion.storage.drive_client import GoogleDriveClient

            if GoogleDriveClient().is_configured:
                import threading

                def _bg_upload_all_detected(c_id: str, i_id: str, doc_title: str) -> None:
                    try:
                        all_uploaded = PdfInspectionService.upload_all_figures_to_drive(
                            inspection_id=i_id,
                            paper_title=doc_title,
                        )
                        if all_uploaded:
                            update_canonical_diagrams_from_paper(c_id, all_uploaded)
                    except Exception as bg_err:
                        logger.warning(f"Background all-diagram archival failed for {c_id}: {bg_err}")

                threading.Thread(
                    target=_bg_upload_all_detected,
                    args=(str(canonical_doc.id), str(insp_id), summary.get("detected_title") or filename),
                    daemon=True,
                    name=f"AllDiagramDrive-{str(insp_id)[:8]}",
                ).start()
        except Exception:
            pass

    return summary, canonical_doc, match_type
