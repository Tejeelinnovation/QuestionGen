"""
Hybrid PYQ Frequency Analyzer & Textbook-Enriched Summary Notes Generator.

Combines:
1. Deterministic normalization & lexical similarity via DuplicateQuestionDetector.
2. Optional Gemini Flash semantic topic canonicalization & concept clustering.
3. Exact Python/SQL repeat-frequency, marks-weightage, and format statistics.
4. Textbook grounding from content (Book/Topic/Question) and content_ingestion
   (IngestionJob/ExtractedItem definitions, formulas, summaries).
5. Gemini Flash grounded revision notes synthesis (with deterministic fallback).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from django.db.models import Q

from content.models import Book, Question as BankQuestion, Topic
from content_ingestion.models import ExtractedItem, IngestionJob, ItemType, JobStatus
from generation.duplicate_detector import DuplicateQuestionDetector
from pyq.services import llm_client

logger = logging.getLogger(__name__)


CLUSTER_SYSTEM_PROMPT = """
You are an academic syllabus analyst. You are given a numbered list of extracted exam questions
from past-year question papers for one subject and class.
Group paraphrased or conceptually identical questions and standardize noisy topic names.

Return ONLY a JSON object with:
{
  "topic_aliases": {
    "<original topic string>": "<Clean Standardized Syllabus Topic Name>"
  },
  "concept_clusters": [
    {
      "concept_title": "Short canonical concept title (3-7 words)",
      "topic_name": "Clean Standardized Syllabus Topic Name",
      "question_indices": [0, 4, 9]
    }
  ]
}
Only include clusters with 2 or more question_indices that genuinely test the same concept.
"""


NOTES_SYSTEM_PROMPT = """
You are an expert subject educator creating high-yield Exam Revision Summary Notes
from previous-year paper trends and (when available) textbook definitions/formulas.

For EACH topic in the input list, produce crisp, accurate, exam-focused summary notes.
Preserve all math/chemical formulas in valid LaTeX ($...$).
Preserve the medium/language of the subject (e.g. Hindi/Urdu/English) when questions are in that language.

