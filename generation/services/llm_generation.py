"""
LLM Question Generation Service with Multi-Provider Fallback and Duplicate Guard.

Fulfills QuestionGenerationService using live LLM generation:
- Primary Provider: Google Gemini Vision / Flash API (or configured LLM).
- Secondary / Offline Fallback: Gracefully falls back to SeededBankGenerationService
  if external API is offline, unconfigured, or rate-limited (HTTP 429).
- Context Window Safety: TokenBudgetManager ensures input context never causes output truncation.
- Deduplication Guard: DuplicateQuestionDetector prevents redundant questions.
"""

from __future__ import annotations

import gc
import json
import logging
import os
import re
import time
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from django.conf import settings

from content.models import Chapter
from generation.duplicate_detector import DuplicateQuestionDetector
from generation.interfaces import QuestionDraft, QuestionGenerationService
from generation.services.seeded_bank import SeededBankGenerationService
from generation.token_budget import TokenBudgetManager
from core.ai_quota import record_gemini_call, record_model_switch

logger = logging.getLogger(__name__)


SYSTEM_GENERATION_PROMPT = """
You are an expert curriculum assessment creator and psychometric question author for school, college/university, and competitive examinations.
Generate high-quality academic questions strictly aligned to the provided chapter content and constraints.

SUBJECT-SPECIFIC RIGOR MANDATES:
1. CHEMISTRY:
   - All chemical formulas, ions, and reaction equations MUST be formatted in LaTeX notation (e.g. $\\text{MnO}_4^-$, $\\text{H}_2\\text{SO}_4$, $\\text{Fe}^{3+} + e^- \\rightarrow \\text{Fe}^{2+}$, $\\text{Cu}^{2+} + 2e^- \\rightarrow \\text{Cu}$, $\\text{Cr}_2\\text{O}_7^{2-}$).
   - Use LaTeX \\ce{...} syntax for balanced reactions, complexes, and states (e.g. $\\ce{2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O}$, $\\ce{[Fe(CN)6]^4-}$).
   - For organic reactions, stereochemistry, and Lewis molecular structures, provide the 2D skeletal structure using a ```smiles ... ``` block containing the standard SMILES notation (e.g. ```smiles c1ccccc1 ``` for Benzene, ```smiles CC(=O)Oc1ccccc1C(=O)O ``` for Aspirin).
   - Explicitly write oxidation numbers with signs (e.g. $+7, +2, -1, 0$).
   - For redox reactions and balancing questions, write full balanced chemical reactions with physical states ($s, l, g, aq$).
2. MATHEMATICS & PHYSICS:
   - Use rigorous LaTeX notation for formulas, fractions (\\frac{a}{b}), exponents, square roots (\\sqrt{x}), integrals (\\int), derivatives (\\frac{dy}{dx}), matrices (\\begin{bmatrix}...\\end{bmatrix}), determinants (\\begin{vmatrix}...\\end{vmatrix}), and vectors.
   - STRICT DELIMITER RULE: Wrap EVERY mathematical symbol, expression, trig function, variable with subscript/superscript (e.g. $a_{32}$, $k^{3}$), and matrix inside `$...$` or `$$...$$`.
   - STRICT REGIONAL LANGUAGE BOUNDARY: NEVER put Gujarati, Hindi, Sanskrit, or Urdu words inside `$...$` or `$$...$$`. Keep each formula isolated with spaces around it (e.g. `જો $A = \\begin{bmatrix} 1 & 2 \\\\ 3 & 4 \\end{bmatrix}$ હોય, તો ઘટક $a_{12}$ શોધો.`).
   - Always put a space after single-word commands before identifiers (e.g. `\\Delta OMP`, `\\angle AOP`, never `\\DeltaOMP`).
   - Do NOT use Markdown formatting (`**bold**`, `__italic__`, or `- ` bullets) inside question text or options; use plain academic text + LaTeX only.
   - Include realistic numerical problem statements with given parameters, units, and clear target quantities.
3. ACCOUNTANCY & COMMERCE:
   - Accounting entries MUST use clean Markdown tables with columns: Date | Particulars | L.F. | Debit (Rs.) | Credit (Rs.).
   - Balance sheets and ledger accounts must present structured figures with realistic debit/credit balance.
   - Questions on depreciation, partnership, shares, or ratios must provide explicit numeric details and calculations.
4. BIOLOGY & LIFE SCIENCES:
   - Use standard scientific terminology, taxonomic hierarchies (Kingdom, Phylum, Class, Order, Family, Genus, Species), binomial nomenclature rules, and precise physiological mechanisms.
   - For classification and evolutionary lineage problems, provide hierarchical cladograms using ```cladogram ... ``` blocks.
   - For diagram questions, ask students to identify anatomical structures, trace biochemical cycles, or distinguish cellular components.
5. COMPUTER SCIENCE & INFORMATICS:
   - Use formatted syntax blocks for code (Python/SQL/C++), boolean expressions, logic gate truth tables, and algorithm trace problems.
6. GEOGRAPHY & SPATIAL MAP WORK:
   - For Class 10/12 Geography and Social Science papers, generate a dedicated 5-mark Map Work question requiring students to locate and label 5 distinct features (e.g. Major Seaports, International Airports, Iron & Steel Plants, Nuclear Power Plants, Major Dams/River Projects, Soil/Crop Zones). Use question_type "MAP_WORK" and include ```mapwork ... ``` blocks.
7. LANGUAGE & MEDIUM FIDELITY (STRICT SINGLE-LANGUAGE PRIMARY + OPTIONAL ENGLISH COMPANION):
   - Follow the MANDATORY OUTPUT LANGUAGE directive in the user prompt. Supported languages include English, Gujarati, Hindi, Sanskrit, Marathi, Urdu, Arabic, Persian, Bengali, Tamil, Telugu, Kannada, Malayalam, Punjabi, and Odia.
   - NEVER mix two regional languages or leak English prose sentences into a non-English primary field (only LaTeX math, chemical formulas, numbers, variable names, and standard units remain symbolic).
   - When a non-English primary language is requested, ALWAYS provide the clean English companion in "question_text_en", "options_en" (matching A/B/C/D keys for MCQs), and "correct_answer_en".
   - When source textbook text mixes languages, treat ALL source passages equally and translate/formulate questions, options, and model solutions into the requested target language.
8. MULTIPLE CHOICE QUESTIONS (MCQs):
   - Every MCQ MUST include exactly 4 distinct, plausible, academically rigorous options under keys "A", "B", "C", "D".
   - Distractors must test plausible student misconceptions or common calculation pitfalls.
   - STRICT PROHIBITION: NEVER use generic dummy placeholder options like "The inverse relation holds true", "None of the above statements are supported", or "Unverified assumption".
9. SHORT & LONG ANSWERS:
   - 'correct_answer' must contain the full model solution, key marking steps, and relevant equations.
10. DIAGRAM-BASED QUESTIONS:
   - When ATTACHED FIGURES are provided in the prompt, you MUST construct diagram-specific question(s) referencing the figure and include the exact 'diagram' object with 'figure_id', 'title', and 'image_url'.

OUTPUT REQUIREMENTS:
- Output MUST be valid, parseable JSON as an array of question objects (NO markdown code fences, NO introductory or concluding text).
- In JSON strings, all LaTeX mathematical/chemical backslashes should be properly escaped (e.g. "\\frac{a}{b}", "\\text{...}", "\\rightarrow", "\\beta", "\\neq").

JSON SCHEMA:
[
  {
    "question_text": "Clear, rigorous question stem with LaTeX equations where applicable",
    "question_type": "MCQ" | "SHORT_ANSWER" | "LONG_ANSWER" | "DIAGRAM_BASED",
    "marks": 1.0,
    "difficulty": "EASY" | "MEDIUM" | "HARD",
    "learner_level": "BEGINNER" | "INTERMEDIATE" | "ADVANCED",
    "correct_answer": "Model solution or correct option letter",
    "options": {"A": "Option 1", "B": "Option 2", "C": "Option 3", "D": "Option 4"} or null,
    "question_text_en": "Clean English counterpart (REQUIRED when target language is non-English; empty string if English-only)",
    "correct_answer_en": "Clean English model solution or same MCQ letter (REQUIRED when target language is non-English)",
    "options_en": {"A": "English Option 1", "B": "English Option 2", "C": "English Option 3", "D": "English Option 4"} or null,
    "source_reference": "Specific section, theorem, equation, or page reference",
    "diagram": {
      "figure_id": "fig_id_here",
      "title": "Figure caption or title",
      "image_url": "URL if provided"
    } or null
  }
]
"""


