"""
Shared section & instructions builder for online exams, teacher grading, and web results.

Reuses PaperPublishingService.compile_sections(version) so that the PDF/Print/DOCX
export, Student Online Exam, Teacher Grading view, and Student Result page all share
the exact same section structure (A, B, C, ...), titles, instructions, and numbering.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from generation.services.language_service import (
    format_exam_medium_label,
    get_bilingual_header_labels,
    normalize_language_code,
)
from papers.models import PaperVersion
from papers.publishing import PaperPublishingService

DEFAULT_GENERAL_INSTRUCTIONS: List[str] = [
    "Read each question carefully before answering.",
    "All questions are organized into sections matching the official exam paper. You may navigate freely between sections at any time.",
    "Answers are saved automatically as you type or select an option.",
    "Use 'Mark for Review' to bookmark questions you want to revisit before submitting.",
    "Submit the exam before the timer reaches zero. Unsubmitted answers are saved locally and synced when online.",
]

_SECTION_HDR_KEY_MAP = {
    "A": "section_a_title",
    "B": "section_b_title",
    "C": "section_c_title",
    "D": "section_d_title",
    "E": "section_e_title",
}


def resolve_version_language(version: PaperVersion) -> str:
    paper = getattr(version, "paper", None)
    raw = (
        (getattr(version, "constraints_used", None) or {}).get("output_language")
        or (getattr(paper, "specifications", None) or {}).get("output_language")
        or "en"
    )
    return normalize_language_code(raw, default="en")


def resolve_paper_instructions(version: PaperVersion) -> Tuple[str, bool]:
    """
    Return `(instructions_text, default_instructions_used)`.
    Uses custom teacher/paper instructions when present; otherwise returns standard
    online examination rules so students and teachers always see clear guidelines.
    """
    paper = getattr(version, "paper", None)
    custom = str(getattr(paper, "instructions", "") or "").strip()
    if custom:
        return custom, False
    return "\n".join(DEFAULT_GENERAL_INSTRUCTIONS), True


def build_exam_sections_payload(
    version: Optional[PaperVersion],
) -> Dict[str, Any]:
    """
    Compile ordered sections metadata and a `question_id -> section_info` lookup map.

    Returns:
      {
        "output_language": "gu",
        "medium_label": "Gujarati + English",
        "header_labels": {...},
        "instructions": "...",
        "default_instructions_used": bool,
        "sections": [
            {
                "section_code": "A",
                "title": "Section A — Multiple Choice Questions / વિભાગ A — બહુવિકલ્પીય પ્રશ્નો",
                "base_title": "Section A — Multiple Choice Questions",
                "instructions": "...",
                "total_marks": 10.0,
                "question_count": 5,
                "question_ids": [101, 102, ...],
            },
            ...
        ],
        "question_section_map": {
            101: {
                "section_code": "A",
                "section_title": "...",
                "section_question_number": 1,
                "global_question_number": 1,
            },
            ...
        },
      }
    """
    if version is None:
        hdr = get_bilingual_header_labels("en")
        return {
            "output_language": "en",
            "medium_label": format_exam_medium_label("en"),
            "header_labels": hdr,
            "instructions": "\n".join(DEFAULT_GENERAL_INSTRUCTIONS),
            "default_instructions_used": True,
            "sections": [],
            "question_section_map": {},
        }

    lang_code = resolve_version_language(version)
    hdr = get_bilingual_header_labels(lang_code)
    instructions_text, used_default = resolve_paper_instructions(version)

    pub_sections = PaperPublishingService().compile_sections(version)
    sections_out: List[Dict[str, Any]] = []
    q_map: Dict[int, Dict[str, Any]] = {}

    for sec in pub_sections:
        base_title = sec.title
        display_title = base_title
        if hdr.get("bilingual") and sec.section_code in _SECTION_HDR_KEY_MAP:
            reg_title = hdr[_SECTION_HDR_KEY_MAP[sec.section_code]]["primary"]
            if reg_title and reg_title not in base_title:
                display_title = f"{base_title} / {reg_title}"

        q_ids: List[int] = []
        for q in sec.questions:
            qid = q.question_id
            if qid is not None:
                try:
                    qid_int = int(qid)
                except (TypeError, ValueError):
                    qid_int = qid
                q_ids.append(qid_int)
                q_map[qid_int] = {
                    "section_code": sec.section_code,
                    "section_title": display_title,
                    "section_question_number": q.section_question_number,
                    "global_question_number": q.global_question_number,
                }

        sections_out.append(
            {
                "section_code": sec.section_code,
                "title": display_title,
                "base_title": base_title,
                "instructions": sec.instructions or "",
                "total_marks": float(sec.total_marks or 0),
                "question_count": len(sec.questions),
                "question_ids": q_ids,
            }
        )

    return {
        "output_language": hdr["primary_language"],
        "medium_label": format_exam_medium_label(lang_code),
        "header_labels": hdr,
        "instructions": instructions_text,
        "default_instructions_used": used_default,
        "sections": sections_out,
        "question_section_map": q_map,
    }
