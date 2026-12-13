"""One bounded internal batch: generation, structural gate, advisory review.

No cron, automatic retries, revision loop or publication side effects.
All provider calls are made after their durable reservation commits and
without an open database transaction. Every result is checked against the
current integrated input again before storage.
"""
from datetime import UTC, datetime
import time

import httpx
from uuid import UUID

from sqlalchemy import select, text

from app.models.editorial import EditorialAssessment, EditorialGeneration
from app.services.editorial_analysis import (
    EditorialDraft, EditorialInput, MIN_INDEPENDENT_MEDIA, MIN_ORIGINAL_REPORTS,
    _digest, candidate_ids, cited_media_counts, evaluate_draft, load_editorial_input,
)
from app.services.editorial_budget import (
    DAILY_CALL_LIMIT, MAX_CALLS_PER_RUN, MIN_REQUEST_INTERVAL_SECONDS,
    calls_reserved_today, finish_call, next_reservation_at, reserve_call,
)
from app.services.editorial_review import REVIEW_VERSION, assess_shadow
from app.services.editorial_retrieval import candidate_signal_score
from app.services.editorial_shadow import generate_shadow, select_prompt_input
from app.services.editorial_storage import (
    generation_is_current, input_digest, save_assessment, save_generation,
)

GENERATION_VERSION = "2"
PREFLIGHT_SECONDS = 15


def _prioritize_candidates(session_factory, service, ids):
    """Bounded, unpaid ranking. Unknown or signal-poor stories stay eligible.

    Use a short separate transaction per candidate; normal processing reloads
    the current snapshot before reservation and checks it after the provider.
    """
    deadline = time.monotonic() + PREFLIGHT_SECONDS
    scores = {}
    for story_id in ids:
        if time.monotonic() >= deadline:
            break
        try:
            with session_factory() as db:
                db.execute(text("SET LOCAL statement_timeout = '2s'"))
                source = load_editorial_input(db, story_id=story_id, service=service)
                if source is not None:
                    scores[story_id] = candidate_signal_score(source)
        except Exception:
            # Ranking is best-effort; normal candidate checks still handle
            # unavailable data and report errors. No publication decision here.
            continue
    ranked = sorted(ids, key=lambda sid: scores.get(sid, (0, 0, 0)), reverse=True)
    return ranked, scores



def _read_current(db, story_id, service):
    db.execute(text("SET LOCAL statement_timeout = '20s'"))
    return load_editorial_input(db, story_id=story_id, service=service)


def _latest_generation(db, current):
    return db.scalar(select(EditorialGeneration).where(
        EditorialGeneration.story_id == UUID(current.story_id),
        EditorialGeneration.input_digest == input_digest(current),
        EditorialGeneration.deleted_at.is_(None),
    ).order_by(EditorialGeneration.created_at.desc(), EditorialGeneration.id.desc()).limit(1))


def _review_exists(db, row):
    return db.scalar(select(EditorialAssessment.id).where(
        EditorialAssessment.generation_id == row.id,
        EditorialAssessment.review_digest == row.draft_digest,
        EditorialAssessment.reviewer_version == REVIEW_VERSION,
        EditorialAssessment.deleted_at.is_(None),
    ).limit(1)) is not None


def _identity(stage, story_id, digest, model, version):
    return _digest([stage, str(story_id), digest, model, version])


