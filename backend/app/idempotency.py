"""Idempotency-Key: a replayed write gets its first response back and changes nothing (NFR-4, ARCHITECTURE §11)."""

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import IdempotencyKey


def claim(db: Session, key: str, user_id: int, request_hash: str) -> dict | None:
    """Reserve `key` for this request (None: go ahead), or return the response its first use got.

    The primary key makes this safe under concurrency: a twin request's insert waits until the first one's transaction
    ends, then finds the saved response. The same key with another body, or from another user, is a 409.
    """
    reserve = insert(IdempotencyKey).values(key=key, user_id=user_id, request_hash=request_hash)
    if db.scalar(reserve.on_conflict_do_nothing().returning(IdempotencyKey.key)):
        return None
    first = db.get(IdempotencyKey, key)
    if (first.user_id, first.request_hash) != (user_id, request_hash):
        raise HTTPException(409, "This Idempotency-Key was already used for a different request")
    return first.response


def remember(db: Session, key: str, response: dict) -> None:
    """Keep the response with its key; the caller commits both with the write they answer."""
    db.get(IdempotencyKey, key).response = response
