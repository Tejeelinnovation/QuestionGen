"""
10-Tier Difficulty Calibration, Type-Aware Paraphrasing, Q<->A Inversion,
and Zero-RAM Combinatorial Variant Builder (Phase 2).

Designed for Render 512 MB RAM (~0 MB extra ML memory) and Free-Tier Gemini RPM:
1. Tier calibration maps exact tiers 1..10 (Starter..Excellent) onto progressive
   cognitive and difficulty directives without renumbering selected tiers.
2. ParaphraseAndInversionService calls Gemini in small text-only batches to
   produce verified semantic paraphrases + selective type-aware inversions.
3. VariantPaperBuilder deterministically mixes verified question variants +
   safe MCQ option permutations in pure Python (<5ms for 100 papers).
"""

from __future__ import annotations

import copy
import gc
import json
import logging
import random
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from generation.services.llm_generation import LLMQuestionGenerationService
from users.tiers import get_proficiency_label

logger = logging.getLogger(__name__)


# Ordered 1..10 progressive difficulty & cognitive calibration directives.
TIER_CALIBRATION_PROFILES: Dict[int, Dict[str, str]] = {
    1: {
        "difficulty": "EASY",
        "learner_level": "BEGINNER",
        "bloom_level": "Remember & Recognize",
        "guidance": (
            "Tier 1/10 (Starter): Direct recall, crystal-clear definitions, single-step "
            "computations with small integers, and supportive foundational phrasing."
        ),
    },
    2: {
        "difficulty": "EASY",
        "learner_level": "BEGINNER",
        "bloom_level": "Remember & Understand",
        "guidance": (
            "Tier 2/10 (Explorer): Straightforward conceptual checks, direct formula "
            "substitution, and clear one-idea prompts without hidden twists."
        ),
    },
    3: {
        "difficulty": "EASY",
        "learner_level": "BEGINNER",
        "bloom_level": "Understand & Basic Apply",
        "guidance": (
            "Tier 3/10 (Learner): Slightly more conceptual depth than Explorer—simple "
            "two-step numericals, compare/contrast pairs, and guided everyday applications."
        ),
    },
    4: {
        "difficulty": "MEDIUM",
        "learner_level": "INTERMEDIATE",
        "bloom_level": "Understand & Apply",
        "guidance": (
            "Tier 4/10 (Steady): Bridges foundational to standard board level—clean "
            "application of core rules with moderate numerical values and clear reasoning."
        ),
    },
    5: {
        "difficulty": "MEDIUM",
        "learner_level": "INTERMEDIATE",
        "bloom_level": "Apply",
        "guidance": (
            "Tier 5/10 (Focused): Standard examination rigor requiring multi-step "
            "procedure selection, mixed sub-concepts, and accurate unit/formula handling."
        ),
    },
    6: {
        "difficulty": "MEDIUM",
        "learner_level": "INTERMEDIATE",
        "bloom_level": "Apply & Connect",
        "guidance": (
            "Tier 6/10 (Capable): Connects two related concepts or theorems, incorporates "
            "moderately tricky MCQ distractors, and asks why a rule applies."
        ),
    },
    7: {
        "difficulty": "MEDIUM",
        "learner_level": "INTERMEDIATE",
        "bloom_level": "Analyze",
        "guidance": (
            "Tier 7/10 (Skilled): Analytical problem solving requiring equation rearrangement, "
            "error/case comparison, and independent reasoning without step hints."
        ),
    },
    8: {
        "difficulty": "HARD",
        "learner_level": "ADVANCED",
        "bloom_level": "Analyze & Evaluate",
        "guidance": (
            "Tier 8/10 (Bright): Complex multi-step problems, non-obvious conceptual twists, "
            "reverse-condition questions, and deep interpretation of results."
        ),
    },
    9: {
        "difficulty": "HARD",
        "learner_level": "ADVANCED",
        "bloom_level": "Evaluate & Synthesize",
        "guidance": (
            "Tier 9/10 (Scholar): Rigorous proof-style or multi-concept synthesis, "
            "algebraic/symbolic parameters, and subtle boundary-condition reasoning."
        ),
    },
    10: {
        "difficulty": "HARD",
        "learner_level": "ADVANCED",
        "bloom_level": "Create & Challenge Synthesis",
        "guidance": (
            "Tier 10/10 (Excellent): Highest challenge grade—novel scenario synthesis, "
            "multi-stage analytical derivations, edge-case testing, and competition-level rigor."
        ),
    },
}


def get_tier_calibration(tier: int) -> Dict[str, str]:
    """Return calibration metadata for exact proficiency tier 1..10."""
    clamped = max(1, min(10, int(tier)))
    profile = dict(TIER_CALIBRATION_PROFILES[clamped])
    profile["tier"] = str(clamped)
    profile["label"] = get_proficiency_label(clamped)
    return profile


def build_tier_constraints(base_constraints: Dict[str, Any], tier: int) -> Dict[str, Any]:
    """
    Build an exact-tier constraints copy from base paper constraints.
    Preserves exact selected tier (e.g., 2,5,6,10 stays 2,5,6,10) so gaps
    like 3 and 4 calibrate cleanly between 2 and 5 if added later.
    """
    cal = get_tier_calibration(tier)
    out = copy.deepcopy(base_constraints or {})
    out["proficiency_tier"] = int(tier)
    out["proficiency_label"] = cal["label"]
    out["difficulty"] = cal["difficulty"]
    out["learner_level"] = cal["learner_level"]
    out["bloom_level"] = cal["bloom_level"]

    existing_extra = str(out.get("extra_instructions") or "").strip()
    tier_directive = (
        f"TARGET STUDENT TIER CALIBRATION: {cal['guidance']}\n"
        "Calibrate conceptual complexity, numerical difficulty, and distractor subtlety "
        "precisely to this tier while staying strictly grounded in the source material."
    )
    out["extra_instructions"] = f"{existing_extra}\n\n{tier_directive}".strip() if existing_extra else tier_directive
    return out


