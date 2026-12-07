"""
Shared Gemini Flash JSON client for the PYQ extractor & analyzer.

Reuses project GEMINI_API_KEY / GEMINI_MODEL_NAME settings, exponential retry
for 429/503 spikes, RECITATION paraphrase fallback, MAX_TOKENS array recovery,
and LLMQuestionGenerationService._robust_latex_json_repair.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from django.conf import settings

from generation.services.llm_generation import LLMQuestionGenerationService

logger = logging.getLogger(__name__)


def get_gemini_config() -> tuple[str, str]:
    """Return (api_key, model_name) from Django settings or environment."""
    api_key = ""
    model_name = "gemini-3.5-flash-lite"
    try:
        if settings.configured:
            api_key = getattr(settings, "GEMINI_API_KEY", "") or ""
            model_name = (
                getattr(settings, "GEMINI_MODEL_NAME", "")
                or getattr(settings, "GEMINI_MODEL", "")
                or model_name
            )
    except Exception:
        pass
    api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
    model_name = os.environ.get("GEMINI_MODEL_NAME") or os.environ.get("GEMINI_MODEL") or model_name
    return api_key.strip(), model_name.strip()


def _repair_or_recover_json(raw_text: str, finish_reason: str) -> Optional[Any]:
    """Parse Gemini JSON output, recovering complete objects if MAX_TOKENS truncated an array."""
    if not raw_text:
        return None
    parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw_text)
    if parsed is not None:
        return parsed

    if finish_reason == "MAX_TOKENS" and "[" in raw_text:
        start_idx = raw_text.find("[")
        last_obj_end = raw_text.rfind("}")
        if last_obj_end > start_idx + 2:
            candidate = raw_text[start_idx : last_obj_end + 1].rstrip(", \n\r\t") + "]"
            recovered = LLMQuestionGenerationService._robust_latex_json_repair(candidate)
            if recovered is not None:
                return recovered
    return None


def call_gemini_parts_with_status(
    parts: List[Dict[str, Any]],
    *,
    system_instruction: str = "",
    temperature: float = 0.1,
    max_tokens: int = 8192,
    timeout: int = 90,
    max_retries: int = 3,
    allow_recitation_fallback: bool = True,
) -> Tuple[Optional[Any], str, Optional[str]]:
    """
    Execute a multimodal/text Gemini generateContent call requesting JSON output.
    Returns (parsed_json_or_None, status_code_tag, error_message_or_None).
    status_code_tag is one of: 'ok', 'no_api_key', 'rate_limited', 'recitation', 'error'.
    """
    api_key, model_name = get_gemini_config()
    if not api_key:
        return None, "no_api_key", "GEMINI_API_KEY is not configured."

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent?key={api_key}"
    )

    active_parts = list(parts)
    active_sys = system_instruction
    active_temp = temperature
    recitation_retried = False
    last_err: Optional[str] = None
    last_status = "error"

    for attempt in range(max_retries):
        payload: Dict[str, Any] = {
            "contents": [{"role": "user", "parts": active_parts}],
            "generationConfig": {
                "temperature": active_temp,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
            },
        }
        if active_sys:
            payload["systemInstruction"] = {"parts": [{"text": active_sys}]}

        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            if resp.status_code == 429:
                last_status = "rate_limited"
                last_err = f"HTTP 429 rate limit: {resp.text[:200]}"
                if attempt < max_retries - 1:
                    wait_sec = min(20, 4 * (attempt + 1))
                    logger.warning("PYQ Gemini 429 (attempt %s/%s). Retrying in %ss.", attempt + 1, max_retries, wait_sec)
                    time.sleep(wait_sec)
                    continue
                return None, "rate_limited", last_err

            if resp.status_code in (500, 502, 503, 504):
                last_status = "error"
                last_err = f"HTTP {resp.status_code}"
                if attempt < max_retries - 1:
                    wait_sec = min(16, 2 ** (attempt + 1))
                    logger.warning("PYQ Gemini HTTP %s (attempt %s/%s). Retrying in %ss.", resp.status_code, attempt + 1, max_retries, wait_sec)
                    time.sleep(wait_sec)
                    continue
                return None, "error", last_err

            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None, "error", f"Empty candidates ({data.get('promptFeedback')})"

            cand0 = candidates[0]
            finish_reason = cand0.get("finishReason", "")
            cand_parts = (cand0.get("content") or {}).get("parts") or []
            raw_text = "".join(p.get("text", "") for p in cand_parts if isinstance(p, dict)).strip()

            if finish_reason == "RECITATION" or not raw_text:
                last_status = "recitation" if finish_reason == "RECITATION" else "error"
                last_err = f"Gemini stopped with finishReason={finish_reason or 'empty'}"
                if allow_recitation_fallback and not recitation_retried:
                    recitation_retried = True
                    active_sys = (
                        "Extract exam questions, topics, and visual bounding boxes as valid JSON. "
                        "CRITICAL: Do NOT copy long reading passages, poems, or textbook prose verbatim. "
                        "Paraphrase questions concisely (<= 25 words per question_text) and preserve formulas in $...$."
                    )
                    first_txt = active_parts[0].get("text", "") if active_parts and isinstance(active_parts[0], dict) else ""
                    other_parts = active_parts[1:] if active_parts and isinstance(active_parts[0], dict) else active_parts
                    active_parts = [
                        {
                            "text": (
                                f"{first_txt}\nNOTE: Paraphrase long passages in your own words to avoid verbatim quoting."
                            ).strip()
                        },
                        *other_parts,
                    ]
                    active_temp = 0.25
                    continue
                return None, last_status, last_err

            parsed = _repair_or_recover_json(raw_text, finish_reason)
            if parsed is not None:
                return parsed, "ok", None

            last_err = f"Unparseable JSON ({finish_reason}, {len(raw_text)} chars)"
            last_status = "error"
        except requests.RequestException as exc:
            last_err = str(exc)[:200]
            last_status = "error"
            if attempt == max_retries - 1:
                logger.warning("PYQ Gemini request failed after retries: %s", exc)
                return None, "error", last_err
            time.sleep(2 ** (attempt + 1))
        except Exception as exc:
            logger.warning("PYQ Gemini unexpected parse error: %s", exc)
            return None, "error", str(exc)[:200]

    return None, last_status, last_err


def call_gemini_json(
    prompt: str,
    *,
    system_instruction: str = "",
    temperature: float = 0.1,
    max_tokens: int = 4096,
    timeout: int = 90,
    max_retries: int = 3,
) -> Optional[Any]:
    """
    Execute a text-only Gemini generateContent call requesting JSON output and repair
    any LaTeX backslash escapes before returning parsed JSON (or None on failure).
    """
    parsed, _, _ = call_gemini_parts_with_status(
        [{"text": prompt}],
        system_instruction=system_instruction,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        max_retries=max_retries,
        allow_recitation_fallback=True,
    )
    return parsed