Return ONLY a JSON array of objects matching this schema:
[
  {
    "topic_name": "Exact topic_name from input",
    "overview": "2-3 sentence high-yield summary of why this topic matters and what examiners focus on.",
    "key_points": [
      "Clear, concise revision bullet point with definitions/rules/facts",
      "..."
    ],
    "must_know_formulas": [
      "LaTeX formula or key equation / rule with brief meaning (empty list if purely theoretical)"
    ],
    "common_question_patterns": [
      "How examiners repeatedly ask this (e.g. '3M derivation of...', '1M MCQ on...')"
    ],
    "exam_tips": [
      "Practical scoring tip or common mistake to avoid"
    ]
  }
]
"""


def _safe_str(val: Any) -> str:
    return str(val or "").strip()


def _lookup_textbook_context(
    *,
    subject: str,
    standard: int | str | None,
    academic_level: str = "",
    school_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Retrieve matching textbook definitions, formulas, summaries, and topic names
    from both `content` and `content_ingestion` apps for grounding summary notes.
    """
    matched_titles: List[str] = []
    topic_snippets: Dict[str, List[str]] = defaultdict(list)
    topic_diagrams: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    general_snippets: List[str] = []

    subj_clean = (subject or "").strip()
    if not subj_clean:
        return {"matched_titles": [], "topic_snippets": {}, "topic_diagrams": {}, "general_snippets": []}

    # 1. Check structured Question Bank (`content.Book` -> `Chapter` -> `Topic` -> `Question`)
    lvl_clean = (academic_level or (f"Class {standard}" if isinstance(standard, int) else str(standard or ""))).strip()
    grade_variants = {lvl_clean.lower()}
    if isinstance(standard, int):
        grade_variants.update({str(standard), f"class {standard}", f"grade {standard}"})
    books_qs = Book.objects.filter(is_active=True, subject__icontains=subj_clean)
    matched_books = [
        b
        for b in books_qs
        if not b.grade
        or (isinstance(standard, int) and str(standard) in str(b.grade))
        or str(b.grade).strip().lower() in grade_variants
        or (lvl_clean and lvl_clean.lower() in str(b.grade).lower())
    ]
    for book in matched_books[:4]:
        matched_titles.append(f"{book.title} ({book.board})")
        topics = Topic.objects.filter(chapter__book=book).select_related("chapter")[:40]
        for t in topics:
            qs = BankQuestion.objects.filter(topic=t, is_active=True)[:4]
            for q in qs:
                ans = _safe_str(q.correct_answer)
                snippet = f"[{t.chapter.title} / {t.name}] Q: {q.question_text[:180]}"
                if ans and len(ans) > 2:
                    snippet += f" | Key Point: {ans[:200]}"
                topic_snippets[t.name.lower()].append(snippet)
                if len(general_snippets) < 30:
                    general_snippets.append(snippet)

    # 2. Check ingested Textbooks (`content_ingestion.IngestionJob` -> `ExtractedItem`)
    jobs_qs = IngestionJob.objects.filter(
        status=JobStatus.COMPLETED,
        subject__icontains=subj_clean,
    )
    if isinstance(standard, int):
        jobs_qs = jobs_qs.filter(Q(standard=standard) | Q(standard__isnull=True))
    elif lvl_clean:
        jobs_qs = jobs_qs.filter(Q(academic_level__icontains=lvl_clean) | Q(academic_level=""))
    if school_id is not None:
        jobs_qs = jobs_qs.filter(Q(school_id=school_id) | Q(school__isnull=True))

    for job in jobs_qs.order_by("-created_at")[:3]:
        label = f"{job.title} ({job.board or 'Ingested Textbook'})"
        if label not in matched_titles:
            matched_titles.append(label)

        items = (
            ExtractedItem.objects.filter(
                job=job,
                item_type__in=[
                    ItemType.DEFINITION,
                    ItemType.FORMULA,
                    ItemType.SUMMARY,
                    ItemType.SOLVED_EXAMPLE,
                    ItemType.PARAGRAPH,
                    ItemType.DIAGRAM,
                ],
            )
            .select_related("chapter")
            .order_by("page__page_number", "id")[:100]
        )
        for item in items:
            chap_title = item.chapter.title if item.chapter else ""
            head = _safe_str(item.heading)
            key = (chap_title or head or "general").lower()
            if item.item_type == ItemType.DIAGRAM:
                img_u = _safe_str(item.image_path)
                if img_u.startswith("http") and len(topic_diagrams[key]) < 3:
                    topic_diagrams[key].append(
                        {
                            "url": img_u,
                            "caption": _safe_str(item.image_caption or item.image_description or head or "Textbook diagram")[:160],
                            "type": "diagram",
                            "source": "Textbook",
                        }
                    )
                continue
            eqs = ", ".join(str(e) for e in (item.latex_equations or [])[:4])
            body = _safe_str(item.content)[:260]
            line = f"[{item.item_type}] {chap_title} {head}: {body}"
            if eqs:
                line += f" | Formulas: {eqs}"
            if len(topic_snippets[key]) < 6:
                topic_snippets[key].append(line)
            if len(general_snippets) < 40:
                general_snippets.append(line)

    return {
        "matched_titles": matched_titles,
        "topic_snippets": dict(topic_snippets),
        "topic_diagrams": dict(topic_diagrams),
        "general_snippets": general_snippets,
    }


