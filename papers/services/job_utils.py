"""
Shared lifecycle utilities for long-running background DB-backed jobs.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from django.db import close_old_connections
from django.utils import timezone

from papers.models import GenerationJobStatus


class JobCancelledError(Exception):
    """Raised cleanly inside a background worker when a user cancels an active job."""


def is_job_cancelled(model_cls: Any, job_id: str) -> bool:
    """Return True if the job row has been marked CANCELLED."""
    return model_cls.objects.filter(
        pk=job_id,
        status=GenerationJobStatus.CANCELLED,
    ).exists()


def sleep_with_cancel(
    seconds: float,
    should_cancel: Optional[Callable[[], bool]] = None,
    *,
    slice_sec: float = 0.5,
) -> None:
    """Sleep up to `seconds`, checking `should_cancel()` frequently so cancels return immediately."""
    if seconds <= 0:
        if should_cancel and should_cancel():
            raise JobCancelledError("Cancelled by user.")
        return
    deadline = time.monotonic() + float(seconds)
    while True:
        if should_cancel and should_cancel():
            raise JobCancelledError("Cancelled by user.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(slice_sec, remaining))


def start_job_heartbeat(
    model_cls: Any,
    job_id: str,
    *,
    interval_sec: float = 45.0,
    thread_prefix: str = "JobHB",
) -> threading.Event:
    """
    Spawn a daemon heartbeat that touches `updated_at` every `interval_sec` while
    the job stays RUNNING so slow multi-model AI calls never trip stale checks.
    Call `.set()` on the returned Event in a `finally` block to stop cleanly.
    """
    stop_event = threading.Event()

    def _beat() -> None:
        try:
            while not stop_event.wait(interval_sec):
                try:
                    close_old_connections()
                    model_cls.objects.filter(
                        pk=job_id,
                        status=GenerationJobStatus.RUNNING,
                    ).update(updated_at=timezone.now())
                except Exception:
                    pass
        finally:
            close_old_connections()

    thread = threading.Thread(
        target=_beat,
        daemon=True,
        name=f"{thread_prefix}-{str(job_id)[:8]}",
    )
    thread.start()
    return stop_event