_CROSS_OPTION_REF_RE = re.compile(
    r"\b(?:both\s*\(?[a-d]\)?\s*(?:and|&)\s*\(?[a-d]\)?|option\s+[a-d]|statement\s+[a-d]|all\s+of\s+these|all\s+of\s+the\s+above|none\s+of\s+the\s+above|none\s+of\s+these|neither\s+[a-d])\b",
    re.IGNORECASE,
)
_BOTTOM_ANCHOR_RE = re.compile(
    r"^\s*(?:all\s+of\s+the\s+above|all\s+of\s+these|none\s+of\s+the\s+above|none\s+of\s+these)\s*\.?\s*$",
    re.IGNORECASE,
)


def shuffle_mcq_options(
    options: Any,
    correct_answer: str,
    rng: random.Random,
) -> Tuple[Any, str]:
    """
    Safely permute MCQ options A..D and remap `correct_answer` to its new letter.
    Leaves non-MCQs or options containing cross-letter references untouched.
    """
    if not isinstance(options, dict) or len(options) < 2:
        return options, correct_answer

    keys = sorted(str(k).strip().upper() for k in options.keys())
    if keys != ["A", "B", "C", "D"]:
        return options, correct_answer

    norm_opts = {str(k).strip().upper(): str(v) for k, v in options.items()}
    # Never break cross-referential statements like "Both (A) and (B)"
    if any(
        _CROSS_OPTION_REF_RE.search(val) and not _BOTTOM_ANCHOR_RE.match(val)
        for val in norm_opts.values()
    ):
        return options, correct_answer

    ans_clean = str(correct_answer or "").strip()
    correct_key = ans_clean.upper() if ans_clean.upper() in norm_opts else None
    if correct_key is None:
        # Match by text if correct_answer stored option body
        for k, v in norm_opts.items():
            if v.strip().lower() == ans_clean.lower():
                correct_key = k
                break

    if correct_key is None:
        return options, correct_answer

    # Anchor "All/None of the above" at key D if present
    anchored_d = _BOTTOM_ANCHOR_RE.match(norm_opts["D"]) is not None
    keys_to_shuffle = ["A", "B", "C"] if anchored_d else ["A", "B", "C", "D"]
    orig_items = [(k, norm_opts[k]) for k in keys_to_shuffle]
    shuffled_items = list(orig_items)
    rng.shuffle(shuffled_items)

    # Ensure at least two options actually changed place when shuffling
    if len(shuffled_items) > 1 and shuffled_items == orig_items:
        shuffled_items = shuffled_items[1:] + shuffled_items[:1]

    new_opts = dict(norm_opts)
    new_correct_key = correct_key
    for dest_key, (src_key, val) in zip(keys_to_shuffle, shuffled_items):
        new_opts[dest_key] = val
        if src_key == correct_key:
            new_correct_key = dest_key

    return new_opts, new_correct_key


def _contains_non_ascii_script(text: str) -> bool:
    """Detect Hindi/Devanagari, Urdu/Arabic, Sanskrit, etc. to guard safe fallbacks."""
    return any(ord(ch) > 127 and ch not in "–—−×÷±≤≥≠≈°′″‘’“”•" for ch in (text or ""))