def _find_grounding_for_topic(topic_name: str, textbook_ctx: Dict[str, Any]) -> List[str]:
    """Match textbook snippets relevant to a given PYQ topic name."""
    topic_snippets: Dict[str, List[str]] = textbook_ctx.get("topic_snippets") or {}
    if not topic_snippets:
        return []

    t_words = {w.lower() for w in topic_name.split() if len(w) > 3}
    hits: List[str] = []
    for key, lines in topic_snippets.items():
        if topic_name.lower() in key or key in topic_name.lower() or any(w in key for w in t_words):
            hits.extend(lines[:4])
    if not hits:
        # Fallback: scan general snippets for keyword overlap
        for line in textbook_ctx.get("general_snippets") or []:
            low = line.lower()
            if any(w in low for w in t_words):
                hits.append(line)
            if len(hits) >= 4:
                break
    return hits[:5]


def _lexical_cluster_questions(
    flat_questions: List[Dict[str, Any]],
    detector: DuplicateQuestionDetector,
) -> List[Dict[str, Any]]:
    """
    Group lexically similar / repeated questions across papers using
    DuplicateQuestionDetector (Jaccard + sequence ratio >= 0.62).
    """
    clusters: List[Dict[str, Any]] = []
    assigned: set[int] = set()

    for i, qi in enumerate(flat_questions):
        if i in assigned:
            continue
        group = [i]
        for j in range(i + 1, len(flat_questions)):
            if j in assigned:
                continue
            qj = flat_questions[j]
            sim = detector.calculate_similarity(qi["question_text"], qj["question_text"])
            if sim >= 0.45:
                group.append(j)

        if len(group) >= 2:
            for idx in group:
                assigned.add(idx)
            clusters.append(
                {
                    "concept_title": qi.get("concept_tag") or qi.get("topic_name") or "Repeated Concept",
                    "topic_name": qi.get("topic_name") or "General",
                    "question_indices": group,
                }
            )
    return clusters


def _semantic_canonicalize_and_cluster(
    flat_questions: List[Dict[str, Any]],
    *,
    subject: str,
    standard: int,
    detector: DuplicateQuestionDetector,
) -> tuple[Dict[str, str], List[Dict[str, Any]]]:
    """
    Use Gemini Flash to canonicalize topic aliases and find paraphrased
    repeated questions; merge with deterministic lexical clusters.
    """
    lexical_clusters = _lexical_cluster_questions(flat_questions, detector)
    if not flat_questions:
        return {}, lexical_clusters

    # Keep prompt compact (up to 160 questions)
    sample_items = flat_questions[:160]
    lines = [
        f"[{idx}] (Year {q['exam_year']}, {q['marks']}M, Topic: {q['topic_name']}) {q['question_text'][:220]}"
        for idx, q in enumerate(sample_items)
    ]
    prompt = (
        f"Subject: {subject} | Class: {standard}\n"
        f"Total Questions Listed: {len(sample_items)}\n\n"
        + "\n".join(lines)
    )

    ai_resp = llm_client.call_gemini_json(
        prompt,
        system_instruction=CLUSTER_SYSTEM_PROMPT,
        temperature=0.05,
        max_tokens=4096,
        timeout=35,
        max_retries=1,
    )
    if not isinstance(ai_resp, dict):
        return {}, lexical_clusters

    raw_aliases = ai_resp.get("topic_aliases")
    aliases: Dict[str, str] = {}
    if isinstance(raw_aliases, dict):
        for k, v in raw_aliases.items():
            ks = _safe_str(k)
            vs = _safe_str(v)
            if ks and vs:
                aliases[ks] = vs[:140]

    ai_clusters: List[Dict[str, Any]] = []
    seen_sets: List[set[int]] = []
    for cl in ai_resp.get("concept_clusters") or []:
        if not isinstance(cl, dict):
            continue
        idxs = [
            int(x)
            for x in (cl.get("question_indices") or [])
            if isinstance(x, (int, float)) and 0 <= int(x) < len(flat_questions)
        ]
        unique_idxs = sorted(set(idxs))
        if len(unique_idxs) < 2:
            continue
        idx_set = set(unique_idxs)
        seen_sets.append(idx_set)
        ai_clusters.append(
            {
                "concept_title": _safe_str(cl.get("concept_title"))[:120] or "Repeated Concept",
                "topic_name": _safe_str(cl.get("topic_name"))[:140]
                or aliases.get(flat_questions[unique_idxs[0]]["topic_name"], flat_questions[unique_idxs[0]]["topic_name"]),
                "question_indices": unique_idxs,
            }
        )

    # Add non-overlapping lexical clusters
    for lc in lexical_clusters:
        lc_set = set(lc["question_indices"])
        if not any(len(lc_set & s) >= 2 for s in seen_sets):
            ai_clusters.append(lc)

    return aliases, ai_clusters


