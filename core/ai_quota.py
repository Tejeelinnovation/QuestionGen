"""
Unified Gemini API Quota & Model-Switching Telemetry Service.

Tracks all backend Gemini API calls across paper generation, PDF diagram vision,
PYQ analysis, and content ingestion:
- Persistent daily counters in DB (aligned to Google AI Studio's Pacific Time reset day)
- Sliding 60-second window RPM tracking & reset countdown
- Active model & automatic fallback switch history
- Per-model cooldown state and Super Admin configurable limits / calibration offsets
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone as dt_timezone
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, OperationalError, ProgrammingError
from django.db.models import F
from django.utils import timezone

logger = logging.getLogger(__name__)

# Active Gemini 3.x fallback priority order (no retired 1.5/2.5 defaults)
ACTIVE_FALLBACK_MODELS: Tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
)

GROQ_FALLBACK_MODELS: Tuple[str, ...] = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
)

GROQ_MODEL_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "openai/gpt-oss-20b": {
        "display_name": "GPT-OSS 20B (Groq)",
        "rpm_limit": 10,
        "rpd_limit": 100,
        "tpm_limit": 8000,
        "tpd_limit": 200000,
    },
    "openai/gpt-oss-120b": {
        "display_name": "GPT-OSS 120B (Groq)",
        "rpm_limit": 10,
        "rpd_limit": 100,
        "tpm_limit": 8000,
        "tpd_limit": 200000,
    },
    "qwen/qwen3.8-27b": {
        "display_name": "Qwen 3.8 27B (Groq)",
        "rpm_limit": 10,
        "rpd_limit": 100,
        "tpm_limit": 8000,
        "tpd_limit": 200000,
    },
}

DEPRECATED_MODEL_ALIASES: Tuple[str, ...] = (
    "gemini-flash-latest",
    "gemini-1.5-flash",
    "gemini-2.0-flash",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
)

# Ordered defaults reflecting Google Gemini Free Tier baselines & active fallback chain
KNOWN_MODEL_DEFAULTS: List[Dict[str, Any]] = [
    {
        "model_name": "gemini-3.5-flash-lite",
        "display_name": "Gemini 3.5 Flash-Lite",
        "rpm_limit": 15,
        "rpd_limit": 1000,
        "tpm_limit": 250000,
        "tier_label": "Primary Lite",
    },
    {
        "model_name": "gemini-3.5-flash",
        "display_name": "Gemini 3.5 Flash",
        "rpm_limit": 10,
        "rpd_limit": 250,
        "tpm_limit": 250000,
        "tier_label": "Fallback Flash",
    },
    {
        "model_name": "gemini-3.1-flash-lite",
        "display_name": "Gemini 3.1 Flash-Lite",
        "rpm_limit": 15,
        "rpd_limit": 1000,
        "tpm_limit": 250000,
        "tier_label": "Lite Backup",
    },
    {
        "model_name": "gemini-3-flash-preview",
        "display_name": "Gemini 3 Flash Preview",
        "rpm_limit": 10,
        "rpd_limit": 250,
        "tpm_limit": 250000,
        "tier_label": "Preview Flash",
    },
    {
        "model_name": "gemini-3.6-flash",
        "display_name": "Gemini 3.6 Flash",
        "rpm_limit": 10,
        "rpd_limit": 250,
        "tpm_limit": 250000,
        "tier_label": "Backup Flash",
    },
    {
        "model_name": "gemini-3.8-flash",
        "display_name": "Gemini 3.8 Flash",
        "rpm_limit": 10,
        "rpd_limit": 250,
        "tpm_limit": 250000,
        "tier_label": "Ingestion Vision",
    },
]

_DEFAULTS_MAP: Dict[str, Dict[str, Any]] = {m["model_name"]: m for m in KNOWN_MODEL_DEFAULTS}

FEATURE_LABELS: Dict[str, str] = {
    "paper_generation": "AI Paper Creation",
    "pdf_diagram_vision": "PDF Vision & OCR",
    "pyq_extraction": "PYQ Analysis",
    "content_ingestion": "Dataset Ingestion",
}

_STATE_LOCK = threading.Lock()
_RPM_TIMESTAMPS: Dict[str, List[float]] = {}
_TPM_EVENTS: Dict[str, List[Tuple[float, int]]] = {}
_LOCAL_COOLDOWNS: Dict[str, float] = {}
_RUNTIME_STATE: Dict[str, Any] = {
    "active_model": None,
    "last_switch": None,
    "last_groq_switch": None,
}

_CACHE_RPM_PREFIX = "ai_quota:rpm:"
_CACHE_TPM_PREFIX = "ai_quota:tpm:"
_CACHE_RUNTIME_KEY = "ai_quota:runtime_state"
_CACHE_GROQ_SWITCH_KEY = "ai_quota:last_groq_switch"
_CACHE_COOLDOWN_PREFIX = "ai_quota:cooldown:"


def normalize_model_name(model_name: str) -> str:
    """Strip 'models/' prefix and whitespace from a Gemini model identifier."""
    return (model_name or "").strip().removeprefix("models/")


def get_pt_now_and_reset() -> Tuple[date, str, int]:
    """
    Return (quota_date_pt, pt_now_iso, seconds_until_midnight_pt).
    Google AI Studio daily RPD counters reset at 00:00 Pacific Time (America/Los_Angeles).
    Uses zoneinfo when tzdata is available, with pure-stdlib US DST fallback otherwise.
    """
    utc_now = datetime.now(dt_timezone.utc)
    pt_now: Optional[datetime] = None
    try:
        from zoneinfo import ZoneInfo

        pt_now = utc_now.astimezone(ZoneInfo("America/Los_Angeles"))
    except Exception:
        year = utc_now.year
        # 2nd Sunday in March at 02:00 PST (10:00 UTC)
        march_first = datetime(year, 3, 1, 10, 0, tzinfo=dt_timezone.utc)
        days_to_sun_mar = (6 - march_first.weekday()) % 7
        dst_start = march_first + timedelta(days=days_to_sun_mar + 7)
        # 1st Sunday in November at 02:00 PDT (09:00 UTC)
        nov_first = datetime(year, 11, 1, 9, 0, tzinfo=dt_timezone.utc)
        days_to_sun_nov = (6 - nov_first.weekday()) % 7
        dst_end = nov_first + timedelta(days=days_to_sun_nov)

        offset_hours = -7 if dst_start <= utc_now < dst_end else -8
        pt_tz = dt_timezone(timedelta(hours=offset_hours))
        pt_now = utc_now.astimezone(pt_tz)

    next_midnight = (pt_now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    reset_seconds = max(0, int((next_midnight - pt_now).total_seconds()))
    return pt_now.date(), pt_now.isoformat(), reset_seconds


def get_active_model_chain(primary_model: Optional[str] = None) -> List[str]:
    """
    Build deduplicated active Gemini model priority chain.
    Automatically upgrades retired/deprecated aliases to gemini-3.5-flash-lite
    so dead 404 endpoints are never probed during generation or OCR.
    """
    cfg_primary = "gemini-3.5-flash-lite"
    env_fallbacks = ""
    try:
        if settings.configured:
            cfg_primary = getattr(settings, "GEMINI_MODEL_NAME", "") or cfg_primary
            env_fallbacks = getattr(settings, "GEMINI_FALLBACK_MODELS", "") or ""
    except Exception:
        pass

    raw_primary = normalize_model_name(
        primary_model
        or os.environ.get("GEMINI_MODEL_NAME")
        or os.environ.get("GEMINI_MODEL")
        or cfg_primary
    ) or "gemini-3.5-flash-lite"
    if raw_primary in DEPRECATED_MODEL_ALIASES:
        raw_primary = "gemini-3.5-flash-lite"

    env_fallbacks = env_fallbacks or os.environ.get("GEMINI_FALLBACK_MODELS", "")
    raw_candidates: List[str] = [raw_primary]
    if env_fallbacks:
        raw_candidates.extend(normalize_model_name(x) for x in env_fallbacks.split(","))
    raw_candidates.extend(ACTIVE_FALLBACK_MODELS)

    seen: set[str] = set()
    chain: List[str] = []
    for m in raw_candidates:
        if m and m not in DEPRECATED_MODEL_ALIASES and m not in seen:
            seen.add(m)
            chain.append(m)
    return chain


def get_secondary_model_chain(primary_model: Optional[str] = None) -> List[str]:
    """
    Build a Lane-2 Gemini model chain that prioritizes distinct healthy models
    ahead of Lane 1's active primary model so Dual-Model Gemini parallel workers
    avoid colliding on the same 15 RPM bucket while retaining full fallback safety.
    """
    base_chain = get_active_model_chain(primary_model)
    if len(base_chain) <= 1:
        return base_chain

    lane1_primary = base_chain[0]
    preferred_lite = [m for m in base_chain[1:] if "lite" in m]
    other_secondary = [m for m in base_chain[1:] if "lite" not in m]
    # Prefer another Flash-Lite model first (e.g. gemini-3.1-flash-lite, 1000 RPD)
    return preferred_lite + other_secondary + [lane1_primary]


def get_groq_api_key() -> str:
    """Read optional GROQ_API_KEY from Django settings (respecting overrides) or environment."""
    try:
        if settings.configured and hasattr(settings, "GROQ_API_KEY"):
            return str(getattr(settings, "GROQ_API_KEY") or "").strip()
    except Exception:
        pass
    return os.environ.get("GROQ_API_KEY", "").strip()


def get_groq_model_chain(primary_model: Optional[str] = None) -> List[str]:
    """Build ordered active Groq model priority chain."""
    cfg_primary = ""
    env_fallbacks = ""
    try:
        if settings.configured:
            cfg_primary = getattr(settings, "GROQ_MODEL_NAME", "") or ""
            env_fallbacks = getattr(settings, "GROQ_FALLBACK_MODELS", "") or ""
    except Exception:
        pass

    raw_primary = (primary_model or os.environ.get("GROQ_MODEL_NAME") or cfg_primary or "").strip()
    env_fallbacks = env_fallbacks or os.environ.get("GROQ_FALLBACK_MODELS", "")

    candidates: List[str] = []
    if raw_primary:
        candidates.append(raw_primary)
    if env_fallbacks:
        candidates.extend(x.strip() for x in env_fallbacks.split(",") if x.strip())
    candidates.extend(GROQ_FALLBACK_MODELS)

    seen: set[str] = set()
    chain: List[str] = []
    for m in candidates:
        if m and m not in seen:
            seen.add(m)
            chain.append(m)
    return chain


def _append_tpm_event(model_name: str, now_epoch: float, tokens: int) -> None:
    if tokens <= 0:
        return
    cutoff = now_epoch - 60.0
    ev = (float(now_epoch), int(tokens))
    with _STATE_LOCK:
        items = [(ts, tk) for (ts, tk) in _TPM_EVENTS.get(model_name, []) if ts > cutoff]
        items.append(ev)
        _TPM_EVENTS[model_name] = items

    try:
        cache_key = f"{_CACHE_TPM_PREFIX}{model_name}"
        cached = cache.get(cache_key) or []
        merged = [(float(ts), int(tk)) for (ts, tk) in cached if float(ts) > cutoff]
        merged.append(ev)
        cache.set(cache_key, merged, timeout=90)
    except Exception:
        pass


def _get_tpm_window_stats(model_name: str, now_epoch: float) -> Tuple[int, int]:
    """Return (tokens_in_last_60s, seconds_until_oldest_expires)."""
    cutoff = now_epoch - 60.0
    with _STATE_LOCK:
        mem_items = [(ts, tk) for (ts, tk) in _TPM_EVENTS.get(model_name, []) if ts > cutoff]
        _TPM_EVENTS[model_name] = mem_items

    cache_items: List[Tuple[float, int]] = []
    try:
        cached = cache.get(f"{_CACHE_TPM_PREFIX}{model_name}") or []
        cache_items = [(float(ts), int(tk)) for (ts, tk) in cached if float(ts) > cutoff]
    except Exception:
        pass

    # Merge preferring richer set cleanly (avoid double-counting exact timestamp matches)
    combined_by_ts: Dict[float, int] = {}
    for ts, tk in cache_items + mem_items:
        combined_by_ts[ts] = max(combined_by_ts.get(ts, 0), tk)
    if not combined_by_ts:
        return 0, 0
    oldest = min(combined_by_ts.keys())
    reset_in = max(1, min(60, int(round((oldest + 60.0) - now_epoch))))
    return sum(combined_by_ts.values()), reset_in


def select_ready_groq_models(chain: List[str]) -> Tuple[List[str], bool]:
    """
    Order Groq models with Gemini-grade intelligence:
    1. Exclude cooled-down models AND models that already hit daily RPD/TPD limits.
    2. Proactively place models with healthy 60-second RPM & 8K TPM headroom ahead of
       models nearing >=72% TPM or >=80% RPM so burst batches rotate BEFORE hitting HTTP 429.
    3. Return `([], True)` if all models are exhausted/long-cooled so callers spill cleanly to Gemini.
    """
    now_epoch = time.time()
    daily_usage_map: Dict[str, Tuple[int, int]] = {}
    try:
        from core.models import AIModelDailyUsage

        quota_date, _, _ = get_pt_now_and_reset()
        for row in AIModelDailyUsage.objects.filter(quota_date=quota_date, model_name__startswith="groq:"):
            m_short = str(row.model_name).removeprefix("groq:")
            daily_usage_map[m_short] = (
                int(row.requests_total or 0) + int(row.baseline_used_offset or 0),
                int(row.total_tokens or 0),
            )
    except (OperationalError, ProgrammingError):
        pass
    except Exception:
        pass

    headroom_ready: List[str] = []
    near_cap_ready: List[Tuple[float, str]] = []
    short_cooled: List[Tuple[int, str]] = []

    for m in chain:
        scoped = f"groq:{m}"
        rem = _get_model_cooldown_remaining(scoped)
        if rem > 0:
            # Long cooldowns (>10 min) denote daily exhaustion / dead model; don't sleep-retry
            if rem <= 300:
                short_cooled.append((rem, m))
            continue

        meta = GROQ_MODEL_DEFAULTS.get(
            m,
            {"rpm_limit": 10, "rpd_limit": 100, "tpm_limit": 8000, "tpd_limit": 200000},
        )
        rpd_used, tpd_used = daily_usage_map.get(m, (0, 0))
        if rpd_used >= int(meta["rpd_limit"]) or tpd_used >= int(meta["tpd_limit"]):
            continue

        rpm_used, _ = _get_rpm_window_stats(scoped, now_epoch)
        tpm_used, _ = _get_tpm_window_stats(scoped, now_epoch)
        rpm_lim = max(1, int(meta["rpm_limit"]))
        tpm_lim = max(1000, int(meta["tpm_limit"]))
        rpm_ratio = rpm_used / rpm_lim
        tpm_ratio = tpm_used / tpm_lim

        if rpm_ratio >= 0.80 or tpm_ratio >= 0.72:
            near_cap_ready.append((max(rpm_ratio, tpm_ratio), m))
        else:
            headroom_ready.append(m)

    ordered_ready = headroom_ready + [m for _, m in sorted(near_cap_ready, key=lambda item: item[0])]
    if ordered_ready:
        return ordered_ready, False
    short_cooled.sort(key=lambda item: item[0])
    return [m for _, m in short_cooled], True


def select_ready_models(chain: List[str]) -> Tuple[List[str], bool]:
    """
    Return ready (non-cooled-down) models in strict priority order.
    If every model is currently in cooldown, returns models sorted by
    shortest remaining cooldown with `all_cooled=True`.
    """
    ready: List[str] = []
    cooled: List[Tuple[int, str]] = []
    for m in chain:
        rem = _get_model_cooldown_remaining(m)
        if rem <= 0:
            ready.append(m)
        else:
            cooled.append((rem, m))
    if ready:
        return ready, False
    cooled.sort(key=lambda item: item[0])
    return [m for _, m in cooled] or list(chain), True


def _get_configured_chain() -> Tuple[bool, str, List[str]]:
    """Read Gemini API configuration & effective fallback priority chain."""
    api_key = ""
    try:
        if settings.configured:
            api_key = getattr(settings, "GEMINI_API_KEY", "") or ""
    except Exception:
        pass

    api_key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
    chain = get_active_model_chain()
    primary_model = chain[0] if chain else "gemini-3.5-flash-lite"
    return bool(api_key), primary_model, chain


def _append_rpm_timestamp(model_name: str, now_epoch: float) -> None:
    cutoff = now_epoch - 60.0
    with _STATE_LOCK:
        items = [ts for ts in _RPM_TIMESTAMPS.get(model_name, []) if ts > cutoff]
        items.append(now_epoch)
        _RPM_TIMESTAMPS[model_name] = items

    try:
        cache_key = f"{_CACHE_RPM_PREFIX}{model_name}"
        cached = cache.get(cache_key) or []
        merged = sorted({ts for ts in ([*cached, now_epoch]) if ts > cutoff})
        cache.set(cache_key, merged, timeout=90)
    except Exception:
        pass


def _get_rpm_window_stats(model_name: str, now_epoch: float) -> Tuple[int, int]:
    """Return (calls_in_last_60s, seconds_until_oldest_expires)."""
    cutoff = now_epoch - 60.0
    with _STATE_LOCK:
        mem_items = [ts for ts in _RPM_TIMESTAMPS.get(model_name, []) if ts > cutoff]
        _RPM_TIMESTAMPS[model_name] = mem_items

    cache_items: List[float] = []
    try:
        cached = cache.get(f"{_CACHE_RPM_PREFIX}{model_name}") or []
        cache_items = [float(ts) for ts in cached if float(ts) > cutoff]
    except Exception:
        pass

    combined = sorted(set(mem_items) | set(cache_items))
    if not combined:
        return 0, 0
    oldest = combined[0]
    reset_in = max(1, min(60, int(round((oldest + 60.0) - now_epoch))))
    return len(combined), reset_in


def _set_model_cooldown(model_name: str, cooldown_seconds: float) -> None:
    until = time.time() + max(1.0, float(cooldown_seconds))
    with _STATE_LOCK:
        _LOCAL_COOLDOWNS[model_name] = max(_LOCAL_COOLDOWNS.get(model_name, 0.0), until)
    try:
        cache.set(
            f"{_CACHE_COOLDOWN_PREFIX}{model_name}",
            until,
            timeout=int(max(5, cooldown_seconds + 5)),
        )
    except Exception:
        pass


def _clear_model_cooldown_state(model_name: str) -> None:
    with _STATE_LOCK:
        _LOCAL_COOLDOWNS.pop(model_name, None)
    try:
        cache.delete(f"{_CACHE_COOLDOWN_PREFIX}{model_name}")
    except Exception:
        pass


def _get_model_cooldown_remaining(model_name: str) -> int:
    now_epoch = time.time()
    until_epoch = 0.0
    with _STATE_LOCK:
        mem_until = _LOCAL_COOLDOWNS.get(model_name, 0.0)
        if mem_until > now_epoch:
            until_epoch = max(until_epoch, mem_until)
        elif model_name in _LOCAL_COOLDOWNS:
            _LOCAL_COOLDOWNS.pop(model_name, None)

    try:
        c_until = float(cache.get(f"{_CACHE_COOLDOWN_PREFIX}{model_name}") or 0.0)
        if c_until > now_epoch:
            until_epoch = max(until_epoch, c_until)
    except Exception:
        pass

    # Also inspect PYQ monotonic cooldown state if active in same process
    try:
        from pyq.services import llm_client as pyq_llm

        with pyq_llm._COOLDOWN_LOCK:
            mono_until = pyq_llm._MODEL_COOLDOWN_UNTIL.get(model_name)
        if mono_until is not None:
            mono_rem = mono_until - time.monotonic()
            if mono_rem > 0:
                until_epoch = max(until_epoch, now_epoch + mono_rem)
    except Exception:
        pass

    return max(0, int(round(until_epoch - now_epoch))) if until_epoch > now_epoch else 0


def _update_runtime_state(*, active_model: Optional[str] = None, last_switch: Optional[Dict[str, Any]] = None) -> None:
    with _STATE_LOCK:
        if active_model:
            _RUNTIME_STATE["active_model"] = active_model
        if last_switch is not None:
            _RUNTIME_STATE["last_switch"] = last_switch
        snapshot = dict(_RUNTIME_STATE)

    try:
        cached = cache.get(_CACHE_RUNTIME_KEY) or {}
        if active_model:
            cached["active_model"] = active_model
        if last_switch is not None:
            cached["last_switch"] = last_switch
        cache.set(_CACHE_RUNTIME_KEY, {**snapshot, **cached}, timeout=86400)
    except Exception:
        pass


def _get_runtime_state() -> Dict[str, Any]:
    with _STATE_LOCK:
        mem_state = dict(_RUNTIME_STATE)
    try:
        cached = cache.get(_CACHE_RUNTIME_KEY) or {}
        return {
            "active_model": cached.get("active_model") or mem_state.get("active_model"),
            "last_switch": cached.get("last_switch") or mem_state.get("last_switch"),
        }
    except Exception:
        return mem_state


def _get_or_create_daily_row(model_name: str, quota_date: date):
    from core.models import AIModelDailyUsage

    row, _ = AIModelDailyUsage.objects.get_or_create(
        model_name=model_name,
        quota_date=quota_date,
    )
    return row


def record_model_switch(
    from_model: str,
    to_model: str,
    *,
    reason: str,
    feature: str = "",
) -> None:
    """Record a runtime fallback transition between Gemini models."""
    src = normalize_model_name(from_model)
    dst = normalize_model_name(to_model)
    if not dst or src == dst:
        return
    try:
        _update_runtime_state(
            active_model=dst,
            last_switch={
                "from_model": src,
                "to_model": dst,
                "reason": (reason or "Rate limit / fallback")[:140],
                "feature": feature,
                "timestamp": timezone.now().isoformat(),
            },
        )
    except Exception as exc:
        logger.debug("AI quota switch telemetry skipped: %s", exc)


def record_gemini_call(
    model_name: str,
    *,
    status: str,
    feature: str = "paper_generation",
    usage_metadata: Optional[Dict[str, Any]] = None,
    error_message: str = "",
    cooldown_seconds: Optional[float] = None,
) -> None:
    """
    Record one Gemini REST generateContent call attempt into rolling RPM memory/cache
    and persistent AIModelDailyUsage database counters. Never raises on failure.
    """
    clean_model = normalize_model_name(model_name)
    if not clean_model:
        return

    norm_status = (status or "ERROR").upper().strip()
    now_epoch = time.time()
    _append_rpm_timestamp(clean_model, now_epoch)

    if norm_status == "OK":
        _clear_model_cooldown_state(clean_model)
        _update_runtime_state(active_model=clean_model)
    elif cooldown_seconds and cooldown_seconds > 0:
        _set_model_cooldown(clean_model, cooldown_seconds)

    meta = usage_metadata or {}
    p_tok = int(meta.get("promptTokenCount") or 0)
    o_tok = int(meta.get("candidatesTokenCount") or 0)
    t_tok = int(meta.get("totalTokenCount") or (p_tok + o_tok))

    try:
        from core.models import AIModelDailyUsage

        quota_date, _, _ = get_pt_now_and_reset()
        try:
            row = _get_or_create_daily_row(clean_model, quota_date)
        except IntegrityError:
            row = AIModelDailyUsage.objects.get(model_name=clean_model, quota_date=quota_date)

        update_kwargs: Dict[str, Any] = {
            "requests_total": F("requests_total") + 1,
            "prompt_tokens": F("prompt_tokens") + max(0, p_tok),
            "output_tokens": F("output_tokens") + max(0, o_tok),
            "total_tokens": F("total_tokens") + max(0, t_tok),
            "last_status": norm_status[:32],
            "last_feature": (feature or "")[:64],
            "last_error": "" if norm_status == "OK" else (error_message or "")[:255],
            "last_called_at": timezone.now(),
        }
        if norm_status == "OK":
            update_kwargs["requests_succeeded"] = F("requests_succeeded") + 1
        elif norm_status == "RATE_LIMITED":
            update_kwargs["requests_rate_limited"] = F("requests_rate_limited") + 1
        else:
            update_kwargs["requests_errored"] = F("requests_errored") + 1

        # Update feature counter JSON safely
        fc = dict(row.feature_counts or {})
        if feature:
            fc[feature] = int(fc.get(feature, 0)) + 1
        update_kwargs["feature_counts"] = fc

        AIModelDailyUsage.objects.filter(pk=row.pk).update(**update_kwargs)
    except (OperationalError, ProgrammingError) as db_err:
        logger.debug("AI quota DB table unavailable yet: %s", db_err)
    except Exception as exc:
        logger.warning("Failed to record AI quota telemetry for %s: %s", clean_model, exc)


def clear_all_ai_cooldowns() -> None:
    """Clear cooldowns in both core quota tracker and PYQ client."""
    with _STATE_LOCK:
        keys = list(_LOCAL_COOLDOWNS.keys())
        _LOCAL_COOLDOWNS.clear()
    for m in keys + [d["model_name"] for d in KNOWN_MODEL_DEFAULTS] + [f"groq:{gm}" for gm in GROQ_FALLBACK_MODELS]:
        try:
            cache.delete(f"{_CACHE_COOLDOWN_PREFIX}{m}")
        except Exception:
            pass
    with _STATE_LOCK:
        _TPM_EVENTS.clear()
    try:
        cache.delete("ai_quota:groq_active_model")
        cache.delete(_CACHE_GROQ_SWITCH_KEY)
        with _STATE_LOCK:
            _RUNTIME_STATE["last_groq_switch"] = None
        for gm in GROQ_FALLBACK_MODELS:
            cache.delete(f"{_CACHE_TPM_PREFIX}groq:{gm}")
    except Exception:
        pass
    try:
        from pyq.services.llm_client import reset_model_cooldowns

        reset_model_cooldowns()
    except Exception:
        pass


def record_groq_switch(
    from_model: str,
    to_model: str,
    *,
    reason: str,
    feature: str = "paper_generation",
) -> None:
    """Record a runtime failover or proactive 8K TPM rotation between Groq models."""
    src = (from_model or "").strip().removeprefix("groq:")
    dst = (to_model or "").strip().removeprefix("groq:")
    if not dst or src == dst:
        return
    ev = {
        "from_model": src,
        "to_model": dst,
        "reason": (reason or "Groq rate-limit rotation")[:140],
        "feature": feature,
        "timestamp": timezone.now().isoformat(),
    }
    try:
        with _STATE_LOCK:
            _RUNTIME_STATE["last_groq_switch"] = ev
        cache.set(_CACHE_GROQ_SWITCH_KEY, ev, timeout=86400)
        cache.set("ai_quota:groq_active_model", dst, timeout=86400)
    except Exception:
        pass


def record_groq_call(
    model_name: str,
    *,
    status: str,
    feature: str = "paper_generation",
    usage_metadata: Optional[Dict[str, Any]] = None,
    error_message: str = "",
    cooldown_seconds: Optional[float] = None,
) -> None:
    """
    Record one Groq OpenAI-compatible chat completion attempt into rolling RPM/TPM
    cache and AIModelDailyUsage under `groq:<model_name>`. Never raises.
    """
    clean_raw = (model_name or "").strip().removeprefix("groq:")
    if not clean_raw:
        return
    scoped_name = f"groq:{clean_raw}"[:64]
    norm_status = (status or "ERROR").upper().strip()
    now_epoch = time.time()
    _append_rpm_timestamp(scoped_name, now_epoch)

    if norm_status == "OK":
        _clear_model_cooldown_state(scoped_name)
        try:
            cache.set("ai_quota:groq_active_model", clean_raw, timeout=86400)
        except Exception:
            pass
    elif cooldown_seconds and cooldown_seconds > 0:
        _set_model_cooldown(scoped_name, cooldown_seconds)

    meta = usage_metadata or {}
    p_tok = int(meta.get("prompt_tokens") or meta.get("promptTokenCount") or 0)
    o_tok = int(meta.get("completion_tokens") or meta.get("candidatesTokenCount") or 0)
    t_tok = int(meta.get("total_tokens") or meta.get("totalTokenCount") or (p_tok + o_tok))
    _append_tpm_event(scoped_name, now_epoch, t_tok)

    try:
        from core.models import AIModelDailyUsage

        quota_date, _, _ = get_pt_now_and_reset()
        try:
            row = _get_or_create_daily_row(scoped_name, quota_date)
        except IntegrityError:
            row = AIModelDailyUsage.objects.get(model_name=scoped_name, quota_date=quota_date)

        update_kwargs: Dict[str, Any] = {
            "requests_total": F("requests_total") + 1,
            "prompt_tokens": F("prompt_tokens") + max(0, p_tok),
            "output_tokens": F("output_tokens") + max(0, o_tok),
            "total_tokens": F("total_tokens") + max(0, t_tok),
            "last_status": norm_status[:32],
            "last_feature": (feature or "")[:64],
            "last_error": "" if norm_status == "OK" else (error_message or "")[:255],
            "last_called_at": timezone.now(),
        }
        if norm_status == "OK":
            update_kwargs["requests_succeeded"] = F("requests_succeeded") + 1
        elif norm_status == "RATE_LIMITED":
            update_kwargs["requests_rate_limited"] = F("requests_rate_limited") + 1
        else:
            update_kwargs["requests_errored"] = F("requests_errored") + 1

        fc = dict(row.feature_counts or {})
        if feature:
            fc[feature] = int(fc.get(feature, 0)) + 1
        update_kwargs["feature_counts"] = fc

        AIModelDailyUsage.objects.filter(pk=row.pk).update(**update_kwargs)
    except (OperationalError, ProgrammingError):
        pass
    except Exception as exc:
        logger.debug("Groq quota telemetry skipped: %s", exc)


def update_model_quota_config(
    model_name: str,
    *,
    rpm_limit: Optional[int] = None,
    rpd_limit: Optional[int] = None,
    tpm_limit: Optional[int] = None,
    baseline_used_offset: Optional[int] = None,
) -> Dict[str, Any]:
    """Update persistent per-model limits or today's calibration offset."""
    from core.models import AIModelDailyUsage, AIModelQuotaOverride

    clean_model = normalize_model_name(model_name)
    if not clean_model:
        raise ValueError("model_name is required.")

    default_meta = _DEFAULTS_MAP.get(clean_model, {"rpm_limit": 15, "rpd_limit": 1000, "tpm_limit": 250000})
    override, _ = AIModelQuotaOverride.objects.get_or_create(
        model_name=clean_model,
        defaults={
            "rpm_limit": default_meta["rpm_limit"],
            "rpd_limit": default_meta["rpd_limit"],
            "tpm_limit": default_meta["tpm_limit"],
        },
    )
    if rpm_limit is not None:
        override.rpm_limit = max(1, int(rpm_limit))
    if rpd_limit is not None:
        override.rpd_limit = max(1, int(rpd_limit))
    if tpm_limit is not None:
        override.tpm_limit = max(1000, int(tpm_limit))
    override.save()

    if baseline_used_offset is not None:
        quota_date, _, _ = get_pt_now_and_reset()
        row = _get_or_create_daily_row(clean_model, quota_date)
        row.baseline_used_offset = max(0, int(baseline_used_offset))
        row.save(update_fields=["baseline_used_offset"])

    return {
        "model_name": clean_model,
        "rpm_limit": override.rpm_limit,
        "rpd_limit": override.rpd_limit,
        "tpm_limit": override.tpm_limit,
    }


