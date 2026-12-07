"""
Zero-storage Past Paper extraction service (Text + Visual Diagrams/Tables -> Google Drive).

Design Guarantees:
- Never persists uploaded PDF/DOCX/Image binaries to MEDIA_ROOT or permanent disk.
- Writes uploaded bytes only to an ephemeral temp file for PyMuPDF / python-docx
  parsing + visual bounding-box cropping, then immediately deletes it in `finally:`.
- Digital PDFs: PyMuPDF text + legacy Indic font remapping + Caesar unshift +
  digital diagram/vector/table cropping.
- Scanned PDFs & Mobile Photos: 1-call Gemini multimodal JSON + visual bounding boxes
  cropped via PyMuPDF / Pillow and uploaded directly to Google Drive.
"""

from __future__ import annotations

import base64
import gc
import hashlib
import io
import logging
import os
import re
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import pymupdf

from document_ai_worker.engine.legacy_font_converter import (
    convert_page_spans_to_unicode,
    is_legacy_font,
)
from document_ai_worker.engine.text_cleaner import (
    detect_caesar_shift,
    unshift_ncert_text,
)
from papers.services.pdf_harvester import PdfInspectionService
from pyq.services import llm_client
from pyq.services.visual_extractor import extract_and_upload_visuals, link_visuals_to_questions

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"} | IMAGE_EXTENSIONS


class PyqExtractionError(RuntimeError):
    """User-facing extraction error with optional batch halt flag for service outages."""

    def __init__(self, user_message: str, *, fatal_batch: bool = False):
        super().__init__(user_message)
        self.user_message = user_message
        self.fatal_batch = fatal_batch


def _map_ai_failure_to_error(
    status_tag: str,
    raw_err: Optional[str] = None,
    source_label: str = "document",
) -> PyqExtractionError:
    """Convert raw Gemini error codes into calm, plain-English messages."""
    err_low = str(raw_err or "").lower()
    if status_tag == "no_api_key":
        return PyqExtractionError(
            "Automatic document reading is not active right now. Please contact your administrator to check the AI setup.",
            fatal_batch=True,
        )
    if status_tag == "rate_limited" or "429" in err_low:
        return PyqExtractionError(
            "Our AI reader reached its request limit for the moment. Processing was paused—please wait 1–2 minutes and try again.",
            fatal_batch=True,
        )
    if status_tag == "recitation":
        return PyqExtractionError(
            f"Some content in this {source_label} could not be extracted automatically. Please try uploading clearer or fewer pages.",
            fatal_batch=False,
        )
    if "timeout" in err_low or "timed out" in err_low:
        return PyqExtractionError(
            f"Reading this {source_label} took too long and timed out. Please try uploading 1–2 smaller files at a time.",
            fatal_batch=True,
        )
    return PyqExtractionError(
        "Our AI document reader is temporarily busy right now. Processing stopped to avoid long waiting—please try again in a minute.",
        fatal_batch=True,
    )

PYQ_EXTRACTION_SYSTEM_PROMPT = """
You are an expert academic exam paper parser for Indian and international school/college board papers.
Extract EVERY individual question from the provided question paper text into a clean JSON array.

RULES:
1. Preserve mathematical formulas, chemical equations, subscripts, and superscripts in valid LaTeX ($...$).
2. Preserve Hindi, Sanskrit, Gujarati, Urdu, or English text faithfully in Unicode.
3. For each question, assign a concise, standardized `topic_name` (e.g. "Ohm's Law & Resistance", "Quadratic Equations", "Redox Reactions") and a short `concept_tag` (2-5 words capturing the core concept tested, e.g. "V-I graph proportionality").
4. Infer `marks` as a float (default 1.0 if MCQ/1-liner and unmarked; otherwise match the paper's section/question mark indicator).
5. Classify `question_type` strictly as one of:
   "MCQ" | "SHORT_ANSWER" | "LONG_ANSWER" | "FILL_IN_THE_BLANKS" | "ONE_WORD" | "MATCH_THE_FOLLOWING" | "COMPREHENSION_BASED" | "DIAGRAM_BASED".
6. Ignore headers, footers, page numbers, watermarks, and "Download more papers from..." banners.
7. Output ONLY a JSON array of objects, with no extra prose.

SCHEMA:
[
  {
    "question_no": "1",
    "question_text": "Full clean question text (include sub-parts or options briefly if MCQ)",
    "marks": 2.0,
    "question_type": "SHORT_ANSWER",
    "topic_name": "Standardized Topic Name",
    "concept_tag": "Core concept tested"
  }
]
"""