def _select_topic_visual_aids(
    topic_dict: Dict[str, Any],
    *,
    topic_visual_candidates: List[Dict[str, Any]],
    textbook_ctx: Dict[str, Any],
    enrich_with_textbook: bool,
) -> List[Dict[str, Any]]:
    """
    Selectively attach up to 2 high-yield, non-duplicate diagrams/tables ONLY for
    important (HIGH or MEDIUM priority) topics so summary notes stay concise.
    """
    if topic_dict.get("priority") not in {"HIGH", "MEDIUM"}:
        return []

    selected: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_captions: set[str] = set()

    def _add_candidate(item: Dict[str, Any]) -> bool:
        url = _safe_str(item.get("url"))
        if not url or url in seen_urls:
            return False
        cap = _safe_str(item.get("caption") or "Reference diagram")
        cap_key = cap.lower()
        if cap_key in seen_captions and len(selected) >= 1:
            return False
        seen_urls.add(url)
        seen_captions.add(cap_key)
        selected.append(
            {
                "url": url,
                "caption": cap[:160],
                "type": _safe_str(item.get("type") or "diagram"),
                "exam_year": item.get("exam_year"),
                "source": _safe_str(item.get("source") or "Past Paper"),
            }
        )
        return len(selected) >= 2

    # Prefer visuals from higher-mark past questions first
    sorted_pyq = sorted(
        topic_visual_candidates,
        key=lambda v: (float(v.get("marks") or 0.0), int(v.get("exam_year") or 0)),
        reverse=True,
    )
    for vis in sorted_pyq:
        if _add_candidate(vis):
            return selected

    if enrich_with_textbook:
        t_name = _safe_str(topic_dict.get("topic_name")).lower()
        t_words = {w for w in t_name.split() if len(w) > 3}
        for key, tb_list in (textbook_ctx.get("topic_diagrams") or {}).items():
            if t_name in key or key in t_name or any(w in key for w in t_words):
                for tb_vis in tb_list:
                    if _add_candidate(tb_vis):
                        return selected

    return selected