def reset_daily_usage_counter(model_name: Optional[str] = None) -> int:
    """Reset today's PT daily usage counters (optionally for one model)."""
    from core.models import AIModelDailyUsage

    quota_date, _, _ = get_pt_now_and_reset()
    qs = AIModelDailyUsage.objects.filter(quota_date=quota_date)
    if model_name:
        qs = qs.filter(model_name=normalize_model_name(model_name))
    updated = qs.update(
        requests_total=0,
        requests_succeeded=0,
        requests_rate_limited=0,
        requests_errored=0,
        baseline_used_offset=0,
        prompt_tokens=0,
        output_tokens=0,
        total_tokens=0,
        last_status="IDLE",
        last_error="",
        feature_counts={},
    )
    return updated


def get_ai_quota_snapshot() -> Dict[str, Any]:
    """Build complete AI Quota Meter payload for Super Admin UI (0 Gemini API cost)."""
    from core.models import AIModelDailyUsage, AIModelQuotaOverride

    configured, primary_model, chain = _get_configured_chain()
    quota_date, pt_now_iso, daily_reset_sec = get_pt_now_and_reset()
    now_epoch = time.time()
    runtime = _get_runtime_state()

    usage_by_model: Dict[str, AIModelDailyUsage] = {}
    overrides_by_model: Dict[str, AIModelQuotaOverride] = {}
    try:
        for row in AIModelDailyUsage.objects.filter(quota_date=quota_date):
            usage_by_model[row.model_name] = row
        for ov in AIModelQuotaOverride.objects.all():
            overrides_by_model[ov.model_name] = ov
    except (OperationalError, ProgrammingError):
        pass

    # Separate Gemini models from optional `groq:` tracked rows so Gemini RPD rings stay exact
    groq_usage_by_model: Dict[str, AIModelDailyUsage] = {}
    gemini_usage_keys: List[str] = []
    for k in list(usage_by_model.keys()):
        if str(k).startswith("groq:"):
            groq_usage_by_model[str(k).removeprefix("groq:")] = usage_by_model.pop(k)
        else:
            gemini_usage_keys.append(k)

    # Combine configured priority chain + any extra Gemini models logged today
    ordered_models = list(chain)
    for m_name in gemini_usage_keys:
        if m_name not in ordered_models:
            ordered_models.append(m_name)

    # Determine which model is actively serving right now
    runtime_active = runtime.get("active_model")
    active_model = runtime_active if runtime_active in ordered_models else primary_model
    # If active_model is currently cooled down, highlight top non-cooled model in chain
    if _get_model_cooldown_remaining(active_model) > 0:
        for candidate in ordered_models:
            if _get_model_cooldown_remaining(candidate) == 0:
                active_model = candidate
                break

    models_payload: List[Dict[str, Any]] = []
    total_calls_today = 0
    total_succeeded_today = 0
    total_rate_limited_today = 0
    total_tokens_today = 0
    aggregate_rpd_limit = 0
    aggregate_rpd_used = 0
    feature_totals: Dict[str, int] = {k: 0 for k in FEATURE_LABELS}
    latest_call_dt: Optional[datetime] = None
    latest_feature = ""

    for idx, m_name in enumerate(ordered_models):
        meta = _DEFAULTS_MAP.get(m_name, {})
        ov = overrides_by_model.get(m_name)
        row = usage_by_model.get(m_name)

        rpm_limit = ov.rpm_limit if ov else int(meta.get("rpm_limit", 15))
        rpd_limit = ov.rpd_limit if ov else int(meta.get("rpd_limit", 1000))
        tpm_limit = ov.tpm_limit if ov else int(meta.get("tpm_limit", 250000))

        rpm_used, rpm_reset_sec = _get_rpm_window_stats(m_name, now_epoch)
        rpm_remaining = max(0, rpm_limit - rpm_used)
        rpm_remaining_pct = round((rpm_remaining / rpm_limit) * 100.0, 1) if rpm_limit > 0 else 0.0

        req_total = row.requests_total if row else 0
        req_ok = row.requests_succeeded if row else 0
        req_429 = row.requests_rate_limited if row else 0
        req_err = row.requests_errored if row else 0
        offset = row.baseline_used_offset if row else 0
        rpd_used = req_total + offset
        rpd_remaining = max(0, rpd_limit - rpd_used)
        rpd_remaining_pct = round((rpd_remaining / rpd_limit) * 100.0, 1) if rpd_limit > 0 else 0.0

        p_tok = row.prompt_tokens if row else 0
        o_tok = row.output_tokens if row else 0
        t_tok = row.total_tokens if row else 0

        cooldown_sec = _get_model_cooldown_remaining(m_name)
        is_active_now = (m_name == active_model) and configured

        if not configured:
            status_tag = "UNCONFIGURED"
        elif cooldown_sec > 0:
            status_tag = "COOLDOWN"
        elif rpd_remaining == 0:
            status_tag = "EXHAUSTED"
        elif is_active_now:
            status_tag = "ACTIVE"
        elif req_429 > 0 and row and row.last_status == "RATE_LIMITED":
            status_tag = "RATE_LIMITED"
        else:
            status_tag = "STANDBY"

        if row and row.feature_counts:
            for fk, fv in row.feature_counts.items():
                feature_totals[fk] = feature_totals.get(fk, 0) + int(fv or 0)

        if row and row.last_called_at:
            if latest_call_dt is None or row.last_called_at > latest_call_dt:
                latest_call_dt = row.last_called_at
                latest_feature = row.last_feature

        total_calls_today += rpd_used
        total_succeeded_today += req_ok
        total_rate_limited_today += req_429
        total_tokens_today += t_tok
        aggregate_rpd_limit += rpd_limit
        aggregate_rpd_used += rpd_used

        models_payload.append(
            {
                "model_name": m_name,
                "display_name": meta.get("display_name") or m_name,
                "priority_rank": idx + 1,
                "tier_label": "Primary" if m_name == primary_model else meta.get("tier_label", "Fallback"),
                "is_primary_configured": m_name == primary_model,
                "is_active_now": is_active_now,
                "status": status_tag,
                "cooldown_remaining_sec": cooldown_sec,
                "rpm_used": rpm_used,
                "rpm_limit": rpm_limit,
                "rpm_remaining": rpm_remaining,
                "rpm_remaining_pct": rpm_remaining_pct,
                "rpm_reset_in_seconds": rpm_reset_sec,
                "rpd_used": rpd_used,
                "tracked_calls_today": req_total,
                "baseline_used_offset": offset,
                "rpd_limit": rpd_limit,
                "rpd_remaining": rpd_remaining,
                "rpd_remaining_pct": rpd_remaining_pct,
                "tpm_limit": tpm_limit,
                "requests_succeeded": req_ok,
                "requests_rate_limited": req_429,
                "requests_errored": req_err,
                "prompt_tokens": p_tok,
                "output_tokens": o_tok,
                "total_tokens": t_tok,
                "last_called_at": row.last_called_at.isoformat() if (row and row.last_called_at) else None,
                "last_feature": row.last_feature if row else "",
                "last_error": row.last_error if row else "",
            }
        )

    active_entry = next((m for m in models_payload if m["model_name"] == active_model), models_payload[0] if models_payload else None)
    aggregate_rpd_remaining = max(0, aggregate_rpd_limit - aggregate_rpd_used)
    aggregate_remaining_pct = round((aggregate_rpd_remaining / aggregate_rpd_limit) * 100.0, 1) if aggregate_rpd_limit > 0 else 0.0

    any_cooldown = any(m["cooldown_remaining_sec"] > 0 for m in models_payload)
    if not configured:
        health_status = "UNCONFIGURED"
    elif active_entry and active_entry["rpd_remaining_pct"] <= 10.0:
        health_status = "CRITICAL"
    elif active_model != primary_model or any_cooldown:
        health_status = "SWITCHED"
    else:
        health_status = "HEALTHY"

    feature_breakdown = [
        {
            "key": k,
            "label": FEATURE_LABELS.get(k, k.replace("_", " ").title()),
            "calls_today": v,
        }
        for k, v in feature_totals.items()
    ]

    # Build optional multi-model Lane-2 Groq accelerator telemetry block
    groq_configured = bool(get_groq_api_key())
    groq_chain = get_groq_model_chain()
    cached_groq_active = None
    last_groq_switch = None
    try:
        cached_groq_active = cache.get("ai_quota:groq_active_model")
        last_groq_switch = cache.get(_CACHE_GROQ_SWITCH_KEY)
    except Exception:
        pass
    if last_groq_switch is None:
        with _STATE_LOCK:
            last_groq_switch = _RUNTIME_STATE.get("last_groq_switch")

    ordered_groq_models = list(groq_chain)
    for gm in groq_usage_by_model:
        if gm not in ordered_groq_models:
            ordered_groq_models.append(gm)

    active_groq_model = cached_groq_active if cached_groq_active in ordered_groq_models else (ordered_groq_models[0] if ordered_groq_models else "openai/gpt-oss-120b")
    if _get_model_cooldown_remaining(f"groq:{active_groq_model}") > 0:
        for gc_candidate in ordered_groq_models:
            if _get_model_cooldown_remaining(f"groq:{gc_candidate}") == 0:
                active_groq_model = gc_candidate
                break

    groq_models_payload: List[Dict[str, Any]] = []
    agg_groq_rpd_limit = 0
    agg_groq_rpd_used = 0
    agg_groq_tpd_limit = 0
    agg_groq_tpd_used = 0
    groq_ok_today = 0
    groq_429_today = 0
    groq_latest_dt: Optional[datetime] = None

    for g_idx, gm_name in enumerate(ordered_groq_models):
        g_meta = GROQ_MODEL_DEFAULTS.get(
            gm_name,
            {"display_name": gm_name, "rpm_limit": 10, "rpd_limit": 100, "tpm_limit": 8000, "tpd_limit": 200000},
        )
        g_row = groq_usage_by_model.get(gm_name)
        g_rpm_lim = int(g_meta["rpm_limit"])
        g_rpd_lim = int(g_meta["rpd_limit"])
        g_tpm_lim = int(g_meta["tpm_limit"])
        g_tpd_lim = int(g_meta["tpd_limit"])

        g_rpm_used, g_rpm_reset = _get_rpm_window_stats(f"groq:{gm_name}", now_epoch)
        g_tpm_used, g_tpm_reset = _get_tpm_window_stats(f"groq:{gm_name}", now_epoch)
        g_rpm_rem = max(0, g_rpm_lim - g_rpm_used)
        g_tpm_rem = max(0, g_tpm_lim - g_tpm_used)
        g_rpm_pct = round((g_rpm_rem / g_rpm_lim) * 100.0, 1) if g_rpm_lim > 0 else 0.0
        g_tpm_pct = round((g_tpm_rem / g_tpm_lim) * 100.0, 1) if g_tpm_lim > 0 else 0.0

        g_rpd_used = int(g_row.requests_total + g_row.baseline_used_offset) if g_row else 0
        g_rpd_rem = max(0, g_rpd_lim - g_rpd_used)
        g_rpd_pct = round((g_rpd_rem / g_rpd_lim) * 100.0, 1) if g_rpd_lim > 0 else 0.0

        g_tok_used = int(g_row.total_tokens) if g_row else 0
        g_tpd_rem = max(0, g_tpd_lim - g_tok_used)
        g_tpd_pct = round((g_tpd_rem / g_tpd_lim) * 100.0, 1) if g_tpd_lim > 0 else 0.0
        g_cd_sec = _get_model_cooldown_remaining(f"groq:{gm_name}")

        if not groq_configured:
            g_status = "UNCONFIGURED"
        elif g_rpd_rem == 0 or g_tpd_rem == 0 or g_cd_sec > 300:
            g_status = "EXHAUSTED"
        elif g_cd_sec > 0:
            g_status = "COOLDOWN"
        elif gm_name == active_groq_model:
            g_status = "ACTIVE"
        elif g_row and g_row.last_status == "RATE_LIMITED":
            g_status = "RATE_LIMITED"
        else:
            g_status = "STANDBY"

        agg_groq_rpd_limit += g_rpd_lim
        agg_groq_rpd_used += g_rpd_used
        agg_groq_tpd_limit += g_tpd_lim
        agg_groq_tpd_used += g_tok_used
        if g_row:
            groq_ok_today += int(g_row.requests_succeeded or 0)
            groq_429_today += int(g_row.requests_rate_limited or 0)
            if g_row.last_called_at and (groq_latest_dt is None or g_row.last_called_at > groq_latest_dt):
                groq_latest_dt = g_row.last_called_at

        groq_models_payload.append(
            {
                "model_name": gm_name,
                "display_name": g_meta["display_name"],
                "priority_rank": g_idx + 1,
                "is_active_now": (gm_name == active_groq_model) and groq_configured,
                "status": g_status,
                "cooldown_remaining_sec": g_cd_sec,
                "rpm_used": g_rpm_used,
                "rpm_limit": g_rpm_lim,
                "rpm_remaining_pct": g_rpm_pct,
                "rpm_reset_in_seconds": g_rpm_reset,
                "tpm_used": g_tpm_used,
                "tpm_limit": g_tpm_lim,
                "tpm_remaining_pct": g_tpm_pct,
                "tpm_reset_in_seconds": g_tpm_reset,
                "rpd_used": g_rpd_used,
                "rpd_limit": g_rpd_lim,
                "rpd_remaining": g_rpd_rem,
                "rpd_remaining_pct": g_rpd_pct,
                "total_tokens": g_tok_used,
                "tpd_limit": g_tpd_lim,
                "tpd_remaining": g_tpd_rem,
                "tpd_remaining_pct": g_tpd_pct,
                "last_called_at": g_row.last_called_at.isoformat() if (g_row and g_row.last_called_at) else None,
                "last_error": g_row.last_error if g_row else "",
            }
        )

    active_groq_entry = next(
        (gm for gm in groq_models_payload if gm["model_name"] == active_groq_model),
        groq_models_payload[0] if groq_models_payload else None,
    )
    agg_groq_rpd_rem = max(0, agg_groq_rpd_limit - agg_groq_rpd_used)
    agg_groq_tpd_rem = max(0, agg_groq_tpd_limit - agg_groq_tpd_used)
    agg_groq_rpd_pct = round((agg_groq_rpd_rem / agg_groq_rpd_limit) * 100.0, 1) if agg_groq_rpd_limit > 0 else 0.0
    agg_groq_tpd_pct = round((agg_groq_tpd_rem / agg_groq_tpd_limit) * 100.0, 1) if agg_groq_tpd_limit > 0 else 0.0

    if not groq_configured:
        groq_status = "UNCONFIGURED"
    elif agg_groq_tpd_rem == 0 or agg_groq_rpd_rem == 0 or all(m["status"] == "EXHAUSTED" for m in groq_models_payload):
        groq_status = "EXHAUSTED"
    elif active_groq_entry and active_groq_entry["cooldown_remaining_sec"] > 0:
        groq_status = "COOLDOWN"
    elif any(m["cooldown_remaining_sec"] > 0 for m in groq_models_payload) or last_groq_switch:
        groq_status = "SWITCHED" if last_groq_switch else "ACTIVE"
    else:
        groq_status = "ACTIVE"

    return {
        "configured": configured,
        "health_status": health_status,
        "configured_primary_model": primary_model,
        "active_model": active_model,
        "active_model_display": active_entry["display_name"] if active_entry else active_model,
        "last_switch": runtime.get("last_switch"),
        "quota_date_pt": quota_date.isoformat(),
        "pt_now": pt_now_iso,
        "daily_reset_in_seconds": daily_reset_sec,
        "summary": {
            "active_rpm_used": active_entry["rpm_used"] if active_entry else 0,
            "active_rpm_limit": active_entry["rpm_limit"] if active_entry else 15,
            "active_rpm_remaining_pct": active_entry["rpm_remaining_pct"] if active_entry else 100.0,
            "active_rpm_reset_in_seconds": active_entry["rpm_reset_in_seconds"] if active_entry else 0,
            "active_rpd_used": active_entry["rpd_used"] if active_entry else 0,
            "active_rpd_limit": active_entry["rpd_limit"] if active_entry else 1000,
            "active_rpd_remaining": active_entry["rpd_remaining"] if active_entry else 1000,
            "active_rpd_remaining_pct": active_entry["rpd_remaining_pct"] if active_entry else 100.0,
            "aggregate_rpd_used": aggregate_rpd_used,
            "aggregate_rpd_limit": aggregate_rpd_limit,
            "aggregate_rpd_remaining": aggregate_rpd_remaining,
            "aggregate_remaining_pct": aggregate_remaining_pct,
            "total_calls_today": total_calls_today,
            "total_succeeded_today": total_succeeded_today,
            "total_rate_limited_today": total_rate_limited_today,
            "total_tokens_today": total_tokens_today,
            "last_call_at": latest_call_dt.isoformat() if latest_call_dt else None,
            "last_feature": latest_feature,
        },
        "models": models_payload,
        "feature_breakdown": feature_breakdown,
        "groq": {
            "configured": groq_configured,
            "status": groq_status,
            "active_model": active_groq_model,
            "active_model_display": active_groq_entry["display_name"] if active_groq_entry else active_groq_model,
            "fallback_mode": "groq_parallel" if groq_configured else "dual_gemini",
            "last_switch": last_groq_switch,
            "calls_today": agg_groq_rpd_used,
            "requests_succeeded": groq_ok_today,
            "requests_rate_limited": groq_429_today,
            "rpm_used": active_groq_entry["rpm_used"] if active_groq_entry else 0,
            "rpm_limit": active_groq_entry["rpm_limit"] if active_groq_entry else 10,
            "tpm_used": active_groq_entry["tpm_used"] if active_groq_entry else 0,
            "tpm_limit": active_groq_entry["tpm_limit"] if active_groq_entry else 8000,
            "rpd_limit": agg_groq_rpd_limit,
            "rpd_remaining": agg_groq_rpd_rem,
            "rpd_remaining_pct": agg_groq_rpd_pct,
            "tpd_limit": agg_groq_tpd_limit,
            "tpd_remaining": agg_groq_tpd_rem,
            "total_tokens_today": agg_groq_tpd_used,
            "tpd_remaining_pct": agg_groq_tpd_pct,
            "cooldown_remaining_sec": active_groq_entry["cooldown_remaining_sec"] if active_groq_entry else 0,
            "last_called_at": groq_latest_dt.isoformat() if groq_latest_dt else None,
            "last_error": active_groq_entry["last_error"] if active_groq_entry else "",
            "models": groq_models_payload,
        },
        "tracking_note": (
            "Tracks live Gemini requests routed through this backend (paper generation, diagram vision, PYQ, ingestion). "
            "Daily RPD resets at midnight Pacific Time. Calls made externally (Google AI Studio / GitHub Worker) can be added via Calibrate."
        ),
    }