PYQ_MULTIMODAL_EXTRACTION_PROMPT = """
You are an expert academic exam paper parser for scanned Indian/international board papers and mobile photos.
Extract BOTH:
1. `questions`: EVERY individual question on these pages.
2. `visuals`: ANY diagrams, circuits, ray figures, biological sketches, geometry figures, maps, graphs, or data/match tables appearing on the pages.

RULES:
1. Preserve mathematical/chemical formulas in valid LaTeX ($...$).
2. Preserve Gujarati, Hindi, Sanskrit, Urdu, or English text faithfully in Unicode.
3. Assign each question a standardized `topic_name`, `concept_tag`, float `marks`, and `question_type` ("MCQ" | "SHORT_ANSWER" | "LONG_ANSWER" | "FILL_IN_THE_BLANKS" | "ONE_WORD" | "MATCH_THE_FOLLOWING" | "COMPREHENSION_BASED" | "DIAGRAM_BASED").
4. For each visual diagram/graph/circuit/table, give `page` (1-indexed within this attachment), `type` ("diagram" | "table" | "graph" | "circuit" | "map"), `question_no` (matching the question), concise `caption`, and normalized `bbox_1000`: `[ymin, xmin, ymax, xmax]` in `0..1000` page coordinates. Do NOT include page headers/footers/logos.
5. Output ONLY valid JSON matching the schema below.

SCHEMA:
{
  "questions": [
    {
      "question_no": "1",
      "question_text": "Clean question text",
      "marks": 2.0,
      "question_type": "DIAGRAM_BASED",
      "topic_name": "Standardized Topic Name",
      "concept_tag": "Core concept tested"
    }
  ],
  "visuals": [
    {
      "page": 1,
      "type": "diagram",
      "question_no": "1",
      "caption": "Ray diagram of compound microscope",
      "bbox_1000": [120, 180, 390, 620]
    }
  ]
}
"""


def _extract_pdf_text_and_scan_flag(tmp_path: str) -> tuple[str, Dict[str, Any]]:
    """
    Extract digital text from a temporary PDF path under the 512MB RAM semaphore,
    handling legacy Indic fonts and Caesar-shifted NCERT PDFs.
    """
    full_text_parts: List[str] = []
    total_words = 0
    page_count = 0

    with PdfInspectionService._inspection_semaphore:
        try:
            doc = pymupdf.open(tmp_path)
        except Exception:
            raise PyqExtractionError(
                "This file could not be opened. Please check that it is a valid, undamaged PDF."
            )
        try:
            if getattr(doc, "needs_pass", False):
                raise PyqExtractionError(
                    "This PDF is password-protected. Please remove the password lock and upload it again."
                )
            page_count = len(doc)
            max_pages = min(page_count, 40)
            for p_idx in range(max_pages):
                page = doc[p_idx]
                raw_dict = page.get_text("dict")
                has_legacy = any(
                    is_legacy_font(span.get("font", ""))
                    for block in raw_dict.get("blocks", [])
                    for line in block.get("lines", [])
                    for span in line.get("spans", [])
                )

                if has_legacy:
                    remapped, _ = convert_page_spans_to_unicode(page)
                    page_text = remapped or (page.get_text("text") or "")
                else:
                    page_text = page.get_text("text") or ""

                if page_text and detect_caesar_shift(page_text):
                    page_text = unshift_ncert_text(page_text)

                cleaned = str(page_text or "").strip()
                if cleaned:
                    full_text_parts.append(f"--- [Page {p_idx + 1}] ---\n{cleaned}")
                    total_words += len(cleaned.split())
        finally:
            doc.close()
            gc.collect()

    max_checked = min(page_count, 40)
    avg_wpp = total_words / max(max_checked, 1)
    is_scanned = max_checked > 0 and (total_words < 40 or (max_checked > 1 and avg_wpp < 20))
    return "\n\n".join(full_text_parts), {
        "page_count": page_count,
        "total_words": total_words,
        "is_scanned": is_scanned,
        "ocr_used": is_scanned,
        "file_type": "pdf",
    }