def _synthesize_topic_notes(
    ranked_topics: List[Dict[str, Any]],
    *,
    subject: str,
    standard: int,
    board: str,
    medium: str,
    textbook_ctx: Dict[str, Any],
    enrich_with_textbook: bool,
    visuals_by_topic: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """
    Generate structured high-yield Summary Notes for top ranked topics,
    grounded in repeated PYQ questions and matched textbook snippets.
    """
    top_topics = ranked_topics[:8]
    if not top_topics:
        return []

    batch_payload = []
    grounding_map: Dict[str, List[str]] = {}

    for t in top_topics:
        t_name = t["topic_name"]
        tb_hits = _find_grounding_for_topic(t_name, textbook_ctx) if enrich_with_textbook else []
        grounding_map[t_name] = tb_hits
        batch_payload.append(
            {
                "topic_name": t_name,
                "priority": t["priority"],
                "years_appeared": t["years_appeared"],
                "repeat_years_count": t["repeat_years_count"],
                "total_marks": t["total_marks"],
                "question_types": t["format_breakdown"],
                "sample_questions": [sq["question_text"][:260] for sq in t["sample_questions"][:6]],
                "textbook_excerpts": tb_hits,
            }
        )

    # Process in batches of 4 topics so Gemini never truncates output
    notes_by_topic: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(batch_payload), 4):
        chunk = batch_payload[start : start + 4]
        prompt = (
            f"Curriculum: {board} Class {standard} {subject} ({medium} Medium)\n"
            f"Topics & Evidence JSON:\n{chunk}"
        )
        ai_notes = llm_client.call_gemini_json(
            prompt,
            system_instruction=NOTES_SYSTEM_PROMPT,
            temperature=0.2,
            max_tokens=8192,
            timeout=35,
            max_retries=1,
        )
        if isinstance(ai_notes, list):
            for entry in ai_notes:
                if isinstance(entry, dict) and _safe_str(entry.get("topic_name")):
                    notes_by_topic[_safe_str(entry["topic_name"]).lower()] = entry

    final_notes: List[Dict[str, Any]] = []
    for t in top_topics:
        t_name = t["topic_name"]
        ai_entry = notes_by_topic.get(t_name.lower())
        tb_hits = grounding_map.get(t_name, [])
        tb_grounded = bool(tb_hits)
        visual_aids = _select_topic_visual_aids(
            t,
            topic_visual_candidates=(visuals_by_topic or {}).get(t_name, []),
            textbook_ctx=textbook_ctx,
            enrich_with_textbook=enrich_with_textbook,
        )

        if ai_entry:
            final_notes.append(
                {
                    "topic_name": t_name,
                    "priority": t["priority"],
                    "repeat_years_count": t["repeat_years_count"],
                    "years_appeared": t["years_appeared"],
                    "total_marks": t["total_marks"],
                    "avg_marks_per_paper": t["avg_marks_per_paper"],
                    "weightage_percent": t["weightage_percent"],
                    "textbook_grounded": tb_grounded,
                    "overview": _safe_str(ai_entry.get("overview"))
                    or f"Asked in {t['repeat_years_count']} paper year(s) for {t['total_marks']} total marks.",
                    "key_points": [
                        _safe_str(x) for x in (ai_entry.get("key_points") or []) if _safe_str(x)
                    ][:8],
                    "must_know_formulas": [
                        _safe_str(x) for x in (ai_entry.get("must_know_formulas") or []) if _safe_str(x)
                    ][:6],
                    "common_question_patterns": [
                        _safe_str(x) for x in (ai_entry.get("common_question_patterns") or []) if _safe_str(x)
                    ][:5],
                    "exam_tips": [
                        _safe_str(x) for x in (ai_entry.get("exam_tips") or []) if _safe_str(x)
                    ][:4],
                    "sample_pyqs": t["sample_questions"][:5],
                    "visual_aids": visual_aids,
                }
            )
        else:
            # Deterministic offline fallback summary note
            key_pts = [
                f"Focus on core concept: {sq.get('concept_tag') or t_name} ({sq.get('exam_year')}, {sq.get('marks')}M)."
                for sq in t["sample_questions"][:5]
            ]
            if tb_hits:
                key_pts.extend(tb_hits[:2])
            patterns = [
                f"{q_type}: {cnt} question(s) observed across analyzed papers."
                for q_type, cnt in t["format_breakdown"].items()
            ]
            final_notes.append(
                {
                    "topic_name": t_name,
                    "priority": t["priority"],
                    "repeat_years_count": t["repeat_years_count"],
                    "years_appeared": t["years_appeared"],
                    "total_marks": t["total_marks"],
                    "avg_marks_per_paper": t["avg_marks_per_paper"],
                    "weightage_percent": t["weightage_percent"],
                    "textbook_grounded": tb_grounded,
                    "overview": (
                        f"High-priority revision area appearing across {t['repeat_years_count']} "
                        f"distinct year(s) ({', '.join(str(y) for y in t['years_appeared'])}) "
                        f"with {t['total_marks']} cumulative marks."
                    ),
                    "key_points": key_pts,
                    "must_know_formulas": [],
                    "common_question_patterns": patterns,
                    "exam_tips": [
                        "Practice past questions from this topic within the observed mark range."
                    ],
                    "sample_pyqs": t["sample_questions"][:5],
                    "visual_aids": visual_aids,
                }
            )

    return final_notes