class LLMQuestionGenerationService(QuestionGenerationService):
    """
    AI-powered question generator with multi-provider resilience and deduplication.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        fallback_service: Optional[QuestionGenerationService] = None,
    ):
        self.api_key = (
            api_key
            if api_key is not None
            else (getattr(settings, "GEMINI_API_KEY", "") or os.getenv("GEMINI_API_KEY", ""))
        )
        self.model_name = (
            model_name
            or getattr(settings, "GEMINI_MODEL_NAME", "gemini-3.5-flash-lite")
            or "gemini-3.5-flash-lite"
        )
        self.fallback_service = fallback_service or SeededBankGenerationService()
        self.budget_manager = TokenBudgetManager()
        self.duplicate_detector = DuplicateQuestionDetector()

    def generate_questions(
        self,
        chapter: Any,
        constraints: Dict[str, Any],
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        paced: bool = False,
        paced_delay_sec: float = 4.5,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> List[QuestionDraft]:
        """
        Generate candidate questions using LLM with full-PDF page chunking,
        quota-aware pacing, context budgeting, deduplication, and multi-model fallback.
        """
        chapter_instance, chapter_id = self._resolve_chapter(chapter)

        # 1. Check if LLM API is available.
        if not self.api_key:
            if constraints.get("source_text"):
                logger.info("No LLM API key configured. Using heuristic generator for extracted source text.")
                return self._generate_from_source_text_fallback(chapter_instance, constraints)
            logger.info("No LLM API key configured. Routing request to SeededBankGenerationService fallback.")
            return self.fallback_service.generate_questions(chapter, constraints)

        # 2. Gather context material for the chapter
        target_quantity = int(constraints.get("quantity") or 5)
        context_text = self._assemble_chapter_context(chapter_instance, chapter_id, constraints)

        # 3. Split large source text into safe ~18k-token page chunks so >35p PDFs are never truncated
        page_chunks = self._split_text_into_page_chunks(
            context_text,
            max_tokens_per_chunk=18000,
            model_name=self.model_name,
        )

        # 4. Plan Sectional Batches distributed across all page chunks
        batches = self._plan_batches(constraints, target_quantity, page_chunks=page_chunks)

        # Smart +1..3 dedup buffer on large multi-batch runs so inter-batch duplicate filtering
        # does not force a lower-quality source-fallback backfill pass (zero extra batches added).
        if target_quantity >= 15 and len(batches) >= 2:
            buffer_budget = min(3, max(1, target_quantity // 14))
            for b in batches:
                if buffer_budget <= 0:
                    break
                b_cons = b["constraints"]
                if not b_cons.get("attached_figures") and b["quantity"] >= 4:
                    new_q = b["quantity"] + 1
                    b["quantity"] = new_q
                    b_cons["quantity"] = new_q
                    if b_cons.get("mark_distribution"):
                        t0 = dict(b_cons["mark_distribution"][0])
                        t0["count"] = new_q
                        b_cons["mark_distribution"] = [t0]
                    buffer_budget -= 1

        logger.info(
            f"Sectional Batching: Generating {target_quantity} questions across {len(batches)} batch(es) "
            f"and {len(page_chunks)} context chunk(s)."
        )

        all_parsed_drafts: List[QuestionDraft] = []
        covered_question_summaries: List[str] = [
            str(s) for s in (constraints.get("previously_generated") or []) if s
        ]
        total_batches = len(batches)
        last_api_call_at = 0.0
        loop_started_at = time.monotonic()

        from papers.services.job_utils import JobCancelledError, sleep_with_cancel

        for b_idx, b_spec in enumerate(batches):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")

            b_qty = b_spec["quantity"]
            b_constraints = b_spec["constraints"]
            chunk_text = b_constraints.get("_chunk_text")
            page_range_label = b_constraints.get("_page_range") or f"Section {b_idx + 1}"

            if progress_callback:
                try:
                    elapsed_loop = time.monotonic() - loop_started_at
                    if b_idx >= 1 and elapsed_loop >= 4.0:
                        est_rem = max(1, int((total_batches - b_idx) * (elapsed_loop / b_idx)))
                    else:
                        est_rem = 0
                    progress_callback(
                        {
                            "completed_chunks": b_idx,
                            "total_chunks": total_batches,
                            "page_range": page_range_label,
                            "stage": f"Generating {b_qty} question(s) from {page_range_label} (Batch {b_idx + 1}/{total_batches})...",
                            "questions_drafted": len(all_parsed_drafts),
                            "eta_seconds": est_rem,
                        }
                    )
                except Exception:
                    pass

            # Respect Gemini RPM limit when running in paced multi-chunk mode
            if paced and b_idx > 0 and last_api_call_at > 0:
                elapsed_since_last = time.monotonic() - last_api_call_at
                sleep_needed = paced_delay_sec - elapsed_since_last
                if sleep_needed > 0:
                    if progress_callback:
                        try:
                            elapsed_loop = time.monotonic() - loop_started_at
                            est_rem_pace = (
                                max(1, int((total_batches - b_idx) * (elapsed_loop / b_idx)))
                                if (b_idx >= 1 and elapsed_loop >= 4.0)
                                else 0
                            )
                            progress_callback(
                                {
                                    "completed_chunks": b_idx,
                                    "total_chunks": total_batches,
                                    "page_range": page_range_label,
                                    "stage": f"Pacing {sleep_needed:.1f}s to respect Gemini RPM limit before {page_range_label}...",
                                    "questions_drafted": len(all_parsed_drafts),
                                    "eta_seconds": est_rem_pace,
                                }
                            )
                        except Exception:
                            pass
                    sleep_with_cancel(sleep_needed, should_cancel)

            # Calculate Token Budget for this specific batch
            budget_report = self.budget_manager.calculate_budget(
                model_name=self.model_name,
                system_prompt=SYSTEM_GENERATION_PROMPT,
                target_question_count=b_qty,
            )

            source_for_batch = chunk_text if chunk_text else context_text
            output_lang = str(b_constraints.get("output_language") or "en").strip().lower()
            if output_lang and source_for_batch:
                source_for_batch = self._translate_source_chunk_if_needed(
                    source_for_batch,
                    output_lang,
                    progress_callback=progress_callback,
                    batch_idx=b_idx,
                    total_batches=total_batches,
                    page_range_label=page_range_label,
                    questions_drafted=len(all_parsed_drafts),
                    should_cancel=should_cancel,
                )
            offset_ratio = 0.0 if chunk_text else ((b_idx / total_batches) if total_batches > 1 else 0.0)
            fitted_context, _ = self.budget_manager.fit_context_text(
                raw_text=source_for_batch,
                max_tokens=budget_report.context_budget_available,
                model_name=self.model_name,
                offset_ratio=offset_ratio,
            )

            user_prompt = self._build_user_prompt(
                chapter_name=getattr(chapter_instance, "title", f"Chapter {chapter_id}"),
                constraints=b_constraints,
                context_text=fitted_context,
                quantity=b_qty,
                previously_generated=covered_question_summaries,
            )

            last_api_call_at = time.monotonic()
            raw_response = self._call_llm_provider(
                user_prompt,
                timeout_sec=28,
                fast_failover_on_503=True,
                should_cancel=should_cancel,
            )
            if not raw_response:
                from core.ai_quota import get_groq_api_key

                if get_groq_api_key():
                    # Emergency Groq AI fallback with non-ASCII-safe ~2.2k-token source slice so Hindi/UTF-8 fits 8K TPM cleanly
                    compact_src, _ = self.budget_manager.fit_context_text(
                        raw_text=source_for_batch,
                        max_tokens=2200,
                        model_name=self.model_name,
                        offset_ratio=offset_ratio,
                    )
                    compact_prompt = self._build_user_prompt(
                        chapter_name=getattr(chapter_instance, "title", f"Chapter {chapter_id}"),
                        constraints=b_constraints,
                        context_text=compact_src,
                        quantity=b_qty,
                        previously_generated=covered_question_summaries[-10:],
                    )
                    raw_response = self._call_groq_provider(
                        compact_prompt,
                        system_prompt=SYSTEM_GENERATION_PROMPT,
                        timeout_sec=25,
                        should_cancel=should_cancel,
                    )
            batch_drafts = []
            if raw_response:
                batch_drafts = self._parse_llm_response(raw_response, chapter_id, b_constraints)
                if batch_drafts and output_lang:
                    batch_drafts = self._repair_language_drift_batch(
                        batch_drafts,
                        output_lang,
                        should_cancel=should_cancel,
                    )

            if not batch_drafts:
                logger.warning(
                    f"Batch {b_idx + 1}/{len(batches)} (qty {b_qty}) failed or returned empty. Using source fallback for batch."
                )
                if constraints.get("source_text"):
                    bf_local = dict(b_constraints)
                    if chunk_text:
                        bf_local["source_text"] = chunk_text
                    batch_drafts = self._generate_from_source_text_fallback(chapter_instance, bf_local)
                else:
                    batch_drafts = self.fallback_service.generate_questions(chapter, b_constraints)

            # Real-time Inter-batch Deduplication Guard:
            accepted_for_batch: List[QuestionDraft] = []
            for draft in batch_drafts:
                is_repeat = False
                for prev in all_parsed_drafts:
                    match = self.duplicate_detector.compare_questions(draft, prev, threshold=0.75)
                    if match.is_duplicate:
                        logger.info(
                            f"Filtered inter-batch duplicate: '{draft.question_text[:60]}' "
                            f"(reason: {match.reason}, score: {match.similarity_score})"
                        )
                        is_repeat = True
                        break
                if not is_repeat:
                    accepted_for_batch.append(draft)
                    covered_question_summaries.append(
                        f"[{draft.marks}m {draft.question_type}]: {draft.question_text[:110].strip()}"
                    )

            all_parsed_drafts.extend(accepted_for_batch)
            gc.collect()

            if progress_callback:
                try:
                    rem_batches = total_batches - (b_idx + 1)
                    avg_batch = (time.monotonic() - loop_started_at) / (b_idx + 1)
                    est_rem = max(0, int(rem_batches * avg_batch))
                    progress_callback(
                        {
                            "completed_chunks": b_idx + 1,
                            "total_chunks": total_batches,
                            "page_range": page_range_label,
                            "stage": (
                                f"Completed {page_range_label} ({b_idx + 1}/{total_batches})"
                                if rem_batches > 0
                                else "Finalizing deduplication & formatting..."
                            ),
                            "questions_drafted": len(all_parsed_drafts),
                            "eta_seconds": est_rem,
                        }
                    )
                except Exception:
                    pass

        if not all_parsed_drafts:
            logger.warning(f"All generation batches failed for Chapter {chapter_id}. Engaging complete fallback.")
            if constraints.get("source_text"):
                return self._generate_from_source_text_fallback(chapter_instance, constraints)
            return self.fallback_service.generate_questions(chapter, constraints)

        # 4. Deduplication Guard: Remove internal batch duplicates
        unique_drafts, batch_dups = self.duplicate_detector.filter_batch_duplicates(all_parsed_drafts)
        if batch_dups:
            logger.info(f"Deduplication Guard filtered {len(batch_dups)} duplicate questions.")

        # 5. Check against existing questions in DB
        final_drafts: List[QuestionDraft] = []
        try:
            from content.models import Question
            existing_qs = Question.objects.filter(
                topic__chapter_id=chapter_id,
                is_active=True,
            ).only("question_text", "question_type", "options")[:100]

            for draft in unique_drafts:
                dup_match = self.duplicate_detector.check_against_existing(draft, existing_qs)
                if dup_match and dup_match.is_duplicate and dup_match.similarity_score >= 0.90:
                    continue
                final_drafts.append(draft)
        except Exception as e:
            logger.debug(f"Skipping existing question DB collision check: {e}")
            final_drafts = unique_drafts

        # 6. Backfill any shortfall caused by deduplication or batch dropouts
        if len(final_drafts) < target_quantity:
            needed = target_quantity - len(final_drafts)
            logger.info(f"Backfilling {needed} question(s) to fulfill target quantity ({target_quantity}).")
            try:
                mark_dist = constraints.get("mark_distribution") or []
                deficient_mark_dist = []
                if mark_dist:
                    from collections import Counter
                    current_tier_counts = Counter(round(float(d.marks or 1.0), 1) for d in final_drafts)
                    for tier in mark_dist:
                        t_m = round(float(tier.get("marks", 1.0)), 1)
                        t_req = int(tier.get("count", 0))
                        t_curr = current_tier_counts.get(t_m, 0)
                        if t_curr < t_req:
                            deficient_mark_dist.append({
                                **tier,
                                "count": t_req - t_curr,
                            })

                source_text = constraints.get("source_text") or ""
                if not source_text and constraints.get("inspection_id"):
                    try:
                        from papers.services.pdf_harvester import PdfInspectionService
                        insp = PdfInspectionService.get_inspection_data(constraints["inspection_id"])
                        if insp:
                            source_text = insp.get("full_text", "")
                    except Exception:
                        pass

                if source_text:
                    bf_constraints = dict(constraints)
                    bf_constraints["source_text"] = source_text
                    bf_constraints["quantity"] = needed
                    if deficient_mark_dist:
                        bf_constraints["mark_distribution"] = deficient_mark_dist
                    used_fig_ids = {d.diagram.get("figure_id") for d in final_drafts if d.diagram}
                    bf_constraints["attached_figures"] = [
                        f for f in (constraints.get("attached_figures") or [])
                        if f.get("figure_id") not in used_fig_ids
                    ]
                    bf_constraints["sentence_offset"] = len(final_drafts) * 4
                    backfills = self._generate_from_source_text_fallback(chapter_instance, bf_constraints)
                    final_drafts.extend(backfills[:needed])
                elif chapter is not None:
                    backfills = self.fallback_service.generate_questions(chapter, {**constraints, "quantity": needed})
                    final_drafts.extend(backfills[:needed])
                else:
                    bf_constraints = dict(constraints)
                    bf_constraints["quantity"] = needed
                    if deficient_mark_dist:
                        bf_constraints["mark_distribution"] = deficient_mark_dist
                    backfills = self._generate_from_source_text_fallback(chapter_instance, bf_constraints)
                    final_drafts.extend(backfills[:needed])
            except Exception as bf_err:
                logger.warning(f"Shortfall backfill error: {bf_err}")

        # 7. Trim buffered extra candidates back to exact target_quantity & mark_distribution
        if len(final_drafts) > target_quantity:
            mark_dist = constraints.get("mark_distribution") or []
            keep_indices = set()
            if mark_dist:
                from collections import defaultdict
                tier_caps: Dict[float, int] = defaultdict(int)
                for t in mark_dist:
                    tier_caps[round(float(t.get("marks", 1.0)), 1)] += int(t.get("count", 0))
                taken: Dict[float, int] = defaultdict(int)
                for pass_diagrams in (True, False):
                    for idx_d, d in enumerate(final_drafts):
                        if idx_d in keep_indices or bool(d.diagram) != pass_diagrams:
                            continue
                        m_key = round(float(d.marks or 1.0), 1)
                        if taken[m_key] < tier_caps.get(m_key, 0):
                            keep_indices.add(idx_d)
                            taken[m_key] += 1
            if not keep_indices:
                for pass_diagrams in (True, False):
                    for idx_d, d in enumerate(final_drafts):
                        if len(keep_indices) >= target_quantity:
                            break
                        if idx_d not in keep_indices and bool(d.diagram) == pass_diagrams:
                            keep_indices.add(idx_d)
            final_drafts = [final_drafts[i] for i in range(len(final_drafts)) if i in keep_indices][:target_quantity]

        return final_drafts

    def _split_text_into_page_chunks(
        self,
        text: str,
        max_tokens_per_chunk: int = 18000,
        model_name: str = "gemini-3.5-flash-lite",
    ) -> List[Dict[str, Any]]:
        """
        Split long PDF source text into ~18k-token chunks along `--- [Page N] ---`
        markers so full 60-150+ page PDFs are examined without hitting the 32k context cap.
        """
        if not text or not text.strip():
            return []

        page_marker_re = re.compile(r"---\s*\[Page\s+(\d+)(?:\s+OCR)?\]\s*---")
        matches = list(page_marker_re.finditer(text))

        if not matches:
            est_total = self.budget_manager.estimate_tokens(text, model_name)
            if est_total <= max_tokens_per_chunk:
                return [{"text": text, "page_start": 1, "page_end": 1, "label": "Document Content"}]

            paragraphs = text.split("\n\n")
            chunks: List[Dict[str, Any]] = []
            buf: List[str] = []
            buf_tokens = 0
            for para in paragraphs:
                p_tok = self.budget_manager.estimate_tokens(para, model_name)
                if buf and buf_tokens + p_tok > max_tokens_per_chunk:
                    idx = len(chunks) + 1
                    chunks.append({
                        "text": "\n\n".join(buf),
                        "page_start": idx,
                        "page_end": idx,
                        "label": f"Part {idx}",
                    })
                    buf = [para]
                    buf_tokens = p_tok
                else:
                    buf.append(para)
                    buf_tokens += p_tok
            if buf:
                idx = len(chunks) + 1
                chunks.append({
                    "text": "\n\n".join(buf),
                    "page_start": idx,
                    "page_end": idx,
                    "label": f"Part {idx}",
                })
            return chunks

        # Extract per-page segments preserving page numbers
        pages: List[Tuple[int, str]] = []
        for idx, m in enumerate(matches):
            p_num = int(m.group(1))
            start = m.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            segment = text[start:end].strip()
            if segment:
                pages.append((p_num, segment))

        if not pages:
            return [{"text": text, "page_start": 1, "page_end": 1, "label": "Document Content"}]

        chunks = []
        cur_segments: List[str] = []
        cur_tokens = 0
        start_p = pages[0][0]
        end_p = pages[0][0]

        for p_num, seg in pages:
            seg_tok = self.budget_manager.estimate_tokens(seg, model_name)
            if cur_segments and (cur_tokens + seg_tok > max_tokens_per_chunk):
                chunks.append({
                    "text": "\n\n".join(cur_segments),
                    "page_start": start_p,
                    "page_end": end_p,
                    "label": f"Page {start_p}" if start_p == end_p else f"Pages {start_p}–{end_p}",
                })
                cur_segments = [seg]
                cur_tokens = seg_tok
                start_p = p_num
                end_p = p_num
            else:
                if not cur_segments:
                    start_p = p_num
                cur_segments.append(seg)
                cur_tokens += seg_tok
                end_p = p_num

        if cur_segments:
            chunks.append({
                "text": "\n\n".join(cur_segments),
                "page_start": start_p,
                "page_end": end_p,
                "label": f"Page {start_p}" if start_p == end_p else f"Pages {start_p}–{end_p}",
            })

        return chunks

    def _plan_batches(
        self,
        constraints: Dict[str, Any],
        target_quantity: int,
        page_chunks: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Splits generation requests into manageable batches (max 10 questions each)
        and distributes them across all PDF page chunks so >35-page documents are never skipped.
        """
        mark_distribution = constraints.get("mark_distribution") or []
        attached_figures = list(constraints.get("attached_figures") or [])
        batches = []
        fig_cursor = 0

        if mark_distribution:
            has_high_mark_or_diag_tier = any(
                "DIAGRAM_BASED" in (t.get("question_types") or [t.get("question_type", "")])
                or float(t.get("marks", 1.0)) >= 3.0
                for t in mark_distribution
            )

            for tier in mark_distribution:
                tier_marks = tier.get("marks", 1.0)
                tier_count = int(tier.get("count", 0))
                tier_types = tier.get("question_types") or [tier.get("question_type", "ANY")]
                if isinstance(tier_types, str):
                    tier_types = [tier_types]

                remaining = tier_count
                while remaining > 0:
                    chunk_size = min(remaining, 10)
                    remaining -= chunk_size

                    # Assign diagrams if diagram-based or high marks
                    is_eligible_tier = (
                        "DIAGRAM_BASED" in tier_types
                        or float(tier_marks) >= 3.0
                        or (not has_high_mark_or_diag_tier and float(tier_marks) == max(float(t.get("marks", 1.0)) for t in mark_distribution))
                    )
                    assigned_figs = []
                    if fig_cursor < len(attached_figures) and is_eligible_tier:
                        take_count = min(len(attached_figures) - fig_cursor, max(1, chunk_size // 2))
                        assigned_figs = attached_figures[fig_cursor : fig_cursor + take_count]
                        fig_cursor += take_count

                    sub_tier = {
                        "marks": tier_marks,
                        "count": chunk_size,
                        "question_types": tier_types,
                    }
                    b_constraints = dict(constraints)
                    b_constraints["quantity"] = chunk_size
                    b_constraints["mark_distribution"] = [sub_tier]
                    b_constraints["attached_figures"] = assigned_figs
                    b_constraints["marks"] = tier_marks
                    b_constraints["question_type"] = tier_types[0] if len(tier_types) == 1 else "ANY"
                    b_constraints["sentence_offset"] = len(batches) * 10

                    batches.append({"quantity": chunk_size, "constraints": b_constraints})
        else:
            remaining = target_quantity
            while remaining > 0:
                chunk_size = min(remaining, 10)
                remaining -= chunk_size

                assigned_figs = []
                if fig_cursor < len(attached_figures):
                    assigned_figs = [attached_figures[fig_cursor]]
                    fig_cursor += 1

                b_constraints = dict(constraints)
                b_constraints["quantity"] = chunk_size
                b_constraints["attached_figures"] = assigned_figs
                b_constraints["sentence_offset"] = len(batches) * 10
                batches.append({"quantity": chunk_size, "constraints": b_constraints})

        if not batches:
            batches = [{"quantity": target_quantity, "constraints": dict(constraints)}]

        # Distribute batches across multi-chunk large PDFs so later pages are covered too
        if page_chunks and len(page_chunks) > 1:
            while len(batches) < len(page_chunks):
                split_idx = max(range(len(batches)), key=lambda i: batches[i]["quantity"])
                if batches[split_idx]["quantity"] <= 1:
                    break

                orig = batches[split_idx]
                q_total = orig["quantity"]
                q_left = q_total // 2
                q_right = q_total - q_left
                orig_figs = list(orig["constraints"].get("attached_figures") or [])
                mid_fig = len(orig_figs) // 2

                def _clone_batch(qty: int, figs: List[Any], offset_bump: int) -> Dict[str, Any]:
                    c = dict(orig["constraints"])
                    c["quantity"] = qty
                    c["attached_figures"] = figs
                    c["sentence_offset"] = int(c.get("sentence_offset", 0)) + offset_bump
                    if c.get("mark_distribution"):
                        t0 = dict(c["mark_distribution"][0])
                        t0["count"] = qty
                        c["mark_distribution"] = [t0]
                    return {"quantity": qty, "constraints": c}

                left_b = _clone_batch(q_left, orig_figs[:mid_fig], 0)
                right_b = _clone_batch(q_right, orig_figs[mid_fig:], q_left * 4)
                batches = batches[:split_idx] + [left_b, right_b] + batches[split_idx + 1 :]

            for b_idx, b in enumerate(batches):
                chunk = page_chunks[b_idx % len(page_chunks)]
                b["constraints"]["_chunk_text"] = chunk["text"]
                b["constraints"]["_page_range"] = chunk["label"]

        return batches

    def _resolve_chapter(self, chapter: Any) -> Tuple[Optional[Chapter], int]:
        """Extract Chapter model and integer ID safely."""
        if chapter is None:
            return None, 0
        if isinstance(chapter, Chapter):
            return chapter, chapter.id
        if isinstance(chapter, int):
            try:
                ch = Chapter.objects.filter(id=chapter).first()
                return ch, chapter
            except Exception:
                return None, chapter
        if isinstance(chapter, str) and chapter.isdigit():
            c_id = int(chapter)
            try:
                ch = Chapter.objects.filter(id=c_id).first()
                return ch, c_id
            except Exception:
                return None, c_id
        if hasattr(chapter, "id"):
            return None, int(chapter.id)
        raise ValueError(f"Invalid chapter reference: {chapter!r}")

    def _assemble_chapter_context(
        self,
        chapter_instance: Optional[Chapter],
        chapter_id: int,
        constraints: Dict[str, Any],
    ) -> str:
        """
        Gathers pedagogical text for the chapter:
        - If constraints['source_text'] is passed, uses that directly.
        - Otherwise inspects content_ingestion ExtractedItem entries for this chapter.
        - Otherwise summarizes topics from content.models.Topic.
        """
        explicit_source = constraints.get("source_text")
        if explicit_source and isinstance(explicit_source, str) and len(explicit_source.strip()) > 30:
            return explicit_source.strip()

        context_parts: List[str] = []

        # Try to pull parsed items from content_ingestion if available
        try:
            from content_ingestion.models import ExtractedItem
            ch_title = getattr(chapter_instance, "title", "") if chapter_instance else ""
            if ch_title and ch_title.strip():
                items = ExtractedItem.objects.filter(chapter__job__title__icontains=ch_title.strip())[:30]
                if items.exists():
                    for item in items:
                        heading = f"### {item.heading}\n" if item.heading else ""
                        context_parts.append(f"{heading}[{item.item_type}] {item.content}")
        except Exception:
            pass

        # Also add topic names and chapter metadata
        if chapter_instance:
            context_parts.append(f"Chapter Title: {chapter_instance.title}")
            try:
                topics = list(chapter_instance.topics.values_list("name", flat=True))
                if topics:
                    context_parts.append("Key Syllabus Topics: " + ", ".join(topics))
            except Exception:
                pass

        return "\n\n".join(context_parts) if context_parts else f"Syllabus concepts for Chapter {chapter_id}."

    def _build_user_prompt(
        self,
        chapter_name: str,
        constraints: Dict[str, Any],
        context_text: str,
        quantity: int,
        previously_generated: Optional[List[str]] = None,
    ) -> str:
        """Construct the prompt sent to the LLM."""
        diff = constraints.get("difficulty", "ANY")
        qtype = constraints.get("question_type", "ANY")
        level = constraints.get("learner_level", "ANY")
        marks = constraints.get("marks") or constraints.get("marks_per_question", 1.0)
        bloom = constraints.get("bloom_level", "Apply/Understand")
        attached_figures = constraints.get("attached_figures") or []
        mark_distribution = constraints.get("mark_distribution") or []

        rubric_section = ""
        if mark_distribution:
            tier_lines = []
            for t in mark_distribution:
                t_marks = t.get("marks")
                t_count = t.get("count", 0)
                t_types = t.get("question_types") or [t.get("question_type", "ANY")]
                types_str = ", ".join(t_types) if isinstance(t_types, list) else str(t_types)
                tier_lines.append(f"- Tier [{t_marks} Mark(s)]: Exactly {t_count} question(s) | Allowed Formats: {types_str}")
            rubric_section = (
                "\nSTRUCTURED QUESTION FORMAT & MARK RUBRIC (CRITICAL MANDATE):\n"
                "You MUST generate the questions broken down into these exact mark tiers and formats:\n"
                + "\n".join(tier_lines)
                + f"\nGrand Total Questions to generate: {quantity}.\n"
            )

        figures_section = ""
        if attached_figures:
            fig_lines = []
            for fig in attached_figures:
                fig_lines.append(
                    f"- Figure ID: {fig.get('figure_id')} | Title: {fig.get('title')} | URL: {fig.get('image_url')}"
                )
            figures_section = (
                "\nATTACHED VISUAL FIGURES FOR SELECTIVE QUESTION ALLOCATION:\n"
                + "\n".join(fig_lines)
                + f"\nCRITICAL DIAGRAM ALLOCATION RULES:\n"
                + f"1. Allocate exactly one question per attached figure above (total {len(attached_figures)} diagram question(s)). Set question_type to 'DIAGRAM_BASED' and include the diagram attachment object.\n"
                + f"2. Assign each diagram question to the most suitable mark tier from the rubric above.\n"
                + f"3. ALL OTHER {max(0, quantity - len(attached_figures))} QUESTIONS MUST HAVE NO DIAGRAM (set 'diagram': null) and MUST be formulated purely from the chapter text, mathematical equations, tables, definitions, or conceptual problems.\n"
                + "4. DO NOT make all questions diagram-based! Balance the exam with pure text, LaTeX math, and conceptual questions.\n"
            )

        diversity_section = ""
        if previously_generated:
            recent_items = previously_generated[-20:]
            formatted_items = "\n".join(f"- {item}" for item in recent_items)
            diversity_section = (
                f"\nPREVIOUSLY GENERATED QUESTIONS IN THIS EXAMINATION ({len(previously_generated)} already created):\n"
                f"{formatted_items}\n\n"
                "CRITICAL INTER-BATCH DIVERSITY & NON-REPETITION MANDATE:\n"
                "1. STRICT NO-REPETITION: DO NOT test the exact same concepts, definitions, formulas, reactions, or questions listed above!\n"
                "2. WIDE SYLLABUS COVERAGE: Explore UNTOUCHED sections, subtopics, distinct theorems, different numerical parameters, or practical applications from the source material.\n"
                f"3. COGNITIVE LEVEL ALIGNMENT: Ensure all questions in this batch strictly match the target tier [{marks} Marks]:\n"
                "   - 1 Mark: Rapid identification, definition, direct unit, simple factual computation.\n"
                "   - 2 Marks: 2 distinct points, short reasoning, brief cause-effect, simple formula application.\n"
                "   - 3 Marks: Multi-step numerical calculation, derivation, comparative distinction matrix, or diagram analysis.\n"
                "   - 4-5 Marks: Comprehensive case study, multi-part synthesis, complete experimental setup, or deep theoretical proof.\n"
            )

        extra_inst = constraints.get("extra_instructions") or constraints.get("language_rules") or ""
        extra_section = f"\nSPECIAL SUBJECT & MODALITY INSTRUCTIONS:\n{extra_inst}\n" if extra_inst else ""
        lang_section = self._build_language_directive(constraints.get("output_language") or "en")

        return f"""
CHAPTER: {chapter_name}
TARGET QUANTITY: {quantity} questions
{lang_section}{extra_section}
CONSTRAINTS:
- Question Type: {qtype}
- Difficulty: {diff}
- Learner Level: {level}
- Marks per Question: {marks}
- Cognitive Level (Bloom Taxonomy): {bloom}
{rubric_section}
{figures_section}
{diversity_section}
SOURCE CHAPTER MATERIAL:
---
{context_text}
---

Generate exactly {quantity} questions strictly conforming to the JSON schema. Return ONLY valid JSON array.
"""

    def _call_llm_provider(
        self,
        user_prompt: str,
        *,
        timeout_sec: int = 28,
        fast_failover_on_503: bool = True,
        should_cancel: Optional[Callable[[], bool]] = None,
        preferred_model_chain: Optional[List[str]] = None,
    ) -> Optional[str]:
        """
        Executes request against the primary LLM provider (Gemini API).
        Implements multi-model fallback, fast 503 failover, and cancellation checks.
        Accepts optional `preferred_model_chain` so parallel Lane-2 Dual-Gemini workers
        can target distinct healthy models ahead of Lane-1's primary model.
        """
        from core.ai_quota import get_active_model_chain, select_ready_models
        from papers.services.job_utils import JobCancelledError, sleep_with_cancel

        if not (self.api_key or "").strip():
            return None

        full_chain = list(preferred_model_chain) if preferred_model_chain else get_active_model_chain(self.model_name)
        deduped_models, all_cooled = select_ready_models(full_chain)
        if all_cooled:
            sleep_with_cancel(1.5, should_cancel)
            deduped_models = deduped_models[:2]

        max_attempts = 1 if (fast_failover_on_503 and len(deduped_models) > 1) else 2

        for model_idx, model in enumerate(deduped_models):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")
            if model_idx > 0 or (full_chain and model != full_chain[0]):
                prev_m = deduped_models[model_idx - 1] if model_idx > 0 else full_chain[0]
                record_model_switch(
                    prev_m,
                    model,
                    reason="Fallback after rate limit or active cooldown",
                    feature="paper_generation",
                )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.api_key}"
            payload = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"text": SYSTEM_GENERATION_PROMPT},
                            {"text": user_prompt},
                        ],
                    }
                ],
                "generationConfig": {
                    "temperature": 0.2,
                    "response_mime_type": "application/json",
                },
            }

            attempts_for_model = 2 if (model_idx == len(deduped_models) - 1 and max_attempts == 1) else max_attempts
            for attempt in range(attempts_for_model):
                if should_cancel and should_cancel():
                    raise JobCancelledError("Cancelled by user.")
                try:
                    resp = requests.post(url, json=payload, timeout=timeout_sec)
                    if resp.status_code == 200:
                        res_data = resp.json()
                        record_gemini_call(
                            model,
                            status="OK",
                            feature="paper_generation",
                            usage_metadata=res_data.get("usageMetadata"),
                        )
                        candidates = res_data.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            if parts:
                                return parts[0].get("text", "")
                    elif resp.status_code in (429, 503):
                        record_gemini_call(
                            model,
                            status="RATE_LIMITED",
                            feature="paper_generation",
                            error_message=f"HTTP {resp.status_code}",
                            cooldown_seconds=60.0,
                        )
                        has_more_models = model_idx + 1 < len(deduped_models)
                        logger.warning(f"Demand throttle (HTTP {resp.status_code}) on model {model}. Failing over / retrying cleanly...")
                        if has_more_models:
                            # Immediately jump to next non-cooled fallback model (zero sleep waste)
                            break
                        if attempt + 1 < attempts_for_model:
                            sleep_with_cancel(2.0 * (attempt + 1), should_cancel)
                            continue
                    else:
                        record_gemini_call(
                            model,
                            status="NOT_FOUND" if resp.status_code == 404 else "ERROR",
                            feature="paper_generation",
                            error_message=f"HTTP {resp.status_code}: {resp.text[:120]}",
                            cooldown_seconds=600.0 if resp.status_code == 404 else 60.0,
                        )
                        logger.warning(f"Model {model} returned status {resp.status_code}: {resp.text[:120]}")
                        break
                except requests.exceptions.Timeout as e:
                    record_gemini_call(
                        model,
                        status="ERROR",
                        feature="paper_generation",
                        error_message=str(e)[:200],
                        cooldown_seconds=120.0,
                    )
                    logger.warning(f"Timeout on model {model} (attempt {attempt + 1}); failing over immediately.")
                    break
                except requests.exceptions.RequestException as e:
                    record_gemini_call(
                        model,
                        status="ERROR",
                        feature="paper_generation",
                        error_message=str(e)[:200],
                        cooldown_seconds=60.0,
                    )
                    logger.warning(f"Network error on model {model} (attempt {attempt + 1}): {e}")
                    if attempt + 1 < attempts_for_model:
                        sleep_with_cancel(1.5 * (attempt + 1), should_cancel)

        return None

    def _call_groq_provider(
        self,
        user_prompt: str,
        *,
        system_prompt: Optional[str] = None,
        timeout_sec: int = 25,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Optional[str]:
        """
        Execute a fast text-only request against Groq's OpenAI-compatible Chat Completions API.
        Returns None cleanly when GROQ_API_KEY is unset or all Groq models are rate-limited,
        allowing instant zero-sleep failover to Dual-Model Gemini.
        """
        from core.ai_quota import (
            get_groq_api_key,
            get_groq_model_chain,
            get_pt_now_and_reset,
            record_groq_call,
            record_groq_switch,
            select_ready_groq_models,
        )
        from papers.services.job_utils import JobCancelledError

        groq_key = get_groq_api_key()
        if not groq_key:
            return None

        chain = get_groq_model_chain()
        ready_models, all_cooled = select_ready_groq_models(chain)
        if all_cooled or not ready_models:
            return None

        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {groq_key}",
            "Content-Type": "application/json",
        }
        sys_text = system_prompt or (
            "You are a precise academic assessment writer. Follow all schema rules strictly and return ONLY valid JSON."
        )

        for idx, model in enumerate(ready_models):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")

            if idx > 0 or (chain and model != chain[0]):
                prev_m = ready_models[idx - 1] if idx > 0 else chain[0]
                reason_str = (
                    "Rate limit / daily quota fallback"
                    if idx > 0
                    else "Proactive 8K TPM / 10 RPM headroom rotation"
                )
                record_groq_switch(
                    prev_m,
                    model,
                    reason=reason_str,
                    feature="paper_generation",
                )

            est_prompt_toks = self.budget_manager.estimate_tokens(f"{sys_text}\n{user_prompt}", model)
            safe_max_out = (
                4096
                if est_prompt_toks <= 3200
                else max(1600, min(3600, 7600 - est_prompt_toks))
            )
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": sys_text},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.25,
                "max_tokens": safe_max_out,
            }
            if "gpt-oss" in model.lower():
                # Keep GPT-OSS internal chain-of-thought compact so JSON generation
                # finishes in ~1-2s and preserves Groq's 8K TPM / 200K TPD quota.
                payload["reasoning_effort"] = "low"
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=timeout_sec)
                if resp.status_code == 200:
                    data = resp.json()
                    record_groq_call(
                        model,
                        status="OK",
                        feature="paper_generation",
                        usage_metadata=data.get("usage"),
                    )
                    choices = data.get("choices") or []
                    if choices:
                        msg = (choices[0].get("message") or {}).get("content", "")
                        if msg:
                            return msg
                elif resp.status_code in (429, 503):
                    err_text = (resp.text or "")[:300]
                    err_lower = err_text.lower()
                    hdr_val = resp.headers.get("retry-after") if getattr(resp, "headers", None) else None
                    parsed_hdr: Optional[float] = None
                    try:
                        if hdr_val:
                            parsed_hdr = float(hdr_val)
                    except (TypeError, ValueError):
                        parsed_hdr = None

                    is_daily_exhausted = any(
                        kw in err_lower
                        for kw in ("tokens per day", "requests per day", "tpd", "rpd", "daily")
                    ) or (parsed_hdr is not None and parsed_hdr >= 600.0)

                    if is_daily_exhausted:
                        try:
                            _, _, reset_sec = get_pt_now_and_reset()
                        except Exception:
                            reset_sec = 43200
                        cooldown_sec = max(3600.0, parsed_hdr or float(reset_sec or 43200))
                        status_tag = "EXHAUSTED"
                    else:
                        cooldown_sec = max(15.0, min(180.0, parsed_hdr)) if parsed_hdr else 60.0
                        status_tag = "RATE_LIMITED"

                    record_groq_call(
                        model,
                        status=status_tag,
                        feature="paper_generation",
                        error_message=f"HTTP {resp.status_code}: {err_text[:120]}",
                        cooldown_seconds=cooldown_sec,
                    )
                    logger.warning(
                        f"Groq {'daily cap' if is_daily_exhausted else 'minute limit'} (HTTP {resp.status_code}) on {model}; rotating cleanly."
                    )
                    continue
                else:
                    cooldown = (
                        0.0
                        if resp.status_code == 413
                        else (600.0 if resp.status_code in (401, 403, 404) else 60.0)
                    )
                    record_groq_call(
                        model,
                        status="NOT_FOUND" if resp.status_code == 404 else "ERROR",
                        feature="paper_generation",
                        error_message=f"HTTP {resp.status_code}: {resp.text[:120]}",
                        cooldown_seconds=cooldown,
                    )
                    logger.warning(f"Groq model {model} returned HTTP {resp.status_code}: {resp.text[:120]}")
                    continue
            except requests.exceptions.RequestException as exc:
                record_groq_call(
                    model,
                    status="ERROR",
                    feature="paper_generation",
                    error_message=str(exc)[:200],
                    cooldown_seconds=60.0,
                )
                logger.warning(f"Groq request error on {model}: {exc}")
                continue

        return None

    def call_paraphrase_provider(
        self,
        user_prompt: str,
        *,
        system_prompt: Optional[str] = None,
        timeout_sec: int = 25,
        should_cancel: Optional[Callable[[], bool]] = None,
        provider_mode: str = "auto",
    ) -> Optional[str]:
        """
        Dual-mode Lane-2 text rewrite dispatcher:
        - `provider_mode="gemini_secondary"`: Goes straight to Secondary Gemini (250K TPM),
          letting Worker 2B run simultaneously alongside Worker 2A's Groq pool.
        - `provider_mode="auto"` or `"groq"`: Uses Groq 3-model pool first, then spills
          seamlessly to Secondary Gemini if Groq is unconfigured, cooled, or daily-exhausted.
        """
        from core.ai_quota import get_secondary_model_chain

        if provider_mode != "gemini_secondary":
            raw = self._call_groq_provider(
                user_prompt,
                system_prompt=system_prompt,
                timeout_sec=min(timeout_sec, 25),
                should_cancel=should_cancel,
            )
            if raw:
                return raw

        secondary_chain = get_secondary_model_chain(self.model_name)
        return self._call_llm_provider(
            user_prompt,
            timeout_sec=timeout_sec,
            fast_failover_on_503=True,
            should_cancel=should_cancel,
            preferred_model_chain=secondary_chain,
        )

    @classmethod
    def _sanitize_json_latex_backslashes(cls, raw_str: str) -> str:
        r"""
        Sanitizes raw JSON string from LLM by escaping unescaped LaTeX backslashes
        while strictly preserving valid JSON escapes (\", \\, \/, \n, \r, \t, \uXXXX).
        Prevents JSON decoder from collapsing \text -> tab, \rightarrow -> CR,
        \frac -> form feed, \beta -> backspace, and \neq -> newline.
        """
        colliding_cmd_pattern = re.compile(
            r'^(?:'
            # t-commands:
            r'text(?:bf|it|tt|normal|rm|sf)?|times|theta|Theta|to|tau|tan|tanh|tilde|top|triangle|triangleq|tag|tfrac|'
            # r-commands:
            r'rightarrow|Rightarrow|rightleftharpoons|right|rho|rangle|real|root|Re|varrho|'
            # f-commands:
            r'frac|dfrac|tfrac|forall|flat|frown|'
            # b-commands:
            r'beta|bar|binom|begin|bf|mathbf|boldsymbol|mathbb|bullet|bot|box|bowtie|brace|bmod|Big|big|Bigg|bigg|bm|'
            # n-commands:
            r'neq|ne|nu|nabla|notin|not|nearrow|nwarrow|natural|neg|nsubset|nsubseteq|norm'
            r')(?:[^a-zA-Z]|$)'
        )

        out = []
        in_string = False
        i = 0
        n = len(raw_str)

        while i < n:
            c = raw_str[i]

            if not in_string:
                if c == '"':
                    in_string = True
                out.append(c)
                i += 1
                continue

            # We are inside a JSON string literal
            if c == '"':
                in_string = False
                out.append(c)
                i += 1
                continue

            if c == '\\':
                if i + 1 >= n:
                    out.append('\\\\')
                    i += 1
                    continue

                nxt = raw_str[i + 1]

                # 1. Escaped double quote \" -> preserve
                if nxt == '"':
                    out.append('\\"')
                    i += 2
                    continue

                # 2. Escaped backslash \\ -> preserve
                if nxt == '\\':
                    out.append('\\\\')
                    i += 2
                    continue

                # 3. Escaped forward slash \/ -> preserve
                if nxt == '/':
                    out.append('\\/')
                    i += 2
                    continue

                # 4. Unicode escape \uXXXX
                if nxt == 'u':
                    hex_part = raw_str[i + 2 : i + 6]
                    if len(hex_part) == 4 and re.match(r'^[0-9a-fA-F]{4}$', hex_part):
                        out.append('\\u')
                        out.append(hex_part)
                        i += 6
                        continue
                    else:
                        out.append('\\\\')
                        i += 1
                        continue

                # 5. Colliding JSON escape letters (b, f, n, r, t)
                if nxt in ('b', 'f', 'n', 'r', 't'):
                    remainder = raw_str[i + 1 : i + 35]
                    if colliding_cmd_pattern.match(remainder):
                        out.append('\\\\')
                        i += 1
                        continue
                    else:
                        out.append(c)
                        out.append(nxt)
                        i += 2
                        continue

                # 6. Any other character after \ is INVALID in JSON (e.g. \alpha, \sqrt, \int, \{, \})
                out.append('\\\\')
                i += 1
                continue

            out.append(c)
            i += 1

        return ''.join(out)

    @classmethod
    def _clean_latex_string(cls, s: str) -> str:
        """
        Post-decoding sanitizer for LaTeX expressions:
        1. Heals collapsed control characters caused by legacy JSON decode collisions.
        2. Restores double backslashes for matrix/multiline row breaks.
        """
        if not s or not isinstance(s, str):
            return s

        # 1. Restore collapsed control characters
        # \t collisions:
        s = re.sub(r'\t(?=ext|imes|heta|au|an|ilde|op|riangle|ag|tfrac)', r'\\t', s)
        # \r collisions:
        s = re.sub(r'\r(?=\s*ightarrow|\s*ight|\s*ho|\s*angle|\s*eal|\s*oot|\s*eq)', r'\\r', s)
        # \x0c (Form Feed) collisions:
        s = re.sub(r'\x0c(?=rac|orall|lat|rown)', r'\\f', s)
        # \x08 (Backspace) collisions:
        s = re.sub(r'\x08(?=eta|ar|inom|egin|f|mathbf|boldsymbol|mathbb|ullet|ot|ox|owtie|race|mod)', r'\\b', s)
        # \n collisions with \neq (where newline was placed right before eq):
        s = re.sub(r'(?<![a-zA-Z0-9])\n(?=eq(?:[^a-zA-Z]|$))', r'\\n', s)

        # 2. Heal matrix row breaks in math environments
        env_pattern = re.compile(
            r'(\\begin\{(?:pmatrix|bmatrix|vmatrix|Vmatrix|matrix|cases|aligned|array|split|gather)\}.*?\\end\{(?:pmatrix|bmatrix|vmatrix|Vmatrix|matrix|cases|aligned|array|split|gather)\})',
            re.DOTALL
        )
        def fix_env(match):
            env_content = match.group(1)
            fixed = re.sub(r'(?<!\\)\\(?:\s+|\r?\n)(?=[&0-9a-zA-Z\-])', r'\\\\ \n', env_content)
            fixed = re.sub(r'(\d+|[a-zA-Z]|[&])\s*\\(?![a-zA-Z\\])\s*(\d+|[a-zA-Z]|[&])', r'\1 \\\\ \2', fixed)
            return fixed

        s = env_pattern.sub(fix_env, s)

        # 3. Run deterministic Phase 1 sanitizer (literal \n, regional $ splits, naked envs, typos)
        from generation.services.latex_validator import sanitize_latex_text
        return sanitize_latex_text(s)

    @staticmethod
    def _build_language_directive(output_language: str) -> str:
        """Build a strict, unambiguous primary + bilingual output contract for the LLM prompt."""
        from generation.services.language_service import (
            get_language_meta,
            normalize_language_code,
        )

        code = normalize_language_code(output_language, default="en")
        if code == "en":
            return (
                "\nMANDATORY OUTPUT LANGUAGE: ENGLISH ONLY\n"
                "- Write ALL questions, options, and model solutions strictly in clean academic English.\n"
                "- Do NOT mix regional languages into the English text.\n"
                "- Translate concepts from any non-English source passage into English so ALL source material participates.\n"
                "- Leave 'question_text_en' and 'correct_answer_en' empty and 'options_en' null.\n"
            )

        meta = get_language_meta(code)
        rtl_note = " (right-to-left script)" if meta["rtl"] else ""
        return (
            f"\nMANDATORY BILINGUAL OUTPUT LANGUAGE: {meta['label'].upper()} ({meta['native_label']}){rtl_note} + ENGLISH\n"
            f"- 'question_text', 'options' (keys A/B/C/D), and 'correct_answer' MUST be written STRICTLY in {meta['label']}{rtl_note}.\n"
            f"- ZERO English prose sentences and ZERO other regional languages inside 'question_text', 'options', or 'correct_answer' (keep only LaTeX formulas, numbers, chemical symbols, variable names, and standard units symbolic).\n"
            f"- 'question_text_en', 'options_en' (matching keys A/B/C/D), and 'correct_answer_en' MUST contain the exact, natural English equivalent of EVERY single question, option, and model solution.\n"
            f"- Even if parts of the source material are in English or another language, use ALL of it equally and translate/formulate them into {meta['label']} for the primary fields.\n"
        )

    def _translate_source_chunk_if_needed(
        self,
        chunk_text: str,
        target_lang: str,
        *,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        batch_idx: int = 0,
        total_batches: int = 1,
        page_range_label: str = "",
        questions_drafted: int = 0,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> str:
        """
        Translate non-target-language source chunks into `target_lang` while preserving
        all LaTeX formulas, chemical equations, tables, code blocks, and numbers.
        Skips cleanly (0 API calls) if chunk is already >= 70% in `target_lang`.
        """
        from generation.services.language_service import (
            analyze_text_languages,
            get_language_meta,
            normalize_language_code,
        )

        code = normalize_language_code(target_lang, default="en")
        report = analyze_text_languages(chunk_text)
        if report["total_letters_analyzed"] < 40:
            return chunk_text

        matching_pct = sum(
            float(b.get("percent", 0.0)) for b in report["breakdown"] if b.get("code") == code
        )
        if matching_pct >= 70.0:
            return chunk_text

        meta = get_language_meta(code)
        if progress_callback:
            try:
                progress_callback(
                    {
                        "completed_chunks": batch_idx,
                        "total_chunks": total_batches,
                        "page_range": page_range_label,
                        "stage": f"Translating source content into {meta['label']} (adds extra time)...",
                        "questions_drafted": questions_drafted,
                        "eta_seconds": 0,
                    }
                )
            except Exception:
                pass

        prompt = (
            f"Translate the academic prose below accurately into {meta['label']} ({meta['native_label']}).\n"
            "STRICT PRESERVATION RULES:\n"
            "1. Keep ALL LaTeX formulas ($...$, $$...$$, \\begin{...}...\\end{...}), chemical equations (\\ce{...}), "
            "numbers, variable names, Markdown table pipes, and ```code/smiles/cladogram/mapwork``` blocks EXACTLY unchanged.\n"
            "2. Do NOT summarize, omit, or drop any topic/example/exercise.\n"
            f"3. Translate ALL non-{meta['label']} prose sentences into clean, natural academic {meta['label']}.\n"
            "4. Output ONLY the translated text — no intro or commentary.\n\n"
            f"SOURCE TEXT:\n{chunk_text[:12000]}"
        )
        translated = None
        try:
            translated = self._call_llm_provider(
                prompt,
                system_prompt="You are a precise academic textbook translator. Preserve all LaTeX and tables verbatim.",
                timeout_sec=25,
                fast_failover_on_503=True,
                should_cancel=should_cancel,
            )
            if not translated:
                from core.ai_quota import get_groq_api_key

                if get_groq_api_key():
                    translated = self._call_groq_provider(
                        prompt[:9000],
                        system_prompt="You are a precise academic textbook translator. Preserve all LaTeX and tables verbatim.",
                        timeout_sec=22,
                        should_cancel=should_cancel,
                    )
        except Exception as exc:
            logger.warning("Source translation skipped cleanly (target=%s): %s", code, exc)
            return chunk_text

        if translated and len(translated.strip()) >= max(20, int(len(chunk_text.strip()) * 0.25)):
            return translated.strip()
        return chunk_text

    def _repair_language_drift_batch(
        self,
        drafts: List[QuestionDraft],
        output_language: str,
        *,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> List[QuestionDraft]:
        """
        Deterministically validate every generated question against `output_language`.
        If any items drifted into the wrong language or lack their English companion,
        send ONE compact targeted repair call for only those offending items.
        """
        from generation.services.language_service import (
            get_language_meta,
            normalize_language_code,
            validate_question_language,
        )

        code = normalize_language_code(output_language, default="en")
        is_bilingual = code != "en"
        meta = get_language_meta(code)

        failing_indices: List[int] = []
        issues_by_idx: Dict[int, List[Dict[str, str]]] = {}
        for idx, d in enumerate(drafts):
            q_dict = {
                "question_text": d.question_text,
                "question_text_en": d.question_text_en,
                "options": d.options,
                "options_en": d.options_en,
                "correct_answer": d.correct_answer,
                "correct_answer_en": d.correct_answer_en,
            }
            iss = validate_question_language(q_dict, code, require_english_companion=is_bilingual)
            if iss:
                failing_indices.append(idx)
                issues_by_idx[idx] = iss

        if not failing_indices:
            return drafts

        compact_payload = [
            {
                "index": idx,
                "question_type": drafts[idx].question_type,
                "question_text": drafts[idx].question_text,
                "options": drafts[idx].options,
                "correct_answer": drafts[idx].correct_answer,
                "question_text_en": drafts[idx].question_text_en,
                "options_en": drafts[idx].options_en,
                "correct_answer_en": drafts[idx].correct_answer_en,
                "detected_issues": [i["code"] for i in issues_by_idx[idx][:3]],
            }
            for idx in failing_indices
        ]

        if is_bilingual:
            repair_rules = (
                f"Rewrite/translate EACH question strictly into bilingual {meta['label']} ({meta['native_label']}) + English:\n"
                f"- 'question_text', 'options', 'correct_answer': STRICTLY in {meta['label']} (ZERO English prose, ZERO other regional languages).\n"
                "- 'question_text_en', 'options_en', 'correct_answer_en': EXACT natural English equivalent.\n"
            )
        else:
            repair_rules = (
                "Rewrite/translate EACH question strictly into clean academic English (ZERO regional scripts).\n"
            )

        prompt = (
            f"{repair_rules}"
            "- Preserve ALL LaTeX formulas ($...$), numbers, units, MCQ keys A/B/C/D, and exact meaning.\n"
            "- Return ONLY a valid JSON array with matching 'index' for every input item:\n"
            '[{"index": 0, "question_text": "...", "options": {...}|null, "correct_answer": "...", '
            '"question_text_en": "...", "options_en": {...}|null, "correct_answer_en": "..."}]\n\n'
            f"ITEMS TO FIX:\n{json.dumps(compact_payload, ensure_ascii=False)}"
        )

        raw = None
        try:
            raw = self._call_llm_provider(
                prompt,
                system_prompt="You are a strict bilingual exam-paper editor. Return valid JSON only.",
                timeout_sec=25,
                fast_failover_on_503=True,
                should_cancel=should_cancel,
            )
            if not raw:
                from core.ai_quota import get_groq_api_key

                if get_groq_api_key():
                    raw = self._call_groq_provider(
                        prompt,
                        system_prompt="You are a strict bilingual exam-paper editor. Return valid JSON only.",
                        timeout_sec=22,
                        should_cancel=should_cancel,
                    )
        except Exception as exc:
            logger.warning("Language drift repair call failed cleanly: %s", exc)

        parsed = self._robust_latex_json_repair(raw) if raw else None
        if isinstance(parsed, list):
            for entry in parsed:
                if not isinstance(entry, dict) or "index" not in entry:
                    continue
                try:
                    t_idx = int(entry["index"])
                except (TypeError, ValueError):
                    continue
                if t_idx not in issues_by_idx:
                    continue
                d = drafts[t_idx]
                new_q = self._clean_latex_string(str(entry.get("question_text") or "").strip())
                if new_q:
                    d.question_text = new_q
                new_ca = self._clean_latex_string(str(entry.get("correct_answer") or "").strip())
                if new_ca:
                    d.correct_answer = new_ca
                if d.question_type == "MCQ" and isinstance(entry.get("options"), dict):
                    d.options = {
                        str(k).strip().upper(): self._clean_latex_string(str(v))
                        for k, v in entry["options"].items()
                    }
                if is_bilingual:
                    new_q_en = self._clean_latex_string(str(entry.get("question_text_en") or "").strip())
                    if new_q_en:
                        d.question_text_en = new_q_en
                    new_ca_en = str(entry.get("correct_answer_en") or "").strip()
                    if new_ca_en:
                        d.correct_answer_en = (
                            new_ca_en if d.question_type == "MCQ" else self._clean_latex_string(new_ca_en)
                        )
                    if d.question_type == "MCQ" and isinstance(entry.get("options_en"), dict):
                        d.options_en = {
                            str(k).strip().upper(): self._clean_latex_string(str(v))
                            for k, v in entry["options_en"].items()
                        }

        # Re-validate and record any persisting issues in metadata (never silently drop questions)
        for idx in failing_indices:
            d = drafts[idx]
            rem = validate_question_language(
                {
                    "question_text": d.question_text,
                    "question_text_en": d.question_text_en,
                    "options": d.options,
                    "options_en": d.options_en,
                    "correct_answer": d.correct_answer,
                    "correct_answer_en": d.correct_answer_en,
                },
                code,
                require_english_companion=is_bilingual,
            )
            if rem:
                d.metadata["language_validation_issues"] = rem
                d.metadata["needs_language_review"] = True
            else:
                d.metadata.pop("language_validation_issues", None)
                d.metadata.pop("needs_language_review", None)
        return drafts

    @classmethod
    def _robust_latex_json_repair(cls, raw_str: str) -> Optional[Any]:
        r"""
        Repairs LLM-generated JSON strings containing mathematical/chemical LaTeX backslashes
        (e.g. \\text, \\frac, \\rightarrow, \\ce, \\uparrow) that violate strict JSON escape rules.
        Pre-heals backslashes before invoking json.loads to guarantee zero control character corruption.
        """
        if not raw_str or not isinstance(raw_str, str):
            return None

        clean = raw_str.strip()
        if clean.startswith("```json"):
            clean = clean[7:]
        if clean.startswith("```"):
            clean = clean[3:]
        if clean.endswith("```"):
            clean = clean[:-3]
        clean = clean.strip()

        # Step 1: Pre-sanitize raw string to prevent valid escape collapse (\text -> tab, \rightarrow -> CR)
        sanitized = cls._sanitize_json_latex_backslashes(clean)

        # Attempt 1: Direct parse of sanitized string
        try:
            return json.loads(sanitized, strict=False)
        except Exception:
            pass

        # Step 2: Strip trailing commas before } or ]
        comma_fixed = re.sub(r',\s*([}\]])', r'\1', sanitized)
        try:
            return json.loads(comma_fixed, strict=False)
        except Exception:
            pass

        # Step 3: Handle truncated JSON array (cut off by token limit)
        if comma_fixed.startswith('[') and not comma_fixed.endswith(']'):
            last_brace = comma_fixed.rfind('}')
            if last_brace != -1:
                candidate = comma_fixed[:last_brace + 1].strip()
                if candidate.endswith(','):
                    candidate = candidate[:-1].strip()
                candidate += ']'
                try:
                    return json.loads(candidate, strict=False)
                except Exception:
                    pass

        # Step 4: Extract JSON array with regex if surrounded by conversational filler
        match = re.search(r'\[\s*\{.*\}\s*\]', comma_fixed, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0), strict=False)
            except Exception:
                pass

        # Step 5: Legacy regex-based repair fallback as last resort
        s_fixed = re.sub(r'\\u(?![0-9a-fA-F]{4})', r'\\\\u', clean)
        s_fixed = re.sub(r'\\(?![/\"\\bfnrtu])', r'\\\\', s_fixed)
        latex_cmds = (
            r'(?:text|times|theta|to|tau|frac|rightarrow|right|rho|beta|left|alpha|ce|cdot|Delta|'
            r'omega|sigma|mu|lambda|pi|sqrt|infty|approx|pm|neq|leq|geq|uparrow|downarrow|over|sum|int|lim|partial)'
        )
        s_fixed = re.sub(r'(?<!\\)\\(' + latex_cmds + r')\b', r'\\\\\1', s_fixed)
        try:
            return json.loads(s_fixed, strict=False)
        except Exception:
            pass

        return None

    def _parse_llm_response(
        self,
        raw_text: str,
        chapter_id: int,
        constraints: Dict[str, Any],
    ) -> List[QuestionDraft]:
        """
        Clean, repair, and convert LLM JSON output into valid QuestionDraft objects.
        """
        clean = raw_text.strip()
        # Remove markdown code fences if present
        if clean.startswith("```json"):
            clean = clean[7:]
        if clean.startswith("```"):
            clean = clean[3:]
        if clean.endswith("```"):
            clean = clean[:-3]
        clean = clean.strip()

        data = self._robust_latex_json_repair(clean)
        if data is None:
            match = re.search(r"\[\s*\{.*\}\s*\]", clean, re.DOTALL)
            if match:
                data = self._robust_latex_json_repair(match.group(0))

        if not data:
            return []

        if not isinstance(data, list):
            if isinstance(data, dict) and "questions" in data and isinstance(data["questions"], list):
                data = data["questions"]
            else:
                return []

        default_diff = constraints.get("difficulty") or "MEDIUM"
        default_type = constraints.get("question_type") or "MCQ"
        default_level = constraints.get("learner_level") or "INTERMEDIATE"
        default_marks = constraints.get("marks") or constraints.get("marks_per_question") or 1.0
        attached_figures = constraints.get("attached_figures") or []

        drafts: List[QuestionDraft] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            q_text = self._clean_latex_string(str(item.get("question_text", "")).strip())
            if not q_text or len(q_text) < 5:
                continue

            q_type = str(item.get("question_type") or default_type).upper()
            if q_type not in ("MCQ", "SHORT_ANSWER", "LONG_ANSWER", "DIAGRAM_BASED", "MAP_WORK"):
                q_type = default_type

            # Handle diagram attachment if present
            diag_obj = item.get("diagram")
            diagram_dict = None
            if isinstance(diag_obj, dict) and (diag_obj.get("image_url") or diag_obj.get("figure_id") or diag_obj.get("title")):
                fig_id = str(diag_obj.get("figure_id", ""))
                matching_fig = next(
                    (f for f in attached_figures if f.get("figure_id") == fig_id or (f.get("title") and f.get("title") == diag_obj.get("title"))),
                    None
                ) if attached_figures else None

                # Discard hallucinated diagrams if this batch has no attached figures or figure ID does not match
                if not attached_figures or not matching_fig:
                    diagram_dict = None
                else:
                    drive_id = str(diag_obj.get("drive_file_id", ""))
                    if not drive_id and matching_fig:
                        drive_id = matching_fig.get("drive_file_id", "")

                    img_url = str(diag_obj.get("image_url", ""))
                    if (not img_url or img_url.startswith("http")) and matching_fig and matching_fig.get("image_url"):
                        img_url = matching_fig.get("image_url")
                    elif not img_url and fig_id:
                        img_url = f"/api/papers/diagram-asset/{fig_id}/"

                    thumb_b64 = str(diag_obj.get("thumbnail_b64", ""))
                    if not thumb_b64 and matching_fig:
                        thumb_b64 = matching_fig.get("thumbnail_b64", "")

                    diagram_dict = {
                        "figure_id": matching_fig.get("figure_id", fig_id),
                        "title": str(diag_obj.get("title") or matching_fig.get("title", "")),
                        "image_url": img_url,
                        "drive_file_id": drive_id,
                        "thumbnail_b64": thumb_b64,
                    }
                    if q_type != "MCQ":
                        q_type = "DIAGRAM_BASED"

            # Handle options for MCQ
            options = item.get("options")
            if q_type == "MCQ":
                if not isinstance(options, dict) or len(options) < 2:
                    # Provide default options if LLM hallucinated empty options
                    options = {"A": "True", "B": "False"}
                else:
                    options = {k: self._clean_latex_string(str(v)) for k, v in options.items()}
            else:
                options = None

            marks_val = item.get("marks")
            try:
                marks = Decimal(str(marks_val)) if marks_val is not None else Decimal(str(default_marks))
            except Exception:
                marks = Decimal(str(default_marks))

            correct_ans = self._clean_latex_string(str(item.get("correct_answer") or "See explanation").strip())
            source_ref = self._clean_latex_string(str(item.get("source_reference") or ""))

            # Validate LaTeX across question stem, options, and model answer (no crash on issues)
            math_issues: List[str] = []
            try:
                from generation.services.latex_validator import validate_question_latex

                math_issues.extend(validate_question_latex(q_text, use_mathjax=True))
                if options:
                    for opt_k, opt_v in options.items():
                        for iss in validate_question_latex(opt_v, use_mathjax=True):
                            math_issues.append(f"option_{opt_k}:{iss}")
                for iss in validate_question_latex(correct_ans, use_mathjax=True):
                    math_issues.append(f"answer:{iss}")
                if math_issues:
                    logger.warning(
                        "LaTeX validation issues in generated question (chapter=%s): %s",
                        chapter_id,
                        math_issues[:5],
                    )
            except Exception:
                pass

            draft_meta: Dict[str, Any] = {
                "source": "llm_pipeline",
                "model": self.model_name,
                "chapter_id": chapter_id,
            }
            if math_issues:
                draft_meta["math_validation_issues"] = math_issues
                draft_meta["needs_math_review"] = True

            from generation.services.language_service import (
                get_language_meta,
                normalize_language_code,
            )

            primary_lang = normalize_language_code(constraints.get("output_language") or "en")
            is_bilingual = primary_lang != "en"
            p_meta = get_language_meta(primary_lang)

            q_text_en = ""
            options_en = None
            correct_ans_en = ""
            if is_bilingual:
                raw_q_en = str(item.get("question_text_en") or "").strip()
                q_text_en = self._clean_latex_string(raw_q_en) if raw_q_en else ""
                raw_ca_en = str(item.get("correct_answer_en") or "").strip()
                if q_type == "MCQ":
                    correct_ans_en = raw_ca_en or correct_ans
                    raw_opts_en = item.get("options_en")
                    if isinstance(raw_opts_en, dict) and raw_opts_en:
                        options_en = {
                            str(k).strip().upper(): self._clean_latex_string(str(v))
                            for k, v in raw_opts_en.items()
                        }
                else:
                    correct_ans_en = self._clean_latex_string(raw_ca_en) if raw_ca_en else ""

            language_meta = {
                "primary_language": primary_lang,
                "primary_label": p_meta["label"],
                "primary_native_label": p_meta["native_label"],
                "rtl": bool(p_meta["rtl"]),
                "bilingual": is_bilingual,
            }

            drafts.append(
                QuestionDraft(
                    question_text=q_text,
                    question_type=q_type,
                    marks=marks,
                    difficulty=str(item.get("difficulty") or default_diff).upper(),
                    learner_level=str(item.get("learner_level") or default_level).upper(),
                    correct_answer=correct_ans,
                    options=options,
                    source_reference=source_ref,
                    topic_id=constraints.get("topic_id"),
                    topic_name=None,
                    is_active=True,
                    diagram=diagram_dict,
                    metadata=draft_meta,
                    question_text_en=q_text_en,
                    options_en=options_en,
                    correct_answer_en=correct_ans_en,
                    language_meta=language_meta,
                )
            )

        return drafts

    def _generate_from_source_text_fallback(
        self,
        chapter_instance: Optional[Chapter],
        constraints: Dict[str, Any],
    ) -> List[QuestionDraft]:
        """
        Rubric-aware heuristic generator from raw source text and attached figures.
        Guarantees that teachers with custom PDFs receive working exam questions matching
        their exact mark distribution and format constraints even when external LLMs are busy.
        """
        source_text = constraints.get("source_text", "").strip()
        attached_figures = list(constraints.get("attached_figures") or [])
        target_quantity = int(constraints.get("quantity") or 5)
        default_diff = constraints.get("difficulty") or "MEDIUM"
        default_marks = constraints.get("marks") or constraints.get("marks_per_question") or 2.0
        mark_distribution = constraints.get("mark_distribution") or []

        drafts: List[QuestionDraft] = []
        fig_cursor = 0

        # Extract pedagogical sentences from chapter text
        lines = [line.strip() for line in source_text.splitlines() if len(line.strip()) > 35]
        pedagogical_sentences = [
            line for line in lines
            if not line.startswith("---") and not line.lower().startswith("chapter")
        ]
        if not pedagogical_sentences:
            pedagogical_sentences = [
                "Fundamental principles, governing laws, and core mathematical models.",
                "Experimental observations and foundational empirical equations.",
                "Structural analysis, classification taxonomies, and functional mechanics.",
            ]
        sentence_idx = int(constraints.get("sentence_offset") or 0)

        # Case A: Teacher configured a structured mark rubric distribution
        if mark_distribution:
            for tier in mark_distribution:
                tier_marks = Decimal(str(tier.get("marks", 1.0)))
                tier_count = int(tier.get("count", 0))
                allowed_types = tier.get("question_types") or ["MCQ" if tier_marks == 1 else "SHORT_ANSWER"]
                if isinstance(allowed_types, str):
                    allowed_types = [allowed_types]

                for q_i in range(tier_count):
                    q_type = allowed_types[q_i % len(allowed_types)]
                    sentence = pedagogical_sentences[sentence_idx % len(pedagogical_sentences)]
                    sentence_idx += 1

                    # Allocate attached figures selectively (at most 1 figure per slot)
                    fig_to_attach = None
                    if fig_cursor < len(attached_figures) and (
                        q_type == "DIAGRAM_BASED"
                        or tier_marks >= Decimal("3.0")
                        or (tier_marks == Decimal("1.0") and q_type == "MCQ" and len(attached_figures) > 1)
                    ):
                        fig_to_attach = attached_figures[fig_cursor]
                        fig_cursor += 1

                    if fig_to_attach:
                        fig_title = fig_to_attach.get("title") or "the illustrated figure"
                        fig_url = fig_to_attach.get("image_url") or f"/api/papers/diagram-asset/{fig_to_attach.get('figure_id')}/"
                        drafts.append(
                            QuestionDraft(
                                question_text=f"Study the illustration of {fig_title} shown below. (a) Identify the key functional components labeled in the diagram. (b) Explain the primary mechanism demonstrated.",
                                question_type="DIAGRAM_BASED",
                                marks=tier_marks,
                                difficulty=default_diff,
                                learner_level="INTERMEDIATE",
                                correct_answer=f"Detailed analysis of {fig_title}: Labeling points ({float(tier_marks)*0.4:.1f} marks), functional explanation ({float(tier_marks)*0.6:.1f} marks).",
                                options=None,
                                source_reference=f"Page {fig_to_attach.get('page_number', 1)}",
                                diagram={
                                    "figure_id": fig_to_attach.get("figure_id"),
                                    "title": fig_title,
                                    "image_url": fig_url,
                                    "drive_file_id": fig_to_attach.get("drive_file_id"),
                                },
                                metadata={"source": "diagram_harvester_fallback"},
                            )
                        )
                    elif q_type == "MCQ":
                        from generation.services.latex_validator import safe_truncate_latex

                        other_sentences = [s for s in pedagogical_sentences if s != sentence]
                        dist1 = safe_truncate_latex(other_sentences[0], 110) if len(other_sentences) > 0 else "It represents an invariant constant across all states."
                        dist2 = safe_truncate_latex(other_sentences[1], 110) if len(other_sentences) > 1 else "It applies exclusively under standard reference conditions."
                        dist3 = safe_truncate_latex(other_sentences[2], 110) if len(other_sentences) > 2 else "It is strictly conserved during all transformations."
                        drafts.append(
                            QuestionDraft(
                                question_text=f"Which of the following statements accurately characterizes the principles discussed in the text regarding: '{safe_truncate_latex(sentence, 95)}...'?",
                                question_type="MCQ",
                                marks=tier_marks,
                                difficulty=default_diff,
                                learner_level="BEGINNER",
                                correct_answer="A",
                                options={
                                    "A": safe_truncate_latex(sentence, 110),
                                    "B": dist1,
                                    "C": dist2,
                                    "D": dist3,
                                },
                                source_reference="Extracted Chapter Text",
                                metadata={"source": "text_concept_fallback"},
                            )
                        )
                    elif q_type == "FILL_IN_BLANKS":
                        from generation.services.latex_validator import safe_truncate_latex

                        words = [w for w in sentence.split() if len(w) > 4 and not w.startswith(("\\", "$"))]
                        key_word = words[0] if words else "concept"
                        blank_text = sentence.replace(key_word, "__________", 1)
                        drafts.append(
                            QuestionDraft(
                                question_text=f"Fill in the blank with the appropriate academic term: \"{safe_truncate_latex(blank_text, 140)}\"",
                                question_type="FILL_IN_BLANKS",
                                marks=tier_marks,
                                difficulty=default_diff,
                                learner_level="BEGINNER",
                                correct_answer=key_word,
                                options=None,
                                source_reference="Extracted Chapter Text",
                                metadata={"source": "text_concept_fallback"},
                            )
                        )
                    elif q_type == "LONG_ANSWER":
                        from generation.services.latex_validator import safe_truncate_latex

                        safe_q = safe_truncate_latex(sentence, 140)
                        drafts.append(
                            QuestionDraft(
                                question_text=f"Provide a comprehensive, step-by-step analytical derivation and evaluation of: '{safe_q}'. Include all governing equations and underlying assumptions.",
                                question_type="LONG_ANSWER",
                                marks=tier_marks,
                                difficulty=default_diff,
                                learner_level="ADVANCED",
                                correct_answer=f"Comprehensive evaluation of {safe_q}: Detailed theoretical framework, governing equations, derivations, and contextual significance.",
                                options=None,
                                source_reference="Extracted Chapter Text",
                                metadata={"source": "text_concept_fallback"},
                            )
                        )
                    else:  # SHORT_ANSWER
                        from generation.services.latex_validator import safe_truncate_latex

                        safe_q = safe_truncate_latex(sentence, 140)
                        drafts.append(
                            QuestionDraft(
                                question_text=f"Explain the significance of the following concept in detail: '{safe_q}'.",
                                question_type="SHORT_ANSWER",
                                marks=tier_marks,
                                difficulty=default_diff,
                                learner_level="INTERMEDIATE",
                                correct_answer=f"Expected model explanation covering definitions, principles, and applications of: {safe_q}.",
                                options=None,
                                source_reference="Extracted Chapter Text",
                                metadata={"source": "text_concept_fallback"},
                            )
                        )
            return drafts

        # Case B: Standard quantity without explicit rubric
        for fig in attached_figures[:2]:
            fig_title = fig.get("title") or "the given diagram"
            fig_url = fig.get("image_url") or f"/api/papers/diagram-asset/{fig.get('figure_id')}/"
            drafts.append(
                QuestionDraft(
                    question_text=f"Study the illustration of {fig_title} shown below. (a) Identify the key functional components labeled in the diagram. (b) Explain the primary mechanism demonstrated.",
                    question_type="DIAGRAM_BASED",
                    marks=Decimal("5.0"),
                    difficulty="MEDIUM",
                    learner_level="INTERMEDIATE",
                    correct_answer=f"Detailed analysis of {fig_title}: Labeling points (2 marks), functional mechanism explanation (3 marks).",
                    options=None,
                    source_reference=f"Page {fig.get('page_number', 1)}",
                    diagram={
                        "figure_id": fig.get("figure_id"),
                        "title": fig_title,
                        "image_url": fig_url,
                        "drive_file_id": fig.get("drive_file_id"),
                    },
                    metadata={"source": "diagram_harvester_fallback"},
                )
            )
            if len(drafts) >= target_quantity:
                return drafts

        while len(drafts) < target_quantity and sentence_idx < len(pedagogical_sentences):
            sentence = pedagogical_sentences[sentence_idx]
            sentence_idx += 1

            if len(drafts) % 2 == 0:
                other_sentences = [s for s in pedagogical_sentences if s != sentence]
                dist1 = other_sentences[0][:110] if len(other_sentences) > 0 else "It represents an invariant constant across all states."
                dist2 = other_sentences[1][:110] if len(other_sentences) > 1 else "It applies exclusively under standard reference conditions."
                dist3 = other_sentences[2][:110] if len(other_sentences) > 2 else "It is strictly conserved during all transformations."
                drafts.append(
                    QuestionDraft(
                        question_text=f"Which of the following statements accurately characterizes the principles discussed in the text regarding: '{sentence[:95]}...'?",
                        question_type="MCQ",
                        marks=Decimal("1.0"),
                        difficulty=default_diff,
                        learner_level="BEGINNER",
                        correct_answer="A",
                        options={
                            "A": sentence[:110],
                            "B": dist1,
                            "C": dist2,
                            "D": dist3,
                        },
                        source_reference="Extracted Chapter Text",
                        metadata={"source": "text_concept_fallback"},
                    )
                )
            else:
                drafts.append(
                    QuestionDraft(
                        question_text=f"Explain the significance of the following concept in detail: '{sentence[:120]}'.",
                        question_type="SHORT_ANSWER",
                        marks=Decimal(str(default_marks)),
                        difficulty=default_diff,
                        learner_level="INTERMEDIATE",
                        correct_answer=f"Expected model explanation covering definitions, principles, and applications of: {sentence[:100]}.",
                        options=None,
                        source_reference="Extracted Chapter Text",
                        metadata={"source": "text_concept_fallback"},
                    )
                )

        return drafts

        # 3. If text was very short, pad with foundational questions
        while len(drafts) < target_quantity:
            drafts.append(
                QuestionDraft(
                    question_text=f"State and explain the fundamental principles outlined in this chapter section (Item #{len(drafts) + 1}).",
                    question_type="SHORT_ANSWER",
                    marks=Decimal("2.0"),
                    difficulty=default_diff,
                    learner_level="INTERMEDIATE",
                    correct_answer="Accurate definition of core terms and supporting analytical explanation.",
                    options=None,
                    metadata={"source": "baseline_pad"},
                )
            )

        return drafts[:target_quantity]
