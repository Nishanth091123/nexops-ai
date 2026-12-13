"""Celery application (ADR 0007). Run with: celery -A nexops.worker.celery_app worker -l info

With ``JOBS_EAGER=true`` tasks run inline in the calling process (tests, single-process demos).
Tasks are idempotent and keep their status in Postgres, so a retried task is safe.
"""

from __future__ import annotations

from celery import Celery

from nexops.core.config import get_settings
from nexops.db import models  # noqa: F401  (register every table before tasks use them)


def make_celery() -> Celery:
    settings = get_settings()
    app = Celery("nexops", broker=settings.redis_url, include=["nexops.worker.tasks"])
    app.conf.update(
        task_always_eager=settings.jobs_eager,
        task_eager_propagates=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_ignore_result=True,
        broker_connection_retry_on_startup=True,
        task_default_queue="nexops",
        # Periodic jobs, run by `celery ... beat` (docker compose "beat" service, `make beat`).
        beat_schedule={
            "score-sla-risk": {"task": "ml.score_sla", "schedule": 300.0},
            "expire-approvals": {"task": "automation.expire_approvals", "schedule": 600.0},
        },
    )
    return app


celery_app = make_celery()