def analyze_past_papers(
    papers: Iterable[Any],
    *,
    board: str,
    standard: int | str | None,
    subject: str,
    medium: str,
    academic_level: str = "",
    school_id: Optional[int] = None,
    enrich_with_textbook: bool = True,
) -> Dict[str, Any]:
    """
    Run full hybrid frequency analysis + textbook-grounded summary notes
    across a collection of PastPaperDocument instances.
    """
    paper_list = list(papers)
    flat_questions: List[Dict[str, Any]] = []
    years_set: set[int] = set()
    paper_ids: List[int] = []

    for doc in paper_list:
        paper_ids.append(doc.id)
        years_set.add(int(doc.exam_year))
        doc_assets = {
            str(a.get("asset_id")): a
            for a in ((doc.extraction_metadata or {}).get("visual_assets") or [])
            if isinstance(a, dict) and a.get("asset_id") and a.get("url")
        }
        for q in doc.questions_json or []:
            if not isinstance(q, dict) or not _safe_str(q.get("question_text")):
                continue
            q_vis = [
                {
                    "url": doc_assets[r]["url"],
                    "caption": doc_assets[r].get("caption") or "",
                    "type": doc_assets[r].get("type") or "diagram",
                    "exam_year": int(doc.exam_year),
                    "marks": float(q.get("marks") or 1.0),
                    "source": "Past Paper",
                }
                for r in (q.get("visual_refs") or [])
                if str(r) in doc_assets
            ]
            flat_questions.append(
                {
                    "paper_id": doc.id,
                    "paper_title": doc.title,
                    "exam_year": int(doc.exam_year),
                    "source_type": doc.source_type,
                    "question_no": _safe_str(q.get("question_no")),
                    "question_text": _safe_str(q.get("question_text")),
                    "marks": float(q.get("marks") or 1.0),
                    "question_type": _safe_str(q.get("question_type")) or "SHORT_ANSWER",
                    "topic_name": _safe_str(q.get("topic_name")) or f"{subject} General",
                    "concept_tag": _safe_str(q.get("concept_tag")),
                    "visual_items": q_vis,
                    "visual_urls": [v["url"] for v in q_vis],
                }
            )

    detector = DuplicateQuestionDetector(default_threshold=0.62)
    topic_aliases, raw_clusters = _semantic_canonicalize_and_cluster(
        flat_questions,
        subject=subject,
        standard=standard,
        detector=detector,
    )

    # Apply canonical topic names
    for q in flat_questions:
        orig_topic = q["topic_name"]
        q["topic_name"] = topic_aliases.get(orig_topic, orig_topic)

    # Deterministic per-topic statistics
    papers_count = max(1, len(paper_list))
    total_marks_all = sum(q["marks"] for q in flat_questions) or 1.0
    topic_buckets: Dict[str, Dict[str, Any]] = {}

    visuals_by_topic: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for q in flat_questions:
        t_name = q["topic_name"]
        if q.get("visual_items"):
            visuals_by_topic[t_name].extend(q["visual_items"])
        bucket = topic_buckets.setdefault(
            t_name,
            {
                "topic_name": t_name,
                "years_set": set(),
                "paper_ids_set": set(),
                "question_count": 0,
                "total_marks": 0.0,
                "format_breakdown": defaultdict(int),
                "sample_questions": [],
            },
        )
        bucket["years_set"].add(q["exam_year"])
        bucket["paper_ids_set"].add(q["paper_id"])
        bucket["question_count"] += 1
        bucket["total_marks"] += q["marks"]
        bucket["format_breakdown"][q["question_type"]] += 1
        if len(bucket["sample_questions"]) < 8:
            bucket["sample_questions"].append(
                {
                    "exam_year": q["exam_year"],
                    "marks": q["marks"],
                    "question_type": q["question_type"],
                    "question_text": q["question_text"],
                    "concept_tag": q["concept_tag"],
                    "visual_urls": q.get("visual_urls") or [],
                }
            )

    ranked_topics: List[Dict[str, Any]] = []
    for t_name, b in topic_buckets.items():
        years_list = sorted(b["years_set"])
        repeat_years = len(years_list)
        total_m = round(b["total_marks"], 2)
        weight_pct = round((total_m / total_marks_all) * 100.0, 1)
        avg_m = round(total_m / papers_count, 2)

        if (repeat_years >= max(2, papers_count // 2)) or weight_pct >= 12.0:
            priority = "HIGH"
        elif repeat_years >= 2 or weight_pct >= 6.0:
            priority = "MEDIUM"
        else:
            priority = "LOW"

        ranked_topics.append(
            {
                "topic_name": t_name,
                "years_appeared": years_list,
                "repeat_years_count": repeat_years,
                "papers_appeared_count": len(b["paper_ids_set"]),
                "question_count": b["question_count"],
                "total_marks": total_m,
                "avg_marks_per_paper": avg_m,
                "weightage_percent": weight_pct,
                "priority": priority,
                "format_breakdown": dict(b["format_breakdown"]),
                "sample_questions": sorted(
                    b["sample_questions"], key=lambda x: x["exam_year"], reverse=True
                ),
            }
        )

    ranked_topics.sort(
        key=lambda x: (x["repeat_years_count"], x["total_marks"], x["question_count"]),
        reverse=True,
    )

    # Build formatted repeated concept clusters
    repeated_clusters: List[Dict[str, Any]] = []
    for cl in raw_clusters:
        idxs = cl.get("question_indices") or []
        members = [flat_questions[i] for i in idxs if 0 <= i < len(flat_questions)]
        if len(members) < 2:
            continue
        cl_years = sorted({m["exam_year"] for m in members})
        repeated_clusters.append(
            {
                "concept_title": cl["concept_title"],
                "topic_name": topic_aliases.get(cl["topic_name"], cl["topic_name"]),
                "repeat_count": len(members),
                "years_appeared": cl_years,
                "total_marks": round(sum(m["marks"] for m in members), 2),
                "occurrences": [
                    {
                        "exam_year": m["exam_year"],
                        "marks": m["marks"],
                        "question_type": m["question_type"],
                        "question_text": m["question_text"],
                        "visual_urls": m.get("visual_urls") or [],
                    }
                    for m in sorted(members, key=lambda x: x["exam_year"], reverse=True)
                ],
            }
        )
    repeated_clusters.sort(
        key=lambda c: (len(c["years_appeared"]), c["repeat_count"], c["total_marks"]),
        reverse=True,
    )

    textbook_ctx = (
        _lookup_textbook_context(
            subject=subject,
            standard=standard,
            academic_level=academic_level,
            school_id=school_id,
        )
        if enrich_with_textbook
        else {"matched_titles": [], "topic_snippets": {}, "general_snippets": []}
    )
    matched_titles = textbook_ctx.get("matched_titles") or []
    textbook_enriched = bool(matched_titles)

    summary_notes = _synthesize_topic_notes(
        ranked_topics,
        subject=subject,
        standard=standard,
        board=board,
        medium=medium,
        textbook_ctx=textbook_ctx,
        enrich_with_textbook=enrich_with_textbook,
        visuals_by_topic=visuals_by_topic,
    )

    return {
        "paper_ids": paper_ids,
        "years_covered": sorted(years_set),
        "papers_analyzed_count": len(paper_list),
        "total_questions_analyzed": len(flat_questions),
        "textbook_enriched": textbook_enriched,
        "matched_textbook_titles": matched_titles,
        "topic_stats": ranked_topics,
        "repeated_clusters": repeated_clusters[:25],
        "summary_notes": summary_notes,
    }
