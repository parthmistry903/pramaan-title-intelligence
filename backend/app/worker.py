"""Celery app for slow work: every task retries with backoff, then lands in a dead-letter list (NFR-3)."""

import json
from datetime import UTC, datetime

from celery import Celery, Task

from app.config import REDIS_URL
from app.db import redis_client

DEAD_LETTER_KEY = "dead_letter"  # a Redis list; the admin page reads it (P6)


class RetryingTask(Task):
    """Default for every task: up to 3 retries with exponential backoff, then the dead-letter list."""

    autoretry_for = (Exception,)
    max_retries = 3
    retry_backoff = 2  # waits up to 2, 4, then 8 seconds (random jitter spreads retries out)
    retry_backoff_max = 60

    def on_failure(self, exc, task_id, args, kwargs, einfo) -> None:
        # Celery calls this once, after the final attempt has failed (retries call on_retry instead)
        entry = {"task": self.name, "task_id": task_id, "args": args, "kwargs": kwargs, "error": repr(exc)}
        entry["failed_at"] = datetime.now(UTC).isoformat()
        redis_client.lpush(DEAD_LETTER_KEY, json.dumps(entry, default=str))


celery_app = Celery("pramaan", broker=REDIS_URL, backend=REDIS_URL, task_cls=RetryingTask)
celery_app.conf.broker_connection_retry_on_startup = True  # wait for Redis at boot instead of crashing


@celery_app.task
def ping() -> str:
    """Proves the worker runs tasks; the tests and the worker healthcheck use it."""
    return "pong"
