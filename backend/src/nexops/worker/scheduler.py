"""Periodic jobs on a background thread inside the API process (IN_PROCESS_SCHEDULER=true).

Hosts such as the Render free plan run one web process and no Celery beat. This thread runs the
same two jobs as the beat schedule in ``celery_app`` (SLA risk scoring every 5 minutes, approval
expiry every 10 minutes), by calling the task functions directly. Both jobs are idempotent.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import structlog

log = structlog.get_logger(__name__)

_stop = threading.Event()
_thread: threading.Thread | None = None


def _jobs() -> list[tuple[str, float, Callable[[], object]]]:
    from nexops.worker import tasks

    return [
        ("score_sla", 300.0, tasks.score_sla),
        ("expire_approvals", 600.0, tasks.expire_approvals),
    ]


def _loop(first_delay: float) -> None:
    jobs = _jobs()
    due = {name: time.monotonic() + first_delay for name, _, _ in jobs}
    while not _stop.wait(5.0):
        now = time.monotonic()
        for name, every, fn in jobs:
            if now < due[name]:
                continue
            due[name] = now + every
            try:
                result = fn()
                log.info("scheduled_job_done", job=name, result=result)
            except Exception:  # one failed run must not stop the scheduler
                log.exception("scheduled_job_failed", job=name)


def start(first_delay: float = 60.0) -> None:
    """Start the scheduler thread once (later calls do nothing)."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(
        target=_loop, args=(first_delay,), name="nexops-scheduler", daemon=True
    )
    _thread.start()
    log.info("scheduler_started")


def stop() -> None:
    global _thread
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=10)
    _thread = None