class ParaphraseAndInversionService:
    """
    Produces type-aware paraphrased and selectively inverted question variants
    for a tier's master questions using compact batch Gemini text calls.
    """

    @staticmethod
    def _build_safe_fallback_variants(
        question: Dict[str, Any],
        needed: int,
    ) -> List[Dict[str, Any]]:
        """
        Zero-API deterministic fallback rewrites when offline or quota-exhausted.
        Never mutates LaTeX math, diagrams, or regional script grammar.
        """
        q_text = str(question.get("question_text") or "").strip()
        q_type = str(question.get("question_type") or "SHORT_ANSWER").upper()
        options = copy.deepcopy(question.get("options"))
        ans = str(question.get("correct_answer") or "").strip()
        is_multilingual = _contains_non_ascii_script(q_text)

        variants: List[Dict[str, Any]] = []
        if is_multilingual or q_type == "MAP_WORK" or "```" in q_text:
            # Preserve non-English/special-block syntax cleanly; option shuffling differentiates sets
            for idx in range(needed):
                variants.append(
                    {
                        "question_text": q_text,
                        "options": copy.deepcopy(options),
                        "correct_answer": ans,
                        "variant_mode": "PARAPHRASED",
                        "inversion_applied": False,
                    }
                )
            return variants

        prefixes_short = [
            "Explain clearly: ",
            "Determine and state the solution for the following: ",
            "Analyze and answer carefully: ",
            "Provide a well-structured response to: ",
        ]
        prefixes_mcq = [
            "Identify the most accurate answer: ",
            "Evaluate the following problem and pick the right option: ",
            "Carefully read and select the correct choice: ",
            "Which choice correctly answers this question? ",
        ]
        pool = prefixes_mcq if q_type == "MCQ" else prefixes_short

        # Clean common redundant stems before prefixing
        core = re.sub(
            r"^(?:Explain clearly:|Analyze and answer carefully:|Identify the most accurate answer:)\s*",
            "",
            q_text,
            flags=re.IGNORECASE,
        ).strip()

        for idx in range(needed):
            prefix = pool[idx % len(pool)]
            rewritten = f"{prefix}{core}" if not core.startswith(prefix) else q_text
            variants.append(
                {
                    "question_text": rewritten,
                    "options": copy.deepcopy(options),
                    "correct_answer": ans,
                    "variant_mode": "PARAPHRASED",
                    "inversion_applied": False,
                }
            )
        return variants

    @staticmethod
    def _validate_ai_variant(
        base_q: Dict[str, Any],
        raw_v: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Validate AI rewrite preserves question schema, non-empty answers, and valid MCQ keys."""
        if not isinstance(raw_v, dict):
            return None
        q_text = LLMQuestionGenerationService._clean_latex_string(str(raw_v.get("question_text") or "").strip())
        if not q_text or len(q_text) < 8:
            return None

        base_type = str(base_q.get("question_type") or "SHORT_ANSWER").upper()
        ans = LLMQuestionGenerationService._clean_latex_string(
            str(raw_v.get("correct_answer") or base_q.get("correct_answer") or "").strip()
        )
        if not ans:
            ans = str(base_q.get("correct_answer") or "").strip()

        opts = raw_v.get("options")
        if base_type == "MCQ":
            if not isinstance(opts, dict):
                opts = copy.deepcopy(base_q.get("options"))
            if isinstance(opts, dict):
                norm_opts = {
                    str(k).strip().upper(): LLMQuestionGenerationService._clean_latex_string(str(v).strip())
                    for k, v in opts.items()
                }
                if set(norm_opts.keys()) != {"A", "B", "C", "D"} or any(not val for val in norm_opts.values()):
                    opts = copy.deepcopy(base_q.get("options"))
                    ans = str(base_q.get("correct_answer") or "A").strip().upper()
                else:
                    opts = norm_opts
                    ans_u = ans.strip().upper()
                    if ans_u not in norm_opts:
                        ans = str(base_q.get("correct_answer") or "A").strip().upper()
                    else:
                        ans = ans_u
        else:
            opts = None

        mode = str(raw_v.get("variant_mode") or "PARAPHRASED").upper()
        if mode not in ("PARAPHRASED", "INVERTED"):
            mode = "PARAPHRASED"

        result = {
            "question_text": q_text,
            "options": opts,
            "correct_answer": ans,
            "variant_mode": mode,
            "inversion_applied": bool(raw_v.get("inversion_applied", mode == "INVERTED")),
        }
        # Preserve bilingual companion fields when present
        lang_meta = base_q.get("language_meta")
        is_bilingual = bool(isinstance(lang_meta, dict) and lang_meta.get("bilingual"))
        if is_bilingual or raw_v.get("question_text_en"):
            q_en = LLMQuestionGenerationService._clean_latex_string(
                str(raw_v.get("question_text_en") or base_q.get("question_text_en") or "").strip()
            )
            if q_en:
                result["question_text_en"] = q_en
            ca_en = str(raw_v.get("correct_answer_en") or base_q.get("correct_answer_en") or "").strip()
            if base_type == "MCQ":
                result["correct_answer_en"] = ans if not ca_en else ca_en.upper()
                raw_opts_en = raw_v.get("options_en")
                if isinstance(raw_opts_en, dict):
                    norm_opts_en = {
                        str(k).strip().upper(): LLMQuestionGenerationService._clean_latex_string(str(v).strip())
                        for k, v in raw_opts_en.items()
                    }
                    if set(norm_opts_en.keys()) == {"A", "B", "C", "D"} and all(norm_opts_en.values()):
                        result["options_en"] = norm_opts_en
                    elif isinstance(base_q.get("options_en"), dict):
                        result["options_en"] = copy.deepcopy(base_q["options_en"])
                elif isinstance(base_q.get("options_en"), dict):
                    result["options_en"] = copy.deepcopy(base_q["options_en"])
            else:
                if ca_en:
                    result["correct_answer_en"] = LLMQuestionGenerationService._clean_latex_string(ca_en)
            if isinstance(lang_meta, dict):
                result["language_meta"] = copy.deepcopy(lang_meta)
        return result

    @classmethod
    def generate_question_variants_map(
        cls,
        master_questions: List[Dict[str, Any]],
        *,
        variants_per_question: int = 3,
        llm_service: Optional[LLMQuestionGenerationService] = None,
        paced_delay_sec: float = 1.5,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
        provider_mode: str = "auto",
    ) -> Dict[int, List[Dict[str, Any]]]:
        """
        Generate `variants_per_question` distinct verified rewrites (+ selective
        answer-to-question inversions) for each question index `0..len-1`.
        Uses larger batched text-only calls (15 Qs on Gemini 250K TPM / 10 Qs on Groq 8K TPM).
        """
        from core.ai_quota import get_groq_api_key
        from papers.services.job_utils import JobCancelledError, sleep_with_cancel

        variants_per_question = max(1, min(4, int(variants_per_question)))
        result_map: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(master_questions))}
        if not master_questions:
            return result_map

        if should_cancel and should_cancel():
            raise JobCancelledError("Cancelled by user.")

        llm = llm_service or LLMQuestionGenerationService()
        has_groq = bool(get_groq_api_key())
        use_groq_sizing = bool(has_groq and provider_mode != "gemini_secondary")
        has_key = bool((llm.api_key or "").strip() or use_groq_sizing)

        if not has_key:
            for idx, q in enumerate(master_questions):
                result_map[idx] = cls._build_safe_fallback_variants(q, variants_per_question)
            if progress_callback:
                progress_callback(1, 1)
            return result_map

        def _request_chunk_variants(sub_indices: List[int]) -> Dict[int, List[Dict[str, Any]]]:
            compact_items = []
            for q_idx in sub_indices:
                q = master_questions[q_idx]
                compact_items.append(
                    {
                        "index": q_idx,
                        "question_type": q.get("question_type", "SHORT_ANSWER"),
                        "marks": q.get("marks", 1.0),
                        "question_text": q.get("question_text", ""),
                        "options": q.get("options"),
                        "correct_answer": q.get("correct_answer", ""),
                        **({"question_text_en": q["question_text_en"]} if q.get("question_text_en") else {}),
                        **({"options_en": q["options_en"]} if q.get("options_en") else {}),
                        **({"correct_answer_en": q["correct_answer_en"]} if q.get("correct_answer_en") else {}),
                        **({"primary_language": q["language_meta"].get("primary_language")} if isinstance(q.get("language_meta"), dict) else {}),
                        "has_diagram": bool(q.get("diagram")),
                    }
                )

            prompt = (
                "You are an expert academic assessment writer.\n"
                f"For EACH question in the JSON input below, create exactly {variants_per_question} "
                "academically rigorous alternative versions with identical concept mastery and marks.\n\n"
                "MANDATORY RULES:\n"
                "1. PARAPHRASING: Reword sentence structure and phrasing completely naturally while preserving "
                "exact academic meaning, numerical values, units, chemical/math LaTeX ($...$), ```smiles/cladogram/mapwork``` blocks, "
                "and STRICT original language (English/Gujarati/Hindi/Sanskrit/Marathi/Urdu/Bengali/Tamil/Telugu/Kannada/Malayalam/Punjabi/Odia). "
                "If an input item includes 'question_text_en'/'options_en'/'correct_answer_en', ALSO return matching paraphrased English fields "
                "'question_text_en', 'options_en', 'correct_answer_en' while keeping the primary fields strictly in the primary language with ZERO English prose mixing. "
                "Keep EVERY math formula/matrix/subscript strictly inside $...$ "
                "and NEVER put regional words inside $...$ delimiters. Put spaces after commands (e.g. \\Delta OMP, not \\DeltaOMP). "
                "Do NOT emit literal \\n or Markdown **bold**.\n"
                "2. SMART ANSWER-TO-QUESTION INVERSION (selective, NEVER forced):\n"
                "   - When logically and educationally sound (e.g., definitions, cause-and-effect, formulas, MCQs asking property<->term), "
                "make ONE of the variants an INVERTED version where the original answer/outcome becomes the clue in the question and the student "
                "must identify the term, condition, or cause (set \"variant_mode\": \"INVERTED\", \"inversion_applied\": true, and update options/correct_answer).\n"
                "   - CRITICAL MCQ RULE: NEVER make an MCQ negative ('which does NOT...') unless you rewrite all 4 options A/B/C/D so EXACTLY ONE option is uniquely correct!\n"
                "   - If inverting would be confusing or invalid (e.g. diagram drawing/labeling, subjective essay, ambiguous phrasing), "
                "DO NOT force inversion — instead produce another clean paraphrase with \"variant_mode\": \"PARAPHRASED\", \"inversion_applied\": false.\n"
                "3. MCQs MUST always have all 4 keys \"A\", \"B\", \"C\", \"D\" in \"options\" and a single valid letter in \"correct_answer\".\n"
                "4. If \"has_diagram\" is true, phrase the question to continue referencing the attached diagram.\n"
                "5. Return ONLY a valid JSON array matching:\n"
                "[{\"index\": 0, \"variants\": [{\"question_text\": \"...\", \"options\": {\"A\": \"...\", \"B\": \"...\", \"C\": \"...\", \"D\": \"...\"} or null, "
                "\"correct_answer\": \"...\", \"variant_mode\": \"PARAPHRASED\"|\"INVERTED\", \"inversion_applied\": true|false}]}]\n\n"
                f"INPUT QUESTIONS:\n{json.dumps(compact_items, ensure_ascii=False)}"
            )

            raw = None
            try:
                raw = llm.call_paraphrase_provider(
                    prompt,
                    timeout_sec=25,
                    should_cancel=should_cancel,
                    provider_mode=provider_mode,
                )
            except JobCancelledError:
                raise
            except Exception as exc:
                logger.warning("Batch paraphrase LLM call error: %s", exc)

            parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw) if raw else None
            parsed_map: Dict[int, List[Dict[str, Any]]] = {}
            if isinstance(parsed, list):
                for entry in parsed:
                    if isinstance(entry, dict) and "index" in entry and isinstance(entry.get("variants"), list):
                        try:
                            q_idx = int(entry["index"])
                        except (TypeError, ValueError):
                            continue
                        valid_list = []
                        if 0 <= q_idx < len(master_questions):
                            for raw_v in entry["variants"]:
                                clean_v = cls._validate_ai_variant(master_questions[q_idx], raw_v)
                                if clean_v is not None:
                                    valid_list.append(clean_v)
                        parsed_map[q_idx] = valid_list
            return parsed_map

        # Keep batches compact for Groq free-tier 8k TPM (~10 Qs) vs Gemini 250k TPM (15 Qs)
        batch_size = 10 if use_groq_sizing else 15
        effective_delay = min(paced_delay_sec, 0.4) if use_groq_sizing else paced_delay_sec
        last_call_at = 0.0
        total_batches = max(1, (len(master_questions) + batch_size - 1) // batch_size)

        for batch_i, start in enumerate(range(0, len(master_questions), batch_size), start=1):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")
            end_idx = min(len(master_questions), start + batch_size)
            sub_indices = list(range(start, end_idx))

            if last_call_at > 0:
                gap = effective_delay - (time.monotonic() - last_call_at)
                if gap > 0:
                    sleep_with_cancel(gap, should_cancel)

            last_call_at = time.monotonic()
            parsed_by_idx = _request_chunk_variants(sub_indices)

            # Resilient split-half recovery only if a large batch returned empty
            if not parsed_by_idx and len(sub_indices) > 8:
                mid = len(sub_indices) // 2
                left_map = _request_chunk_variants(sub_indices[:mid])
                right_map = _request_chunk_variants(sub_indices[mid:])
                parsed_by_idx = {**left_map, **right_map}

            for q_idx in sub_indices:
                q = master_questions[q_idx]
                collected = parsed_by_idx.get(q_idx, [])[:variants_per_question]
                if len(collected) < variants_per_question:
                    needed = variants_per_question - len(collected)
                    collected.extend(cls._build_safe_fallback_variants(q, needed))
                result_map[q_idx] = collected

            gc.collect()
            if progress_callback:
                try:
                    progress_callback(batch_i, total_batches)
                except Exception:
                    pass

        return result_map

    @classmethod
    def calibrate_master_for_tier(
        cls,
        anchor_questions: List[Dict[str, Any]],
        *,
        source_tier: int,
        target_tier: int,
        llm_service: Optional[LLMQuestionGenerationService] = None,
        paced_delay_sec: float = 1.2,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
        provider_mode: str = "auto",
    ) -> List[Dict[str, Any]]:
        """
        Recalibrate an anchor tier's master questions cleanly to `target_tier`
        (1..10) using compact text-only calls instead of re-reading full
        multi-page PDF context. Preserves exact marks, question_type, language,
        diagrams, and math/code blocks while varying depth/numbers for zero clones.
        """
        from core.ai_quota import get_groq_api_key
        from papers.services.job_utils import JobCancelledError, sleep_with_cancel

        if not anchor_questions:
            return []

        target_tier = max(1, min(10, int(target_tier)))
        profile = TIER_CALIBRATION_PROFILES[target_tier]
        target_label = get_proficiency_label(target_tier)

        if should_cancel and should_cancel():
            raise JobCancelledError("Cancelled by user.")

        llm = llm_service or LLMQuestionGenerationService()
        has_groq = bool(get_groq_api_key())
        use_groq_sizing = bool(has_groq and provider_mode != "gemini_secondary")
        has_key = bool((llm.api_key or "").strip() or use_groq_sizing)

        def _offline_adjust(q: Dict[str, Any]) -> Dict[str, Any]:
            clone = copy.deepcopy(q)
            clone["difficulty"] = profile["difficulty"]
            clone["learner_level"] = profile["learner_level"]
            fb = cls._build_safe_fallback_variants(clone, 1)
            if fb:
                clone["question_text"] = fb[0]["question_text"]
                clone["options"] = fb[0]["options"]
                clone["correct_answer"] = fb[0]["correct_answer"]
            return clone

        if not has_key:
            calibrated = [_offline_adjust(q) for q in anchor_questions]
            if progress_callback:
                progress_callback(1, 1)
            return calibrated

        batch_size = 15
        last_call_at = 0.0
        total_batches = max(1, (len(anchor_questions) + batch_size - 1) // batch_size)
        calibrated_out: List[Dict[str, Any]] = []

        for batch_i, start in enumerate(range(0, len(anchor_questions), batch_size), start=1):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")
            batch = anchor_questions[start : start + batch_size]

            if last_call_at > 0:
                gap = paced_delay_sec - (time.monotonic() - last_call_at)
                if gap > 0:
                    sleep_with_cancel(gap, should_cancel)

            compact_items = [
                {
                    "index": start + local_i,
                    "question_type": q.get("question_type", "SHORT_ANSWER"),
                    "marks": q.get("marks", 1.0),
                    "question_text": q.get("question_text", ""),
                    "options": q.get("options"),
                    "correct_answer": q.get("correct_answer", ""),
                    **({"question_text_en": q["question_text_en"]} if q.get("question_text_en") else {}),
                    **({"options_en": q["options_en"]} if q.get("options_en") else {}),
                    **({"correct_answer_en": q["correct_answer_en"]} if q.get("correct_answer_en") else {}),
                    **({"primary_language": q["language_meta"].get("primary_language")} if isinstance(q.get("language_meta"), dict) else {}),
                    "has_diagram": bool(q.get("diagram")),
                    "topic_name": q.get("topic_name", ""),
                }
                for local_i, q in enumerate(batch)
            ]

            prompt = (
                "You are calibrating an examination paper between proficiency tiers WITHOUT losing accuracy or marks.\n"
                f"SOURCE TIER: {source_tier}/10 -> TARGET TIER: {target_tier}/10 ({target_label})\n"
                f"TARGET DIFFICULTY: {profile['difficulty']} | LEARNER LEVEL: {profile['learner_level']} | BLOOM FOCUS: {profile['bloom_level']}\n"
                f"PEDAGOGICAL DIRECTIVE: {profile['guidance']}\n\n"
                "MANDATORY RULES FOR EVERY QUESTION:\n"
                "1. Preserve the EXACT same topic/concept, question_type, marks, original language "
                "(English/Gujarati/Hindi/Sanskrit/Marathi/Urdu/Bengali/Tamil/Telugu/Kannada/Malayalam/Punjabi/Odia), "
                "LaTeX math ($...$), and any ```smiles/cladogram/mapwork``` fenced blocks. "
                "If an input question has 'question_text_en'/'options_en'/'correct_answer_en', keep primary fields strictly in the primary language "
                "(ZERO English prose mixing) and return updated matching English companion fields ('question_text_en', 'options_en', 'correct_answer_en').\n"
                "2. Calibrate cognitive depth, wording, numerical values, and distractors authentically to match the Target Tier "
                "(use fresh examples/constants where numeric/coding so students cannot share identical numbers across adjacent tiers).\n"
                "3. Keep MCQs strictly with 4 valid options A, B, C, D and matching correct_answer letter. Never create a 'which does NOT...' MCQ unless all 4 options are rewritten so ONLY ONE option is valid.\n"
                "4. If \"has_diagram\" is true, keep the question anchored to the attached diagram.\n"
                "5. Return ONLY a valid JSON array:\n"
                "[{\"index\": 0, \"question_text\": \"...\", \"options\": {\"A\": \"...\", \"B\": \"...\", \"C\": \"...\", \"D\": \"...\"} or null, \"correct_answer\": \"...\"}]\n\n"
                f"INPUT QUESTIONS:\n{json.dumps(compact_items, ensure_ascii=False)}"
            )

            last_call_at = time.monotonic()
            raw = None
            try:
                raw = llm.call_paraphrase_provider(
                    prompt,
                    timeout_sec=25,
                    should_cancel=should_cancel,
                    provider_mode=provider_mode,
                )
            except JobCancelledError:
                raise
            except Exception as exc:
                logger.warning("Tier calibration batch error (tier %s): %s", target_tier, exc)

            parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw) if raw else None
            parsed_by_idx: Dict[int, Dict[str, Any]] = {}
            if isinstance(parsed, list):
                for entry in parsed:
                    if not isinstance(entry, dict) or "index" not in entry:
                        continue
                    try:
                        q_idx = int(entry["index"])
                    except (TypeError, ValueError):
                        continue
                    if 0 <= q_idx < len(anchor_questions):
                        clean_v = cls._validate_ai_variant(anchor_questions[q_idx], entry)
                        if clean_v is not None:
                            parsed_by_idx[q_idx] = clean_v

            for local_i, orig_q in enumerate(batch):
                q_idx = start + local_i
                upd = parsed_by_idx.get(q_idx)
                if upd:
                    item = copy.deepcopy(orig_q)
                    item["question_text"] = upd["question_text"]
                    item["options"] = upd["options"]
                    item["correct_answer"] = upd["correct_answer"]
                    if upd.get("question_text_en"):
                        item["question_text_en"] = upd["question_text_en"]
                    if upd.get("options_en"):
                        item["options_en"] = upd["options_en"]
                    if upd.get("correct_answer_en"):
                        item["correct_answer_en"] = upd["correct_answer_en"]
                    item["difficulty"] = profile["difficulty"]
                    item["learner_level"] = profile["learner_level"]
                    calibrated_out.append(item)
                else:
                    calibrated_out.append(_offline_adjust(orig_q))

            gc.collect()
            if progress_callback:
                try:
                    progress_callback(batch_i, total_batches)
                except Exception:
                    pass

        return calibrated_out

    @staticmethod
    def recommended_variants_per_question(variant_count: int, *, is_sibling: bool = False) -> int:
        """
        Choose compact, high-uniqueness AI rewrite count based on requested set count:
        - 1 set: 0 rewrites (master only)
        - Sibling 2..6 sets: 1 smart AI rewrite (+ sibling's already-recalibrated Master = 2 texts/Q -> 2^N combinations, ~40% fewer tokens)
        - Anchor 2..8 sets (or Sibling 7..8): 2 AI rewrites (+ original = 3 choices/Q -> 3^N combinations)
        - 9..20 sets: 3 AI rewrites
        - >20 sets: 4 AI rewrites
        """
        if variant_count <= 1:
            return 0
        if is_sibling and variant_count <= 6:
            return 1
        if variant_count <= 8:
            return 2
        if variant_count <= 20:
            return 3
        return 4

    @classmethod
    def calibrate_and_paraphrase_for_tier(
        cls,
        anchor_questions: List[Dict[str, Any]],
        *,
        source_tier: int,
        target_tier: int,
        variants_per_question: int = 2,
        llm_service: Optional[LLMQuestionGenerationService] = None,
        paced_delay_sec: float = 0.8,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
        provider_mode: str = "auto",
    ) -> Tuple[List[Dict[str, Any]], Dict[int, List[Dict[str, Any]]]]:
        """
        Combined single-pass sibling generator: in ONE compact LLM batch loop it
        calibrates each anchor question to `target_tier` (1..10) AND produces
        `variants_per_question` paraphrased/inverted rewrites per question.
        Cuts sibling AI round-trips by 50% and routes through Groq / Dual-Gemini.
        """
        from core.ai_quota import get_groq_api_key
        from papers.services.job_utils import JobCancelledError, sleep_with_cancel

        variants_per_question = max(1, min(4, int(variants_per_question)))
        if not anchor_questions:
            return [], {}

        target_tier = max(1, min(10, int(target_tier)))
        profile = TIER_CALIBRATION_PROFILES[target_tier]
        target_label = get_proficiency_label(target_tier)

        if should_cancel and should_cancel():
            raise JobCancelledError("Cancelled by user.")

        llm = llm_service or LLMQuestionGenerationService()
        has_groq = bool(get_groq_api_key())
        use_groq_sizing = bool(has_groq and provider_mode != "gemini_secondary")
        has_key = bool((llm.api_key or "").strip() or use_groq_sizing)

        def _offline_item(q: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
            clone = copy.deepcopy(q)
            clone["difficulty"] = profile["difficulty"]
            clone["learner_level"] = profile["learner_level"]
            fb = cls._build_safe_fallback_variants(clone, variants_per_question + 1)
            if fb:
                clone["question_text"] = fb[0]["question_text"]
                clone["options"] = fb[0]["options"]
                clone["correct_answer"] = fb[0]["correct_answer"]
            var_list = fb[1 : 1 + variants_per_question] if len(fb) > 1 else cls._build_safe_fallback_variants(clone, variants_per_question)
            return clone, var_list

        if not has_key:
            c_list: List[Dict[str, Any]] = []
            v_map: Dict[int, List[Dict[str, Any]]] = {}
            for idx, q in enumerate(anchor_questions):
                m_item, v_items = _offline_item(q)
                c_list.append(m_item)
                v_map[idx] = v_items
            if progress_callback:
                progress_callback(1, 1)
            return c_list, v_map

        def _request_chunk(sub_indices: List[int]) -> Dict[int, Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
            compact_items = [
                {
                    "index": q_idx,
                    "question_type": anchor_questions[q_idx].get("question_type", "SHORT_ANSWER"),
                    "marks": anchor_questions[q_idx].get("marks", 1.0),
                    "question_text": anchor_questions[q_idx].get("question_text", ""),
                    "options": anchor_questions[q_idx].get("options"),
                    "correct_answer": anchor_questions[q_idx].get("correct_answer", ""),
                    "has_diagram": bool(anchor_questions[q_idx].get("diagram")),
                    "topic_name": anchor_questions[q_idx].get("topic_name", ""),
                }
                for q_idx in sub_indices
            ]

            prompt = (
                "You are an expert academic assessment writer calibrating questions to a new proficiency tier AND producing paraphrased variants in one pass.\n"
                f"SOURCE TIER: {source_tier}/10 -> TARGET TIER: {target_tier}/10 ({target_label})\n"
                f"TARGET DIFFICULTY: {profile['difficulty']} | LEARNER LEVEL: {profile['learner_level']} | BLOOM FOCUS: {profile['bloom_level']}\n"
                f"PEDAGOGICAL DIRECTIVE: {profile['guidance']}\n\n"
                "MANDATORY RULES:\n"
                "1. Preserve exact topic/concept, question_type, marks, original language (English/Hindi/Urdu/Sanskrit), "
                "LaTeX math ($...$), and any ```smiles/cladogram/mapwork``` blocks.\n"
                f"2. For EACH question index, produce:\n"
                f"   - \"master\": calibrated version suited cleanly to Target Tier {target_tier}/10.\n"
                f"   - \"variants\": array of exactly {variants_per_question} paraphrased (and selectively inverted where logical) versions of that calibrated question.\n"
                "3. Keep MCQs strictly with 4 valid options A, B, C, D and matching correct_answer letter. Never create a 'which does NOT...' MCQ unless all 4 options are rewritten so ONLY ONE option is valid.\n"
                "4. If \"has_diagram\" is true, keep all wording anchored to the attached diagram.\n"
                "5. Return ONLY a valid JSON array matching:\n"
                "[{\"index\": 0, \"master\": {\"question_text\": \"...\", \"options\": {\"A\": \"...\", \"B\": \"...\", \"C\": \"...\", \"D\": \"...\"} or null, \"correct_answer\": \"...\"}, "
                "\"variants\": [{\"question_text\": \"...\", \"options\": null or {...}, \"correct_answer\": \"...\", \"variant_mode\": \"PARAPHRASED\"|\"INVERTED\", \"inversion_applied\": true|false}]}]\n\n"
                f"INPUT QUESTIONS:\n{json.dumps(compact_items, ensure_ascii=False)}"
            )

            raw = None
            try:
                raw = llm.call_paraphrase_provider(
                    prompt,
                    timeout_sec=25,
                    should_cancel=should_cancel,
                    provider_mode=provider_mode,
                )
            except JobCancelledError:
                raise
            except Exception as exc:
                logger.warning("Combined calibrate+paraphrase batch error (tier %s): %s", target_tier, exc)

            parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw) if raw else None
            out_chunk: Dict[int, Tuple[Dict[str, Any], List[Dict[str, Any]]]] = {}
            if isinstance(parsed, list):
                for entry in parsed:
                    if not isinstance(entry, dict) or "index" not in entry:
                        continue
                    try:
                        q_idx = int(entry["index"])
                    except (TypeError, ValueError):
                        continue
                    if not (0 <= q_idx < len(anchor_questions)):
                        continue
                    orig_q = anchor_questions[q_idx]
                    raw_master = entry.get("master") if isinstance(entry.get("master"), dict) else entry
                    clean_master = cls._validate_ai_variant(orig_q, raw_master)
                    if clean_master is None:
                        continue
                    valid_vars: List[Dict[str, Any]] = []
                    for rv in (entry.get("variants") if isinstance(entry.get("variants"), list) else []):
                        cv = cls._validate_ai_variant(orig_q, rv)
                        if cv is not None:
                            valid_vars.append(cv)
                    out_chunk[q_idx] = (clean_master, valid_vars)
            return out_chunk

        # Keep batch <= 8 when Groq is active (8k TPM) vs 12 on Gemini (250k TPM)
        batch_size = 8 if use_groq_sizing else 12
        effective_delay = min(paced_delay_sec, 0.4) if use_groq_sizing else paced_delay_sec
        last_call_at = 0.0
        total_batches = max(1, (len(anchor_questions) + batch_size - 1) // batch_size)

        calibrated_out: List[Dict[str, Any]] = []
        variants_map: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(anchor_questions))}

        for batch_i, start in enumerate(range(0, len(anchor_questions), batch_size), start=1):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")
            end_idx = min(len(anchor_questions), start + batch_size)
            sub_indices = list(range(start, end_idx))

            if last_call_at > 0:
                gap = effective_delay - (time.monotonic() - last_call_at)
                if gap > 0:
                    sleep_with_cancel(gap, should_cancel)

            last_call_at = time.monotonic()
            chunk_res = _request_chunk(sub_indices)
            if not chunk_res and len(sub_indices) > 4:
                mid = len(sub_indices) // 2
                chunk_res = {
                    **_request_chunk(sub_indices[:mid]),
                    **_request_chunk(sub_indices[mid:]),
                }

            for q_idx in sub_indices:
                orig_q = anchor_questions[q_idx]
                pair = chunk_res.get(q_idx)
                if pair:
                    clean_m, valid_vars = pair
                    item = copy.deepcopy(orig_q)
                    item["question_text"] = clean_m["question_text"]
                    item["options"] = clean_m["options"]
                    item["correct_answer"] = clean_m["correct_answer"]
                    item["difficulty"] = profile["difficulty"]
                    item["learner_level"] = profile["learner_level"]
                    v_list = valid_vars[:variants_per_question]
                    if len(v_list) < variants_per_question:
                        v_list.extend(cls._build_safe_fallback_variants(item, variants_per_question - len(v_list)))
                    calibrated_out.append(item)
                    variants_map[q_idx] = v_list
                else:
                    fb_item, fb_vars = _offline_item(orig_q)
                    calibrated_out.append(fb_item)
                    variants_map[q_idx] = fb_vars

            gc.collect()
            if progress_callback:
                try:
                    progress_callback(batch_i, total_batches)
                except Exception:
                    pass

        return calibrated_out, variants_map


class VariantPaperBuilder:
    """
    Zero-RAM pure-Python combinatorial assembler that builds N distinct
    paraphrased/inverted exam snapshots from one Tier Master + verified variants.
    """

    @staticmethod
    def _assemble_single_variant(
        master_questions: List[Dict[str, Any]],
        variants_map: Dict[int, List[Dict[str, Any]]],
        variant_index: int,
        rng: random.Random,
        shuffle_within_marks: bool = True,
    ) -> List[Dict[str, Any]]:
        """Assemble one unique exam question_snapshot for `variant_index` (1-based)."""
        assembled: List[Dict[str, Any]] = []

        for q_idx, base_q in enumerate(master_questions):
            q_copy = copy.deepcopy(base_q)
            if variant_index == 1:
                # Set 1 stays the teacher-approved master baseline
                q_copy["variant_mode"] = "MASTER"
                assembled.append(q_copy)
                continue

            alt_pool = variants_map.get(q_idx) or []
            # Build candidate pool [base, alt_0, alt_1, ...]; prefer alternate stems on variant >= 2
            if alt_pool:
                # Rotate deterministically + jitter slightly with RNG so 100 variants diverge quickly
                offset = (variant_index - 2 + rng.randint(0, len(alt_pool))) % (len(alt_pool) + 1)
                if offset == len(alt_pool) and len(alt_pool) >= 1:
                    chosen = alt_pool[(variant_index + q_idx) % len(alt_pool)]
                else:
                    chosen = alt_pool[offset % len(alt_pool)]
                q_copy["question_text"] = chosen["question_text"]
                q_copy["correct_answer"] = chosen["correct_answer"]
                if chosen.get("options") is not None:
                    q_copy["options"] = copy.deepcopy(chosen["options"])
                q_copy["variant_mode"] = chosen.get("variant_mode", "PARAPHRASED")
                q_copy["inversion_applied"] = bool(chosen.get("inversion_applied", False))

            # Safe MCQ option shuffling on every set >= 2
            if str(q_copy.get("question_type") or "").upper() == "MCQ" and isinstance(q_copy.get("options"), dict):
                new_opts, new_ans = shuffle_mcq_options(
                    q_copy["options"],
                    str(q_copy.get("correct_answer") or ""),
                    rng,
                )
                q_copy["options"] = new_opts
                q_copy["correct_answer"] = new_ans

            assembled.append(q_copy)

        if variant_index > 1 and shuffle_within_marks and len(assembled) > 2:
            # Lightly reorder adjacent questions inside identical mark tiers so section flow stays tidy
            grouped_indices: Dict[float, List[int]] = {}
            for idx, item in enumerate(assembled):
                m_val = float(item.get("marks", 1.0))
                grouped_indices.setdefault(m_val, []).append(idx)

            reordered = list(assembled)
            for idxs in grouped_indices.values():
                if len(idxs) > 1:
                    sub = [reordered[i] for i in idxs]
                    rng.shuffle(sub)
                    for dest_pos, val in zip(idxs, sub):
                        reordered[dest_pos] = val
            assembled = reordered

        # Re-number sequential display question_id inside snapshot cleanly? Keep original question_id for bank traceability!
        return assembled

    @classmethod
    def build_paper_variants(
        cls,
        master_questions: List[Dict[str, Any]],
        *,
        variant_count: int = 1,
        variants_map: Optional[Dict[int, List[Dict[str, Any]]]] = None,
        proficiency_tier: Optional[int] = None,
        seed: Optional[int] = None,
        shuffle_within_marks: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Return `variant_count` dicts:
        [{"variant_index": 1..N, "proficiency_tier": int|None, "questions": [...]}, ...]
        Runs in <5ms for 100 variants with ~0 MB RAM overhead.
        """
        count = max(1, min(250, int(variant_count)))
        v_map = variants_map if variants_map is not None else {}
        base_seed = seed if seed is not None else (int(proficiency_tier or 0) * 1009 + len(master_questions) * 37)

        bundles: List[Dict[str, Any]] = []
        seen_signatures = set()
        for v_idx in range(1, count + 1):
            best_snapshot: Optional[List[Dict[str, Any]]] = None
            for attempt in range(4):
                rng = random.Random(base_seed + v_idx * 7919 + attempt * 104729)
                candidate = cls._assemble_single_variant(
                    master_questions,
                    v_map,
                    variant_index=v_idx,
                    rng=rng,
                    shuffle_within_marks=shuffle_within_marks,
                )
                sig = tuple(
                    (
                        item.get("question_text", "")[:90],
                        item.get("correct_answer", ""),
                        tuple(sorted((item.get("options") or {}).items())) if isinstance(item.get("options"), dict) else (),
                    )
                    for item in candidate
                )
                best_snapshot = candidate
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    break

            bundles.append(
                {
                    "variant_index": v_idx,
                    "proficiency_tier": proficiency_tier,
                    "questions": best_snapshot or copy.deepcopy(master_questions),
                }
            )
        return bundles