def _extract_text_from_docx_path(tmp_path: str) -> tuple[str, Dict[str, Any]]:
    """Extract paragraph and table text from an uploaded Word (.docx) past paper."""
    from docx import Document

    document = Document(tmp_path)
    parts: List[str] = []
    for para in document.paragraphs:
        txt = (para.text or "").strip()
        if txt:
            parts.append(txt)
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    joined = "\n".join(parts)
    return joined, {
        "page_count": max(1, len(parts) // 25),
        "total_words": len(joined.split()),
        "is_scanned": False,
        "ocr_used": False,
        "file_type": "docx",
    }


def _regex_parse_questions(raw_text: str, subject: str = "") -> List[Dict[str, Any]]:
    """
    Deterministic offline fallback parser when Gemini API is unavailable or empty.
    Splits numbered exam questions (`Q.1`, `1.`, `(1)`) and guesses marks/types.
    """
    if not raw_text or not raw_text.strip():
        return []

    cleaned = re.sub(r"---\s*\[Page\s*\d+(?:\s*OCR)?\]\s*---", "\n", raw_text)
    pattern = re.compile(
        r"(?:^|\n)\s*(?:Q\.?\s*|Question\s+)?(\d{1,3})\s*[\.\)\:]\s+",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(cleaned))
    questions: List[Dict[str, Any]] = []

    if not matches:
        blocks = [b.strip() for b in re.split(r"\n{2,}", cleaned) if len(b.strip()) > 20]
        for idx, blk in enumerate(blocks[:60], start=1):
            questions.append(
                _normalize_question_dict(
                    {
                        "question_no": str(idx),
                        "question_text": blk,
                        "marks": _infer_marks_from_text(blk),
                        "question_type": _infer_type_from_text(blk),
                        "topic_name": f"{subject or 'General'} Core Concepts",
                        "concept_tag": "General concept",
                    },
                    idx,
                    subject,
                )
            )
        return questions

    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(cleaned)
        q_no = m.group(1)
        body = cleaned[start:end].strip()
        if len(body) < 8:
            continue
        questions.append(
            _normalize_question_dict(
                {
                    "question_no": q_no,
                    "question_text": body,
                    "marks": _infer_marks_from_text(body),
                    "question_type": _infer_type_from_text(body),
                    "topic_name": _infer_topic_heuristic(body, subject),
                    "concept_tag": _infer_concept_heuristic(body),
                },
                len(questions) + 1,
                subject,
            )
        )
    return questions


def _infer_marks_from_text(text: str) -> float:
    m = re.search(r"[\[\(](\d+(?:\.\d+)?)\s*(?:marks?|m)[\]\)]", text, re.IGNORECASE)
    if m:
        try:
            return max(0.5, float(m.group(1)))
        except ValueError:
            pass
    if len(text) > 220:
        return 5.0
    if len(text) > 100:
        return 3.0
    return 1.0


def _infer_type_from_text(text: str) -> str:
    if re.search(r"\([a-dA-D]\)|\b[a-dA-D]\)", text):
        return "MCQ"
    if "____" in text or "fill in the blank" in text.lower():
        return "FILL_IN_THE_BLANKS"
    if "match the" in text.lower() or "column" in text.lower():
        return "MATCH_THE_FOLLOWING"
    if len(text) > 220:
        return "LONG_ANSWER"
    return "SHORT_ANSWER"


def _infer_topic_heuristic(text: str, subject: str) -> str:
    words = [w.strip(".,:;?!()[]") for w in text.split() if len(w.strip(".,:;?!()[]")) > 4]
    stop = {"define", "explain", "describe", "state", "write", "calculate", "following", "which", "between", "about", "what"}
    meaningful = [w for w in words if w.lower() not in stop][:3]
    if meaningful:
        return " ".join(w.capitalize() for w in meaningful)
    return f"{subject or 'Core'} Topic"


def _infer_concept_heuristic(text: str) -> str:
    snippet = " ".join(text.split()[:6]).strip(".,:;?!")
    return snippet[:60] if snippet else "Core concept"


def _normalize_question_dict(item: Dict[str, Any], idx: int, subject: str) -> Dict[str, Any]:
    q_text = str(item.get("question_text") or "").strip()
    try:
        marks = float(item.get("marks") or 1.0)
    except (TypeError, ValueError):
        marks = 1.0
    marks = max(0.5, min(marks, 25.0))

    allowed_types = {
        "MCQ",
        "MSQ",
        "ONE_WORD",
        "FILL_IN_THE_BLANKS",
        "MATCH_THE_FOLLOWING",
        "DIAGRAM_BASED",
        "COMPREHENSION_BASED",
        "SHORT_ANSWER",
        "LONG_ANSWER",
    }
    q_type = str(item.get("question_type") or "SHORT_ANSWER").upper().strip()
    if q_type not in allowed_types:
        q_type = "SHORT_ANSWER"

    topic = str(item.get("topic_name") or "").strip() or f"{subject or 'General'} Core"
    concept = str(item.get("concept_tag") or "").strip() or topic

    out = {
        "question_no": str(item.get("question_no") or idx),
        "question_text": q_text,
        "marks": round(marks, 2),
        "question_type": q_type,
        "topic_name": topic[:140],
        "concept_tag": concept[:140],
    }
    if isinstance(item.get("visual_refs"), list) and item["visual_refs"]:
        out["visual_refs"] = [str(r) for r in item["visual_refs"]]
    return out


def _structure_text_with_llm(
    raw_text: str,
    *,
    board: str,
    standard: int,
    subject: str,
    medium: str,
    exam_year: int,
) -> tuple[List[Dict[str, Any]], str]:
    """
    Chunk extracted digital paper text into Gemini Flash JSON calls and normalize output.
    Falls back to deterministic regex parsing when LLM is unavailable.
    """
    if not raw_text.strip():
        return [], "empty"

    chunk_size = 18000
    chunks = [raw_text[i : i + chunk_size] for i in range(0, min(len(raw_text), 54000), chunk_size)]
    collected: List[Dict[str, Any]] = []
    used_llm = False

    for chunk_idx, chunk_text in enumerate(chunks):
        prompt = (
            f"METADATA:\n"
            f"- Board: {board}\n"
            f"- Class/Standard: {standard}\n"
            f"- Subject: {subject}\n"
            f"- Medium/Language: {medium}\n"
            f"- Exam Year: {exam_year}\n"
            f"- Chunk: {chunk_idx + 1}/{len(chunks)}\n\n"
            f"RAW QUESTION PAPER TEXT:\n\"\"\"\n{chunk_text}\n\"\"\""
        )
        parsed = llm_client.call_gemini_json(
            prompt,
            system_instruction=PYQ_EXTRACTION_SYSTEM_PROMPT,
            temperature=0.05,
            max_tokens=8192,
        )
        if isinstance(parsed, list) and parsed:
            used_llm = True
            for raw_item in parsed:
                if isinstance(raw_item, dict) and str(raw_item.get("question_text") or "").strip():
                    collected.append(_normalize_question_dict(raw_item, len(collected) + 1, subject))

    if collected:
        return collected, ("gemini_flash" if used_llm else "regex_fallback")

    return _regex_parse_questions(raw_text, subject=subject), "regex_fallback"


def _unpack_multimodal_payload(parsed: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Support both `{questions: [...], visuals: [...]}` and bare `[...]` question list."""
    if isinstance(parsed, dict):
        qs = parsed.get("questions") or []
        vis = parsed.get("visuals") or []
        return (qs if isinstance(qs, list) else []), (vis if isinstance(vis, list) else [])
    if isinstance(parsed, list):
        return parsed, []
    return [], []


def _extract_scanned_pdf_multimodal(
    tmp_path: str,
    file_bytes: bytes,
    *,
    board: str,
    standard: int,
    subject: str,
    medium: str,
    exam_year: int,
    page_count: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """
    Use 1-call Gemini multimodal `application/pdf` extraction (chunking cleanly by page range
    only when > 16 pages or > 11 MB) to extract questions AND visual bounding boxes together.
    """
    chunks_spec: List[Tuple[int, bytes]] = []
    doc = pymupdf.open(tmp_path)
    try:
        max_pages = min(page_count, 32)
        if page_count <= 16 and len(file_bytes) <= 11 * 1024 * 1024:
            chunks_spec.append((0, file_bytes))
        else:
            step = 12
            for start_p in range(0, max_pages, step):
                end_p = min(start_p + step - 1, max_pages - 1)
                sub = pymupdf.open()
                sub.insert_pdf(doc, from_page=start_p, to_page=end_p)
                sub_bytes = sub.tobytes()
                sub.close()
                chunks_spec.append((start_p, sub_bytes))
    finally:
        doc.close()

    questions: List[Dict[str, Any]] = []
    visuals: List[Dict[str, Any]] = []
    last_status = "error"
    last_err: Optional[str] = None

    for page_offset, chunk_bytes in chunks_spec:
        pdf_b64 = base64.b64encode(chunk_bytes).decode("utf-8")
        prompt = (
            f"METADATA:\n- Board: {board}\n- Class/Standard: {standard}\n- Subject: {subject}\n"
            f"- Medium/Language: {medium}\n- Exam Year: {exam_year}\n\n"
            "Extract ALL exam questions and visual diagrams/graphs/circuits/tables with bbox_1000 coordinates."
        )
        parsed, status_tag, err = llm_client.call_gemini_parts_with_status(
            [
                {"text": prompt},
                {"inline_data": {"mime_type": "application/pdf", "data": pdf_b64}},
            ],
            system_instruction=PYQ_MULTIMODAL_EXTRACTION_PROMPT,
            temperature=0.05,
            max_tokens=8192,
            timeout=120,
        )
        last_status = status_tag
        last_err = err
        if status_tag == "ok":
            raw_qs, raw_vis = _unpack_multimodal_payload(parsed)
            for item in raw_qs:
                if isinstance(item, dict) and str(item.get("question_text") or "").strip():
                    questions.append(_normalize_question_dict(item, len(questions) + 1, subject))
            for v in raw_vis:
                if isinstance(v, dict):
                    v_copy = dict(v)
                    v_copy["page"] = int(v.get("page") or 1) + page_offset
                    visuals.append(v_copy)

    if not questions and last_status == "no_api_key":
        return [], [], "no_api_key"
    if not questions and last_status in ("rate_limited", "error", "recitation"):
        logger.warning("Scanned PDF multimodal extraction failed (%s): %s", last_status, last_err)
        raise _map_ai_failure_to_error(last_status, last_err, "scanned PDF")

    return questions, visuals, "gemini_pdf_multimodal"


def _extract_image_multimodal(
    file_bytes: bytes,
    ext: str,
    *,
    board: str,
    standard: int,
    subject: str,
    medium: str,
    exam_year: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Extract questions & diagram/table bounding boxes from a mobile camera image."""
    mime_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }
    mime_type = mime_map.get(ext, "image/jpeg")
    img_b64 = base64.b64encode(file_bytes).decode("utf-8")
    prompt = (
        f"METADATA:\n- Board: {board}\n- Class/Standard: {standard}\n- Subject: {subject}\n"
        f"- Medium/Language: {medium}\n- Exam Year: {exam_year}\n\n"
        "Transcribe ALL questions (even from skewed/mobile-captured exam photos) and locate any diagram/table bbox_1000 regions."
    )
    parsed, status_tag, err = llm_client.call_gemini_parts_with_status(
        [
            {"text": prompt},
            {"inline_data": {"mime_type": mime_type, "data": img_b64}},
        ],
        system_instruction=PYQ_MULTIMODAL_EXTRACTION_PROMPT,
        temperature=0.05,
        max_tokens=8192,
        timeout=120,
    )
    if status_tag != "ok":
        raise _map_ai_failure_to_error(status_tag, err, "uploaded photo")

    raw_qs, raw_vis = _unpack_multimodal_payload(parsed)
    questions = [
        _normalize_question_dict(item, idx + 1, subject)
        for idx, item in enumerate(raw_qs)
        if isinstance(item, dict) and str(item.get("question_text") or "").strip()
    ]
    return questions, raw_vis, "gemini_image_multimodal"


def merge_image_bytes_to_pdf(image_items: List[Tuple[str, bytes]]) -> bytes:
    """Merge multiple uploaded mobile photo bytes into a single multi-page PDF in memory."""
    out_doc = pymupdf.open()
    try:
        for _fname, raw_bytes in image_items:
            img_doc = pymupdf.open(stream=raw_bytes, filetype="png" if raw_bytes[:8] == b"\x89PNG\r\n\x1a\n" else None)
            try:
                pdf_bytes = img_doc.convert_to_pdf()
            finally:
                img_doc.close()
            single_pdf = pymupdf.open("pdf", pdf_bytes)
            try:
                out_doc.insert_pdf(single_pdf)
            finally:
                single_pdf.close()
        return out_doc.tobytes()
    finally:
        out_doc.close()
        gc.collect()


def extract_past_paper_from_bytes(
    file_bytes: bytes,
    filename: str,
    *,
    board: str,
    standard: int,
    subject: str,
    medium: str,
    exam_year: int,
    existing_hashes: Optional[set[str]] = None,
) -> Dict[str, Any]:
    """
    Extract structured question JSON + visual diagrams/tables (uploaded to Google Drive)
    from uploaded PDF/DOCX/TXT/Image bytes without saving originals permanently anywhere.
    """
    ext = os.path.splitext(filename or "")[1].lower() or ".pdf"
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext}'. Upload PDF, DOCX, TXT, or JPG/PNG/WEBP image files."
        )

    known_hashes = existing_hashes or set()
    bytes_hash = hashlib.sha256(file_bytes).hexdigest() if file_bytes else ""

    tmp_path = None
    raw_text = ""
    meta: Dict[str, Any] = {}
    questions: List[Dict[str, Any]] = []
    visual_assets: List[Dict[str, Any]] = []
    mode = "unknown"
    drive_configured = False

    try:
        if ext in IMAGE_EXTENSIONS:
            if bytes_hash and bytes_hash in known_hashes:
                return {"duplicate": True, "content_hash": bytes_hash}
            questions, gemini_visuals, mode = _extract_image_multimodal(
                file_bytes,
                ext,
                board=board,
                standard=standard,
                subject=subject,
                medium=medium,
                exam_year=exam_year,
            )
            meta = {
                "page_count": 1,
                "total_words": sum(len(q["question_text"].split()) for q in questions),
                "is_scanned": True,
                "ocr_used": True,
                "file_type": ext.lstrip("."),
            }
            if gemini_visuals:
                visual_assets, drive_configured = extract_and_upload_visuals(
                    image_bytes=file_bytes,
                    board=board,
                    standard=standard,
                    subject=subject,
                    exam_year=exam_year,
                    gemini_visuals=gemini_visuals,
                    is_scanned=True,
                )
        else:
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(file_bytes)
                tmp_path = tmp.name

            if ext == ".pdf":
                raw_text, meta = _extract_pdf_text_and_scan_flag(tmp_path)
                if meta.get("is_scanned"):
                    if bytes_hash and bytes_hash in known_hashes:
                        return {"duplicate": True, "content_hash": bytes_hash}
                    questions, gemini_visuals, mode = _extract_scanned_pdf_multimodal(
                        tmp_path,
                        file_bytes,
                        board=board,
                        standard=standard,
                        subject=subject,
                        medium=medium,
                        exam_year=exam_year,
                        page_count=int(meta.get("page_count") or 1),
                    )
                    if mode == "no_api_key":
                        regex_qs = _regex_parse_questions(raw_text, subject=subject)
                        if not regex_qs:
                            raise _map_ai_failure_to_error("no_api_key", None, "scanned PDF")
                        questions, mode = regex_qs, "regex_fallback"
                    elif gemini_visuals:
                        visual_assets, drive_configured = extract_and_upload_visuals(
                            pdf_path=tmp_path,
                            board=board,
                            standard=standard,
                            subject=subject,
                            exam_year=exam_year,
                            gemini_visuals=gemini_visuals,
                            is_scanned=True,
                        )
                else:
                    if raw_text.strip() and known_hashes:
                        pre_text_hash = hashlib.sha256(
                            re.sub(r"\s+", " ", raw_text).strip().lower().encode("utf-8")
                        ).hexdigest()
                        if pre_text_hash in known_hashes:
                            return {"duplicate": True, "content_hash": pre_text_hash}
                    questions, mode = _structure_text_with_llm(
                        raw_text,
                        board=board,
                        standard=standard,
                        subject=subject,
                        medium=medium,
                        exam_year=exam_year,
                    )
                    visual_assets, drive_configured = extract_and_upload_visuals(
                        pdf_path=tmp_path,
                        board=board,
                        standard=standard,
                        subject=subject,
                        exam_year=exam_year,
                        gemini_visuals=None,
                        is_scanned=False,
                    )
            elif ext == ".docx":
                raw_text, meta = _extract_text_from_docx_path(tmp_path)
                if raw_text.strip() and known_hashes:
                    pre_text_hash = hashlib.sha256(
                        re.sub(r"\s+", " ", raw_text).strip().lower().encode("utf-8")
                    ).hexdigest()
                    if pre_text_hash in known_hashes:
                        return {"duplicate": True, "content_hash": pre_text_hash}
                questions, mode = _structure_text_with_llm(
                    raw_text,
                    board=board,
                    standard=standard,
                    subject=subject,
                    medium=medium,
                    exam_year=exam_year,
                )
            else:
                raw_text = file_bytes.decode("utf-8", errors="replace")
                if raw_text.strip() and known_hashes:
                    pre_text_hash = hashlib.sha256(
                        re.sub(r"\s+", " ", raw_text).strip().lower().encode("utf-8")
                    ).hexdigest()
                    if pre_text_hash in known_hashes:
                        return {"duplicate": True, "content_hash": pre_text_hash}
                meta = {
                    "page_count": 1,
                    "total_words": len(raw_text.split()),
                    "is_scanned": False,
                    "ocr_used": False,
                    "file_type": "txt",
                }
                questions, mode = _structure_text_with_llm(
                    raw_text,
                    board=board,
                    standard=standard,
                    subject=subject,
                    medium=medium,
                    exam_year=exam_year,
                )
    finally:
        # Guarantee zero persistent binary storage on disk
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        gc.collect()

    if not questions:
        if meta.get("is_scanned"):
            raise PyqExtractionError(
                "No readable questions were found in this scanned PDF. Please check scan clarity and try again."
            )
        raise PyqExtractionError(
            "No readable exam questions were found in this file. Please ensure it is a valid question paper."
        )

    link_visuals_to_questions(questions, visual_assets)

    if not meta.get("is_scanned") and raw_text.strip():
        normalized_for_hash = re.sub(r"\s+", " ", raw_text).strip().lower()
        content_hash = hashlib.sha256(normalized_for_hash.encode("utf-8")).hexdigest()
    else:
        content_hash = hashlib.sha256(file_bytes).hexdigest() if file_bytes else ""

    total_marks = round(sum(float(q.get("marks") or 0.0) for q in questions), 2)
    meta["extractor_mode"] = mode
    meta["original_filename"] = os.path.basename(filename or "paper")
    meta["visual_count"] = len(visual_assets)
    meta["visual_drive_configured"] = drive_configured
    if visual_assets:
        meta["visual_assets"] = visual_assets

    return {
        "questions": questions,
        "question_count": len(questions),
        "total_marks": total_marks,
        "content_hash": content_hash,
        "extraction_metadata": meta,
    }


