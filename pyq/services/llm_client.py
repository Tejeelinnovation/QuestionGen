"""
Shared Gemini Flash JSON client for the PYQ analyzer.

Reuses project GEMINI_API_KEY / GEMINI_MODEL_NAME settings, exponential retry
for 429/503 spikes, and LLMQuestionGenerationService._robust_latex_json_repair.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Optional

import requests
from django.conf import settings

from generation.services.llm_generation import LLMQuestionGenerationService

logger = logging.getLogger(__name__)


def get_gemini_config() -> tuple[str, str]:
    """Return (api_key, model_name) from Django settings or environment."""
    api_key = ""
    model_name = "gemini-2.5-flash"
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
    Execute a Gemini generateContent call requesting JSON output and repair
    any LaTeX backslash escapes before returning parsed JSON (or None on failure).
    """
    api_key, model_name = get_gemini_config()
    if not api_key:
        return None

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent?key={api_key}"
    )

    payload: dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
            "responseMimeType": "application/json",
        },
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    for attempt in range(max_retries):
        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504):
                wait_sec = min(16, 2 ** (attempt + 1))
                logger.warning(
                    "PYQ Gemini transient HTTP %s (attempt %s/%s). Retrying in %ss.",
                    resp.status_code,
                    attempt + 1,
                    max_retries,
                    wait_sec,
                )
                time.sleep(wait_sec)
                continue

            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None
            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            if not raw_text:
                return None

            parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw_text)
            if parsed is not None:
                return parsed
            return None
        except requests.RequestException as exc:
            if attempt == max_retries - 1:
                logger.warning("PYQ Gemini request failed after retries: %s", exc)
                return None
            time.sleep(2 ** (attempt + 1))
        except Exception as exc:
            logger.warning("PYQ Gemini unexpected parse error: %s", exc)
            return None

    return None
