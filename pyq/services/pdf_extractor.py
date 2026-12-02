"""
Zero-storage Past Paper extraction service.

Design Guarantees:
- Never persists uploaded PDF/DOCX binaries to MEDIA_ROOT or cloud storage.
- Writes uploaded bytes only to an ephemeral temp file for PyMuPDF / python-docx
  parsing, then immediately deletes the temp file in a `finally:` block.
- Reuses `PdfInspectionService._inspection_semaphore`, legacy Indic font
  remapping, Caesar-shift cleaning, and Gemini Vision OCR fallback for scans.
"""

from __future__ import annotations

import base64
import gc
import hashlib
import logging
import os
import re
import tempfile
from typing import Any, Dict, List, Optional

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
from pyq.services.llm_client import call_gemini_json

logger = logging.getLogger(__name__)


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


def _extract_text_from_pdf_path(tmp_path: str) -> tuple[str, Dict[str, Any]]:
    """
    Extract text from a temporary PDF path under the 512MB RAM semaphore,
    supporting legacy Indic fonts, Caesar-shifted NCERT PDFs, and scanned OCR.
    """
    full_text_parts: List[str] = []
    total_words = 0
    page_count = 0
    ocr_used = False

    with PdfInspectionService._inspection_semaphore:
        doc = pymupdf.open(tmp_path)
        try:
            page_count = len(doc)
            max_pages = min(page_count, 40)
            for p_idx in range(max_pages):
                page = doc[p_idx]
                raw_dict = page.get_text("dict")
                has_legacy = False
                for block in raw_dict.get("blocks", []):
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            if is_legacy_font(span.get("font", "")):
                                has_legacy = True
                                break
                        if has_legacy:
                            break
                    if has_legacy:
                        break

                if has_legacy:
                    page_text = convert_page_spans_to_unicode(raw_dict)
                else:
                    page_text = page.get_text("text") or ""

                if page_text and detect_caesar_shift(page_text):
                    page_text = unshift_ncert_text(page_text)

                cleaned = (page_text or "").strip()
                if cleaned:
                    full_text_parts.append(f"--- [Page {p_idx + 1}] ---\n{cleaned}")
                    total_words += len(cleaned.split())

            avg_wpp = total_words / max(max_pages, 1)
            if max_pages > 0 and (total_words < 40 or (max_pages > 1 and avg_wpp < 20)):
                try:
                    from document_ai_worker.engine.handwriting_pipeline import HandwritingPipeline

                    pipeline = HandwritingPipeline()
                    ocr_pages = min(max_pages, 8)
                    for p_idx in range(ocr_pages):
                        pix = doc[p_idx].get_pixmap(dpi=115)
                        img_bytes = pix.tobytes("png")
                        pix = None
                        b64_img = base64.b64encode(img_bytes).decode("utf-8")
                        del img_bytes
                        t_text = pipeline._transcribe_with_gemini(b64_img, p_idx + 1)
                        if t_text and t_text.strip():
                            ocr_used = True
                            full_text_parts.append(
                                f"--- [Page {p_idx + 1} OCR] ---\n{t_text.strip()}"
                            )
                            total_words += len(t_text.split())
                except Exception as ocr_exc:
                    logger.warning("PYQ Vision OCR fallback failed: %s", ocr_exc)
        finally:
            doc.close()
            gc.collect()

    return "\n\n".join(full_text_parts), {
        "page_count": page_count,
        "total_words": total_words,
        "ocr_used": ocr_used,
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

    # Strip page markers
    cleaned = re.sub(r"---\s*\[Page\s*\d+(?:\s*OCR)?\]\s*---", "\n", raw_text)
    pattern = re.compile(
        r"(?:^|\n)\s*(?:Q\.?\s*|Question\s+)?(\d{1,3})\s*[\.\)\:]\s+",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(cleaned))
    questions: List[Dict[str, Any]] = []

    if not matches:
        # Split by double newlines into non-trivial chunks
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
        marks = _infer_marks_from_text(body)
        q_type = _infer_type_from_text(body)
        questions.append(
            _normalize_question_dict(
                {
                    "question_no": q_no,
                    "question_text": body,
                    "marks": marks,
                    "question_type": q_type,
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
    # Use capitalized multi-word noun phrase or fallback to subject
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

    return {
        "question_no": str(item.get("question_no") or idx),
        "question_text": q_text,
        "marks": round(marks, 2),
        "question_type": q_type,
        "topic_name": topic[:140],
        "concept_tag": concept[:140],
    }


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
    Chunk extracted paper text into Gemini Flash JSON calls and normalize output.
    Falls back to deterministic regex parsing when LLM is unavailable.
    """
    if not raw_text.strip():
        return [], "empty"

    # Chunk long papers safely (~11,000 chars per call)
    chunk_size = 11000
    chunks = [raw_text[i : i + chunk_size] for i in range(0, min(len(raw_text), 44000), chunk_size)]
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
        parsed = call_gemini_json(
            prompt,
            system_instruction=PYQ_EXTRACTION_SYSTEM_PROMPT,
            temperature=0.05,
            max_tokens=4096,
        )
        if isinstance(parsed, list) and parsed:
            used_llm = True
            for raw_item in parsed:
                if isinstance(raw_item, dict) and str(raw_item.get("question_text") or "").strip():
                    collected.append(
                        _normalize_question_dict(raw_item, len(collected) + 1, subject)
                    )

    if collected:
        return collected, ("gemini_flash" if used_llm else "regex_fallback")

    return _regex_parse_questions(raw_text, subject=subject), "regex_fallback"


def extract_past_paper_from_bytes(
    file_bytes: bytes,
    filename: str,
    *,
    board: str,
    standard: int,
    subject: str,
    medium: str,
    exam_year: int,
) -> Dict[str, Any]:
    """
    Extract structured question JSON from uploaded PDF/DOCX/TXT bytes
    without saving the original file permanently anywhere.
    """
    ext = os.path.splitext(filename or "")[1].lower() or ".pdf"
    if ext not in {".pdf", ".docx", ".txt"}:
        raise ValueError(f"Unsupported file type '{ext}'. Upload PDF, DOCX, or TXT files.")

    tmp_path = None
    raw_text = ""
    meta: Dict[str, Any] = {}

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        if ext == ".pdf":
            raw_text, meta = _extract_text_from_pdf_path(tmp_path)
        elif ext == ".docx":
            raw_text, meta = _extract_text_from_docx_path(tmp_path)
        else:
            raw_text = file_bytes.decode("utf-8", errors="replace")
            meta = {
                "page_count": 1,
                "total_words": len(raw_text.split()),
                "ocr_used": False,
                "file_type": "txt",
            }
    finally:
        # Guarantee zero persistent binary storage on disk
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    normalized_for_hash = re.sub(r"\s+", " ", raw_text or "").strip().lower()
    content_hash = hashlib.sha256(normalized_for_hash.encode("utf-8")).hexdigest() if normalized_for_hash else ""

    questions, mode = _structure_text_with_llm(
        raw_text,
        board=board,
        standard=standard,
        subject=subject,
        medium=medium,
        exam_year=exam_year,
    )

    total_marks = round(sum(float(q.get("marks") or 0.0) for q in questions), 2)
    meta["extractor_mode"] = mode
    meta["original_filename"] = os.path.basename(filename or "paper")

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