def extract_past_paper_from_paper_version(paper_version) -> Dict[str, Any]:
    """
    Convert an existing finalized PaperVersion snapshot directly into
    a structured PYQ JSON payload (zero binary storage, zero OCR needed).
    """
    snapshot = list(paper_version.question_snapshot or [])
    questions: List[Dict[str, Any]] = []
    subject_fallback = ""
    if paper_version.paper.subjects:
        subject_fallback = str(paper_version.paper.subjects[0])

    hash_parts: List[str] = []
    for idx, q in enumerate(snapshot, start=1):
        q_text = str(q.get("question_text") or "").strip()
        if not q_text:
            continue
        hash_parts.append(q_text.lower())
        topic = str(q.get("topic_name") or q.get("chapter_title") or subject_fallback or "General").strip()
        questions.append(
            _normalize_question_dict(
                {
                    "question_no": str(idx),
                    "question_text": q_text,
                    "marks": q.get("marks") or 1.0,
                    "question_type": q.get("question_type") or "SHORT_ANSWER",
                    "topic_name": topic,
                    "concept_tag": str(q.get("source_reference") or topic)[:120],
                },
                idx,
                subject_fallback,
            )
        )

    content_hash = hashlib.sha256(" ".join(hash_parts).encode("utf-8")).hexdigest() if hash_parts else ""
    total_marks = round(sum(float(q.get("marks") or 0.0) for q in questions), 2)
    return {
        "questions": questions,
        "question_count": len(questions),
        "total_marks": total_marks,
        "content_hash": content_hash,
        "extraction_metadata": {
            "extractor_mode": "internal_snapshot",
            "paper_id": paper_version.paper_id,
            "version_label": paper_version.version_label,
        },
    }
