"""Fail-closed, shared daily call budget for the editorial batch CLI.

Reserve before any external request and commit before sending it. A crashed
process or provider error still consumes its reservation. No automatic retry.
This ledger applies to the bounded batch path, not legacy manual audit CLIs.
"""
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.editorial import EditorialAttempt

DAILY_CALL_LIMIT = 6
MAX_CALLS_PER_RUN = 4
# Keep the batch below the existing project RPM/TPM limits. This is a
# cross-process reservation interval, not a global account rate guarantee.
MIN_REQUEST_INTERVAL_SECONDS = 61
# Fixed PostgreSQL transaction-level lock shared by all batch invocations.
BUDGET_LOCK = 0x465343454449


def day_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def calls_reserved_today(db: Session, *, now: datetime) -> int:
    start, end = day_bounds(now)
    return int(db.scalar(select(func.count()).select_from(EditorialAttempt).where(
        EditorialAttempt.created_at >= start, EditorialAttempt.created_at < end,
    )) or 0)


def next_reservation_at(db: Session) -> datetime | None:
    last = db.scalar(select(func.max(EditorialAttempt.created_at)))
    return last + timedelta(seconds=MIN_REQUEST_INTERVAL_SECONDS) if last else None


def reserve_call(
    db: Session, *, story_id: UUID, stage: str, key_digest: str,
    model: str, now: datetime, generation_id: UUID | None = None,
) -> tuple[UUID | None, str]:
    if stage not in {"generate", "review"} or not model.strip():
        raise ValueError("invalid editorial call reservation")
    if len(key_digest) != 64:
        raise ValueError("invalid editorial call identity")
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK}):
        return None, "budget_busy"
    if db.scalar(select(EditorialAttempt.id).where(EditorialAttempt.key_digest == key_digest)):
        return None, "already_attempted"
    if calls_reserved_today(db, now=now) >= DAILY_CALL_LIMIT:
        return None, "daily_budget_exhausted"
    if stage == "generate":
        start, end = day_bounds(now)
        if db.scalar(select(EditorialAttempt.id).where(
            EditorialAttempt.story_id == story_id, EditorialAttempt.stage == "generate",
            EditorialAttempt.created_at >= start, EditorialAttempt.created_at < end,
        ).limit(1)):
            return None, "story_generation_cooldown"
    allowed_at = next_reservation_at(db)
    if allowed_at is not None and now < allowed_at:
        return None, "rate_window"
    row = EditorialAttempt(
        story_id=story_id, generation_id=generation_id, key_digest=key_digest,
        stage=stage, status="reserved", model=model, usage={}, created_at=now,
    )
    db.add(row)
    db.flush()
    return row.id, "reserved"


def finish_call(db: Session, attempt_id: UUID, *, status: str, now: datetime,
                usage: dict | None = None, generation_id: UUID | None = None,
                error_code: str | None = None) -> None:
    if status not in {"succeeded", "failed", "stale"}:
        raise ValueError("invalid editorial completion status")
    row = db.get(EditorialAttempt, attempt_id)
    if row is None or row.status != "reserved":
        raise ValueError("editorial call is not reserved")
    row.status = status
    row.finished_at = now
    row.usage = usage or {}
    row.error_code = error_code
    if generation_id is not None:
        row.generation_id = generation_id