def run_batch(
    session_factory, service, *, execute=False, max_calls=2, scan_limit=8,
    api_key="", model="", base_url="https://api.openai.com/v1",
    clock=None, sleep=time.sleep, automatic_only=False,
) -> dict:
    if not 1 <= max_calls <= MAX_CALLS_PER_RUN or not 1 <= scan_limit <= 20:
        raise ValueError("editorial batch bounds exceeded")
    if execute and (not api_key or not model):
        raise ValueError("editorial provider configuration missing")
    # The automatic pilot has a stricter release threshold. Do not spend
    # limited calls on inputs that cannot possibly qualify for it. Manual
    # diagnostic batches retain the general editorial minimum.
    from app.services.editorial_publication import AUTO_MIN_MEDIA, AUTO_MIN_REPORTS, AUTO_MIN_PERSPECTIVES
    min_media = AUTO_MIN_MEDIA if automatic_only else MIN_INDEPENDENT_MEDIA
    min_reports = AUTO_MIN_REPORTS if automatic_only else MIN_ORIGINAL_REPORTS
    events = []
    used = 0
    now = clock or (lambda: datetime.now(UTC))
    with session_factory() as db:
        db.execute(text("SET LOCAL statement_timeout = '20s'"))
        ids = candidate_ids(db, limit=scan_limit)
        before = calls_reserved_today(db, now=now())
    if execute and before >= DAILY_CALL_LIMIT:
        ids = []
    ids, priority_scores = _prioritize_candidates(session_factory, service, ids)

    def event(story_id, status, **extra):
        events.append({"story_id": str(story_id), "status": status, **extra})

    def reserve(story_id, stage, digest, version, generation_id=None):
        nonlocal used
        if used >= max_calls:
            return None, "run_budget_exhausted"
        # At most one bounded wait for the next reservation window. Never
        # wait with a transaction/advisory lock held and never retry a paid
        # provider request. Concurrent invocations share the same ledger.
        for attempt in range(2):
            with session_factory.begin() as db:
                db.execute(text("SET LOCAL statement_timeout = '10s'"))
                result = reserve_call(
                    db, story_id=story_id, stage=stage,
                    key_digest=_identity(stage, story_id, digest, model, version),
                    model=model, now=now(), generation_id=generation_id,
                )
                allowed_at = next_reservation_at(db) if result[1] == "rate_window" else None
            if result[0] is not None:
                used += 1
                return result
            if attempt == 0 and allowed_at is not None:
                delay = (allowed_at - now()).total_seconds()
                if 0 < delay <= MIN_REQUEST_INTERVAL_SECONDS:
                    sleep(delay + 0.05)
                    continue
            return result
        return result

    def error_code(exc):
        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTP_{exc.response.status_code}"
        return type(exc).__name__[:100]

    def provider_failure(exc):
        return isinstance(exc, (httpx.HTTPStatusError, httpx.RequestError))

    def complete_failure(attempt_id, exc, usage):
        with session_factory.begin() as db:
            db.execute(text("SET LOCAL statement_timeout = '10s'"))
            finish_call(db, attempt_id, status="failed", now=now(),
                        error_code=error_code(exc), usage=usage)

    for story_id in ids:
        if execute and used >= max_calls:
            break
        try:
            with session_factory() as db:
                current = _read_current(db, story_id, service)
                row = _latest_generation(db, current) if current is not None else None
            if current is None:
                event(story_id, "no_current_input")
                continue
            if row is None:
                selected = select_prompt_input(current)
                media, reports = cited_media_counts(selected, {c.claim_id for c in selected.claims})
                if media < min_media or reports < min_reports:
                    event(story_id, "insufficient_bounded_input", media=media, reports=reports)
                    continue
                if not execute:
                    event(story_id, "generation_candidate", media=media, reports=reports,
                          position_signals=list(priority_scores.get(story_id, (0, 0, 0))))
                    continue
                digest = input_digest(current)
                attempt_id, reason = reserve(story_id, "generate", digest, GENERATION_VERSION)
                if attempt_id is None:
                    event(story_id, reason, stage="generate")
                    if reason in {"daily_budget_exhausted", "rate_window", "budget_busy"}:
                        break
                    continue
                usage = {}
                try:
                    selected, draft, usage = generate_shadow(
                        current, api_key=api_key, model=model, base_url=base_url,
                    )
                    with session_factory.begin() as db:
                        fresh = _read_current(db, story_id, service)
                        if fresh is None or input_digest(fresh) != digest:
                            finish_call(db, attempt_id, status="stale", now=now(), usage=usage)
                            event(story_id, "generation_stale")
                            continue
                        row = save_generation(
                            db, current=fresh, selected=selected, draft=draft,
                            provider="openai-responses", model=model, usage=usage,
                        )
                        finish_call(db, attempt_id, status="succeeded", now=now(),
                                    usage=usage, generation_id=row.id)
                        event(story_id, "generation_saved", generation_id=str(row.id),
                              reasons=row.decision["reasons"])
                    current = fresh
                except Exception as exc:
                    complete_failure(attempt_id, exc, usage)
                    event(story_id, "generation_failed", error=error_code(exc))
                    if provider_failure(exc):
                        event(story_id, "batch_stopped_on_provider_failure")
                        break
                    continue

            if not generation_is_current(row, current):
                event(story_id, "generation_not_current")
                continue
            selected = EditorialInput.model_validate(row.selected_input)
            draft = EditorialDraft.model_validate(row.draft)
            if evaluate_draft(selected, draft).reasons != ["semantic_review_required"]:
                event(story_id, "structural_gate_rejected", generation_id=str(row.id))
                continue
            if automatic_only and (
                row.decision["independent_media"] < AUTO_MIN_MEDIA
                or row.decision["original_reports"] < AUTO_MIN_REPORTS
                or row.decision["distinct_perspective_candidates"] < AUTO_MIN_PERSPECTIVES
            ):
                event(story_id, "below_automatic_release_minimum", generation_id=str(row.id))
                continue
            with session_factory() as db:
                if _review_exists(db, row):
                    event(story_id, "already_reviewed", generation_id=str(row.id))
                    continue
            if not execute:
                event(story_id, "review_candidate", generation_id=str(row.id))
                continue

            generation_id = row.id
            attempt_id, reason = reserve(story_id, "review", row.draft_digest,
                                         REVIEW_VERSION, generation_id)
            if attempt_id is None:
                event(story_id, reason, stage="review")
                if reason in {"daily_budget_exhausted", "rate_window", "budget_busy"}:
                    break
                continue
            usage = {}
            try:
                report, usage = assess_shadow(
                    selected, draft, api_key=api_key, model=model, base_url=base_url,
                )
                with session_factory.begin() as db:
                    fresh = _read_current(db, story_id, service)
                    stored = db.get(EditorialGeneration, generation_id)
                    if stored is None or not generation_is_current(stored, fresh):
                        finish_call(db, attempt_id, status="stale", now=now(), usage=usage)
                        event(story_id, "review_stale")
                        continue
                    assessment = save_assessment(
                        db, row=stored, current=fresh, report=report, model=model, usage=usage,
                    )
                    finish_call(db, attempt_id, status="succeeded", now=now(), usage=usage)
                    event(story_id, "review_saved", generation_id=str(generation_id),
                          advisory_passed=assessment.passed)
            except Exception as exc:
                complete_failure(attempt_id, exc, usage)
                event(story_id, "review_failed", error=error_code(exc))
                if provider_failure(exc):
                    event(story_id, "batch_stopped_on_provider_failure")
                    break
        except Exception as exc:
            event(story_id, "candidate_failed", error=type(exc).__name__)

    with session_factory() as db:
        after = calls_reserved_today(db, now=now())
    return {
        "mode": "execute" if execute else "dry-run", "publication_enabled": False,
        "max_calls_per_run": max_calls, "daily_call_limit": DAILY_CALL_LIMIT,
        "min_request_interval_seconds": MIN_REQUEST_INTERVAL_SECONDS,
        "reserved_by_run": used, "daily_reserved_before": before,
        "daily_reserved_after": after, "events": events,
    }
