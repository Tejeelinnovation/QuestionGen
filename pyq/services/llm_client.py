"""
Shared Gemini Flash JSON client for the PYQ extractor & analyzer.

Features:
- Prioritized multi-model fallback chain (default: gemini-3.5-flash-lite ->
  gemini-3.1-flash-lite -> gemini-3.5-flash -> gemini-2.5-flash ->
  gemini-2.5-flash-lite) so HTTP 503/429/404 spikes switch immediately.
- Short per-model cooldown + automatic switch-back to top priority models once
  their cooldown expires so quality stays high when primary models recover.
- RECITATION paraphrase fallback, MAX_TOKENS JSON array recovery, and
  LLMQuestionGenerationService._robust_latex_json_repair.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from django.conf import settings

from core.ai_quota import record_gemini_call, record_model_switch
from generation.services.llm_generation import LLMQuestionGenerationService

logger = logging.getLogger(__name__)

DEFAULT_PRIMARY_MODEL = "gemini-3.5-flash-lite"
DEFAULT_MODEL_FALLBACK_CHAIN: Tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-3.6-flash",
)

COOLDOWN_TRANSIENT_SECONDS = 60.0
COOLDOWN_NOT_FOUND_SECONDS = 300.0

_COOLDOWN_LOCK = threading.Lock()
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}


def reset_model_cooldowns() -> None:
    """Clear in-memory model cooldown state (primarily for tests/diagnostics)."""
    with _COOLDOWN_LOCK:
        _MODEL_COOLDOWN_UNTIL.clear()


def _mark_model_cooldown(model_name: str, seconds: float) -> None:
    with _COOLDOWN_LOCK:
        _MODEL_COOLDOWN_UNTIL[model_name] = max(
            _MODEL_COOLDOWN_UNTIL.get(model_name, 0.0),
            time.monotonic() + max(1.0, seconds),
        )


def _clear_model_cooldown(model_name: str) -> None:
    with _COOLDOWN_LOCK:
        _MODEL_COOLDOWN_UNTIL.pop(model_name, None)


def _is_model_cooled_down(model_name: str, now: Optional[float] = None) -> bool:
    check_now = time.monotonic() if now is None else now
    with _COOLDOWN_LOCK:
        until = _MODEL_COOLDOWN_UNTIL.get(model_name)
        if until is None:
            return False
        if check_now >= until:
            _MODEL_COOLDOWN_UNTIL.pop(model_name, None)
            return False
        return True


def get_gemini_config() -> tuple[str, str]:
    """Return (api_key, primary_model_name) from Django settings or environment."""
    api_key = ""
    model_name = DEFAULT_PRIMARY_MODEL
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
    cleaned_model = model_name.strip().removeprefix("models/") or DEFAULT_PRIMARY_MODEL
    return api_key.strip(), cleaned_model


def get_model_priority_chain(primary_model: Optional[str] = None) -> List[str]:
    """
    Build deduplicated priority-ordered list of models starting with primary_model,
    then optional GEMINI_FALLBACK_MODELS env list, then DEFAULT_MODEL_FALLBACK_CHAIN.
    """
    if primary_model is None:
        _, primary_model = get_gemini_config()

    raw_candidates: List[str] = [primary_model]
    env_fallbacks = os.environ.get("GEMINI_FALLBACK_MODELS", "")
    if not env_fallbacks:
        try:
            if settings.configured:
                env_fallbacks = getattr(settings, "GEMINI_FALLBACK_MODELS", "") or ""
        except Exception:
            env_fallbacks = ""
    if env_fallbacks:
        raw_candidates.extend(x.strip() for x in env_fallbacks.split(",") if x.strip())

    raw_candidates.extend(DEFAULT_MODEL_FALLBACK_CHAIN)

    seen: set[str] = set()
    ordered: List[str] = []
    for cand in raw_candidates:
        norm = cand.strip().removeprefix("models/")
        if norm and norm not in seen:
            seen.add(norm)
            ordered.append(norm)
    return ordered


def _select_candidate_models(chain: List[str]) -> Tuple[List[str], bool]:
    """
    Return active models in strict priority order (top healthy models first).
    If every model in `chain` is currently in cooldown, returns the full `chain`
    with `all_cooled=True` so callers can still retry top models after a brief wait.
    """
    now = time.monotonic()
    active = [m for m in chain if not _is_model_cooled_down(m, now=now)]
    if active:
        return active, False
    return list(chain), True


def _repair_or_recover_json(raw_text: str, finish_reason: str) -> Optional[Any]:
    """Parse Gemini JSON output, recovering complete objects if MAX_TOKENS truncated an array."""
    if not raw_text:
        return None
    parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw_text)
    if parsed is not None:
        return parsed

    if finish_reason == "MAX_TOKENS":
        if "[" in raw_text:
            start_idx = raw_text.find("[")
            last_obj_end = raw_text.rfind("}")
            if last_obj_end > start_idx + 2:
                candidate = raw_text[start_idx : last_obj_end + 1].rstrip(", \n\r\t") + "]"
                recovered = LLMQuestionGenerationService._robust_latex_json_repair(candidate)
                if recovered is not None:
                    return recovered
        if "{" in raw_text:
            start_idx = raw_text.find("{")
            last_bracket = max(raw_text.rfind("]"), raw_text.rfind("}"))
            if last_bracket > start_idx + 2:
                candidate = raw_text[start_idx : last_bracket + 1].rstrip(", \n\r\t")
                if not candidate.endswith("}"):
                    candidate += "}"
                recovered = LLMQuestionGenerationService._robust_latex_json_repair(candidate)
                if recovered is not None:
                    return recovered
    return None


def _build_recitation_fallback_args(
    active_parts: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], str, float]:
    fallback_sys = (
        "Extract exam questions, topics, and visual bounding boxes as valid JSON. "
        "CRITICAL: Do NOT copy long reading passages, poems, or textbook prose verbatim. "
        "Paraphrase questions concisely (<= 25 words per question_text) and preserve formulas in $...$."
    )
    first_txt = active_parts[0].get("text", "") if active_parts and isinstance(active_parts[0], dict) else ""
    other_parts = active_parts[1:] if active_parts and isinstance(active_parts[0], dict) else active_parts
    next_parts = [
        {
            "text": (
                f"{first_txt}\nNOTE: Paraphrase long passages in your own words to avoid verbatim quoting."
            ).strip()
        },
        *other_parts,
    ]
    return next_parts, fallback_sys, 0.25


def _invoke_single_model(
    *,
    api_key: str,
    model_name: str,
    parts: List[Dict[str, Any]],
    system_instruction: str,
    temperature: float,
    max_tokens: int,
    timeout: int,
    allow_recitation_fallback: bool,
) -> Tuple[Optional[Any], str, Optional[str], Optional[float]]:
    """
    Call one Gemini model.
    Returns (parsed_or_None, status_tag, error_message, cooldown_seconds_or_None).
    """
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent?key={api_key}"
    )

    active_parts = list(parts)
    active_sys = system_instruction
    active_temp = temperature

    for attempt_idx in range(2 if allow_recitation_fallback else 1):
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
                record_gemini_call(
                    model_name,
                    status="RATE_LIMITED",
                    feature="pyq_extraction",
                    error_message=f"HTTP 429 on {model_name}",
                    cooldown_seconds=COOLDOWN_TRANSIENT_SECONDS,
                )
                return None, "rate_limited", f"HTTP 429 on {model_name}: {resp.text[:180]}", COOLDOWN_TRANSIENT_SECONDS
            if resp.status_code == 404:
                record_gemini_call(
                    model_name,
                    status="NOT_FOUND",
                    feature="pyq_extraction",
                    error_message=f"HTTP 404 on {model_name}",
                    cooldown_seconds=COOLDOWN_NOT_FOUND_SECONDS,
                )
                return None, "error", f"HTTP 404 on {model_name}", COOLDOWN_NOT_FOUND_SECONDS
            if resp.status_code in (500, 502, 503, 504):
                record_gemini_call(
                    model_name,
                    status="RATE_LIMITED" if resp.status_code == 503 else "ERROR",
                    feature="pyq_extraction",
                    error_message=f"HTTP {resp.status_code} on {model_name}",
                    cooldown_seconds=COOLDOWN_TRANSIENT_SECONDS,
                )
                return None, "error", f"HTTP {resp.status_code} on {model_name}", COOLDOWN_TRANSIENT_SECONDS

            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                record_gemini_call(
                    model_name,
                    status="ERROR",
                    feature="pyq_extraction",
                    usage_metadata=data.get("usageMetadata"),
                    error_message="Empty candidates",
                )
                return None, "error", f"Empty candidates on {model_name} ({data.get('promptFeedback')})", None

            cand0 = candidates[0]
            finish_reason = cand0.get("finishReason", "")
            cand_parts = (cand0.get("content") or {}).get("parts") or []
            raw_text = "".join(p.get("text", "") for p in cand_parts if isinstance(p, dict)).strip()

            if finish_reason == "RECITATION" or not raw_text:
                status_tag = "recitation" if finish_reason == "RECITATION" else "error"
                err_msg = f"Gemini {model_name} stopped with finishReason={finish_reason or 'empty'}"
                record_gemini_call(
                    model_name,
                    status="ERROR",
                    feature="pyq_extraction",
                    usage_metadata=data.get("usageMetadata"),
                    error_message=err_msg,
                )
                if allow_recitation_fallback and attempt_idx == 0:
                    active_parts, active_sys, active_temp = _build_recitation_fallback_args(active_parts)
                    continue
                return None, status_tag, err_msg, None

            parsed = _repair_or_recover_json(raw_text, finish_reason)
            if parsed is not None:
                record_gemini_call(
                    model_name,
                    status="OK",
                    feature="pyq_extraction",
                    usage_metadata=data.get("usageMetadata"),
                )
                return parsed, "ok", None, None

            record_gemini_call(
                model_name,
                status="ERROR",
                feature="pyq_extraction",
                usage_metadata=data.get("usageMetadata"),
                error_message=f"Unparseable JSON ({finish_reason})",
            )
            return None, "error", f"Unparseable JSON on {model_name} ({finish_reason}, {len(raw_text)} chars)", None
        except requests.Timeout as exc:
            record_gemini_call(
                model_name,
                status="ERROR",
                feature="pyq_extraction",
                error_message=f"Timeout: {str(exc)[:140]}",
                cooldown_seconds=COOLDOWN_TRANSIENT_SECONDS,
            )
            return None, "error", f"Timeout on {model_name}: {str(exc)[:140]}", COOLDOWN_TRANSIENT_SECONDS
        except requests.RequestException as exc:
            record_gemini_call(
                model_name,
                status="ERROR",
                feature="pyq_extraction",
                error_message=str(exc)[:160],
                cooldown_seconds=COOLDOWN_TRANSIENT_SECONDS,
            )
            return None, "error", f"Request error on {model_name}: {str(exc)[:160]}", COOLDOWN_TRANSIENT_SECONDS
        except Exception as exc:
            record_gemini_call(
                model_name,
                status="ERROR",
                feature="pyq_extraction",
                error_message=str(exc)[:160],
            )
            return None, "error", f"Parse error on {model_name}: {str(exc)[:160]}", None

    return None, "error", f"Exhausted attempts on {model_name}", None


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
    Execute a multimodal/text Gemini generateContent call requesting JSON output,
    automatically falling back across the priority model chain on 503/429/404
    and returning to top priority models automatically once cooldown expires.

    Returns (parsed_json_or_None, status_code_tag, error_message_or_None).
    status_code_tag is one of: 'ok', 'no_api_key', 'rate_limited', 'recitation', 'error'.
    """
    api_key, primary_model = get_gemini_config()
    if not api_key:
        return None, "no_api_key", "GEMINI_API_KEY is not configured."

    has_binary = any(isinstance(p, dict) and "inline_data" in p for p in parts)
    effective_timeout = min(int(timeout or 60), 65 if has_binary else 35)

    chain = get_model_priority_chain(primary_model)
    last_err: Optional[str] = None
    last_status = "error"
    rounds = 1

    for round_idx in range(rounds):
        candidate_models, all_cooled = _select_candidate_models(chain)
        if all_cooled and round_idx == 0:
            time.sleep(1.5)

        for cand_idx, model_name in enumerate(candidate_models):
            if cand_idx > 0:
                record_model_switch(
                    candidate_models[cand_idx - 1],
                    model_name,
                    reason=last_err or last_status or "Rate limit / fallback",
                    feature="pyq_extraction",
                )
            parsed, status_tag, err_msg, cooldown_sec = _invoke_single_model(
                api_key=api_key,
                model_name=model_name,
                parts=parts,
                system_instruction=system_instruction,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=effective_timeout,
                allow_recitation_fallback=allow_recitation_fallback,
            )
            if status_tag == "ok":
                _clear_model_cooldown(model_name)
                return parsed, "ok", None

            last_status = status_tag
            last_err = err_msg
            if cooldown_sec:
                _mark_model_cooldown(model_name, cooldown_sec)
                logger.warning(
                    "PYQ Gemini fallback triggered (%s). Cooldown %ss; trying next model in chain.",
                    err_msg or status_tag,
                    int(cooldown_sec),
                )
            else:
                logger.warning("PYQ Gemini model %s did not return usable output: %s", model_name, err_msg)

        if round_idx < rounds - 1:
            time.sleep(2.0)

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
