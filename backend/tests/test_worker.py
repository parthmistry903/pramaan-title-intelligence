"""Worker: tasks run, and a task that keeps failing ends in the dead-letter list after its retries, a score included
(NFR-3)."""

import json

from app.db import redis_client
from app.worker import DEAD_LETTER_KEY, celery_app, ping, score_parcel

attempts = []


@celery_app.task
def always_fails() -> None:
    attempts.append(1)
    raise ValueError("boom")


def test_ping_task_answers_pong():
    assert ping.apply().get() == "pong"


def test_final_failure_lands_in_dead_letter_list_once():
    result = always_fails.apply()  # runs in-process: retries happen at once, without the backoff wait
    assert result.failed()
    assert len(attempts) == 4  # the first try plus 3 retries
    entries = [json.loads(raw) for raw in redis_client.lrange(DEAD_LETTER_KEY, 0, -1)]
    assert len(entries) == 1
    assert entries[0]["task"].endswith("always_fails") and entries[0]["error"] == "ValueError('boom')"


def test_a_score_for_a_missing_parcel_retries_then_lands_in_the_dead_letter_list():
    result = score_parcel.apply(args=[2**31 - 1])
    assert result.failed() and isinstance(result.result, LookupError)
    [entry] = [json.loads(raw) for raw in redis_client.lrange(DEAD_LETTER_KEY, 0, -1)]
    assert entry["task"] == "app.worker.score_parcel" and entry["args"] == [2**31 - 1]
