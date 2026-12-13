from copy import deepcopy
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from app.models.editorial import EditorialAssessment, EditorialAttempt, EditorialGeneration
from app.models.story import Story
from app.services.editorial_batch import run_batch
from app.services.editorial_budget import (
    DAILY_CALL_LIMIT, MIN_REQUEST_INTERVAL_SECONDS, calls_reserved_today, finish_call, reserve_call,
)
from tests.conftest import TestSessionLocal
from tests.test_editorial_analysis import fixture
from tests.test_editorial_storage_review import passing_report


def test_daily_budget_counts_failed_and_abandoned_reservations(db):
    now = datetime(2026, 12, 13, 12, tzinfo=UTC)
    story = Story(language_code="de")
    db.add(story)
    db.flush()
    for i in range(DAILY_CALL_LIMIT):
        now += timedelta(seconds=MIN_REQUEST_INTERVAL_SECONDS)
        aid, reason = reserve_call(db, story_id=story.id, stage="review",
                                   key_digest=f"{i:064x}", model="test", now=now)
        assert reason == "reserved" and aid
        if i == 0:
            finish_call(db, aid, status="failed", now=now, error_code="Timeout")
    assert calls_reserved_today(db, now=now) == DAILY_CALL_LIMIT
    assert reserve_call(db, story_id=story.id, stage="review",
                        key_digest="f"*64, model="test", now=now)[1] == "daily_budget_exhausted"
    assert reserve_call(db, story_id=story.id, stage="review",
                        key_digest="0"*64, model="test", now=now)[1] == "already_attempted"
    # Retention cannot accidentally refund today's API reservations.
    db.execute(delete(Story).where(Story.id == story.id))
    assert calls_reserved_today(db, now=now) == DAILY_CALL_LIMIT
    assert calls_reserved_today(db, now=now+timedelta(days=1)) == 0


def test_generation_cooldown_even_if_input_changes(db):
    now = datetime.now(UTC)
    story = Story(language_code="de")
    db.add(story)
    db.flush()
    assert reserve_call(db, story_id=story.id, stage="generate",
                        key_digest="a"*64, model="test", now=now)[0]
    assert reserve_call(db, story_id=story.id, stage="generate",
                        key_digest="b"*64, model="test", now=now)[1] == "story_generation_cooldown"


def setup_batch(monkeypatch):
    source, draft = fixture()
    with TestSessionLocal.begin() as db:
        story = Story(language_code="mul")
        db.add(story)
        db.flush()
        source.story_id = str(story.id)
        story_id = story.id
    monkeypatch.setattr("app.services.editorial_batch.candidate_ids", lambda *a, **k: [story_id])
    monkeypatch.setattr("app.services.editorial_batch.load_editorial_input", lambda *a, **k: source)
    calls = []

    def generate(*args, **kwargs):
        calls.append("generate")
        return source, draft, {"total_tokens": 10}

    def review(*args, **kwargs):
        calls.append("review")
        return passing_report(draft), {"total_tokens": 20}

    monkeypatch.setattr("app.services.editorial_batch.generate_shadow", generate)
    monkeypatch.setattr("app.services.editorial_batch.assess_shadow", review)
    return source, draft, calls


def test_batch_dry_run_and_resumption_do_not_repeat_provider_calls(monkeypatch):
    source, draft, calls = setup_batch(monkeypatch)
    assert run_batch(TestSessionLocal, None)["events"][0]["status"] == "generation_candidate"
    assert calls == []
    clock_value = [datetime.now(UTC)]
    waits = []

    def advance(seconds):
        waits.append(seconds)
        clock_value[0] += timedelta(seconds=seconds)

    kwargs = dict(execute=True, max_calls=1, api_key="test-key", model="test",
                  clock=lambda: clock_value[0], sleep=advance)
    first = run_batch(TestSessionLocal, None, **kwargs)
    assert first["reserved_by_run"] == 1
    assert calls == ["generate"]
    second = run_batch(TestSessionLocal, None, **kwargs)
    assert second["reserved_by_run"] == 1
    assert calls == ["generate", "review"]
    assert waits and waits[0] >= MIN_REQUEST_INTERVAL_SECONDS
    third = run_batch(TestSessionLocal, None, **kwargs)
    assert third["reserved_by_run"] == 0
    assert calls == ["generate", "review"]
    with TestSessionLocal() as db:
        row = db.scalar(select(EditorialGeneration))
        assert not row.decision["eligible"]
        assert db.scalar(select(EditorialAssessment)).passed
        assert db.scalar(select(func.count()).select_from(EditorialAttempt)) == 2


def test_batch_discards_changed_source_after_paid_generation(monkeypatch):
    source, draft, calls = setup_batch(monkeypatch)
    fresh = deepcopy(source)
    fresh.generations["coverage"] = "changed"

    def generate(*args, **kwargs):
        monkeypatch.setattr("app.services.editorial_batch.load_editorial_input", lambda *a, **k: fresh)
        calls.append("generate")
        return source, draft, {"total_tokens": 10}

    monkeypatch.setattr("app.services.editorial_batch.generate_shadow", generate)
    result = run_batch(TestSessionLocal, None, execute=True, max_calls=2,
                       api_key="test-key", model="test")
    assert result["reserved_by_run"] == 1 and calls == ["generate"]
    with TestSessionLocal() as db:
        assert db.scalar(select(EditorialAttempt)).status == "stale"
        assert db.scalar(select(func.count()).select_from(EditorialGeneration)) == 0


def test_rate_window_shared_across_stories(db):
    now = datetime(2026, 12, 13, 12, tzinfo=UTC)
    first, second = Story(language_code="de"), Story(language_code="en")
    db.add_all([first, second])
    db.flush()
    assert reserve_call(db, story_id=first.id, stage="generate",
                        key_digest="a"*64, model="test", now=now)[0]
    assert reserve_call(db, story_id=second.id, stage="generate",
                        key_digest="b"*64, model="test",
                        now=now+timedelta(seconds=30))[1] == "rate_window"
    assert calls_reserved_today(db, now=now) == 1
    assert reserve_call(db, story_id=second.id, stage="generate",
                        key_digest="b"*64, model="test",
                        now=now+timedelta(seconds=MIN_REQUEST_INTERVAL_SECONDS))[0]


def test_provider_http_error_stops_batch_and_records_status(monkeypatch):
    import httpx

    source, draft, calls = setup_batch(monkeypatch)
    with TestSessionLocal.begin() as db:
        another = Story(language_code="en")
        db.add(another)
        db.flush()
        another_id = another.id
    from uuid import UUID
    first_id = UUID(source.story_id)
    other_source = deepcopy(source)
    other_source.story_id = str(another_id)
    monkeypatch.setattr("app.services.editorial_batch.candidate_ids",
                        lambda *a, **k: [first_id, another_id])
    monkeypatch.setattr("app.services.editorial_batch.load_editorial_input",
                        lambda db, *, story_id, service: source if story_id == first_id else other_source)

    def rejected(*args, **kwargs):
        calls.append("generate")
        req = httpx.Request("POST", "https://example.org/responses")
        res = httpx.Response(429, request=req)
        raise httpx.HTTPStatusError("rate limited", request=req, response=res)

    monkeypatch.setattr("app.services.editorial_batch.generate_shadow", rejected)
    result = run_batch(TestSessionLocal, None, execute=True, max_calls=4,
                       api_key="test-key", model="test")
    assert result["reserved_by_run"] == 1
    assert calls == ["generate"]
    assert result["events"][-1]["status"] == "batch_stopped_on_provider_failure"
    with TestSessionLocal() as db:
        attempt = db.scalar(select(EditorialAttempt))
        assert attempt.status == "failed" and attempt.error_code == "HTTP_429"


def test_automatic_batch_skips_inputs_below_pilot_minimum(monkeypatch):
    source, draft, calls = setup_batch(monkeypatch)
    preview = run_batch(TestSessionLocal, None, automatic_only=True)
    assert preview["events"][0]["status"] == "insufficient_bounded_input"
    result = run_batch(TestSessionLocal, None, execute=True, automatic_only=True,
                       api_key="test-key", model="test")
    assert result["reserved_by_run"] == 0 and calls == []
    # The general diagnostic path still accepts the original minimum.
    assert run_batch(TestSessionLocal, None)["events"][0]["status"] == "generation_candidate"


def test_automatic_cycle_generation_primary_and_challenge_release(monkeypatch):
    from app.models.editorial import EditorialRelease
    from app.services.editorial_analysis import Perspective
    from scripts import run_editorial_cycle as cycle
    source, draft, calls = setup_batch(monkeypatch)
    for i in range(8, 12):
        report = deepcopy(source.reports[0])
        report.article_id = f"a{i}"
        report.url = f"https://example.org/{i}"
        report.independence_key = f"family{i}"
        source.reports.append(report)
        claim = deepcopy(source.claims[0])
        claim.article_id, claim.claim_id, claim.group_id = f"a{i}", f"c{i}", f"g{i}"
        source.claims.append(claim)
        draft.summary[0].claim_ids.append(claim.claim_id)
    draft.perspectives.append(Perspective(actor="C", position="Dritte Position", claim_ids=["c8"]))
    clock = [datetime.now(UTC)]
    def advance(seconds):
        clock[0] += timedelta(seconds=seconds)
    monkeypatch.setattr("app.services.editorial_publication.recent_story", lambda *a, **k: True)
    monkeypatch.setattr("app.services.editorial_publication.load_editorial_input", lambda *a, **k: source)
    monkeypatch.setattr(cycle, "load_editorial_input", lambda *a, **k: source)
    def challenge(*args, **kwargs):
        assert kwargs["challenge"] is True
        calls.append("challenge")
        return passing_report(draft), {"total_tokens": 20}
    monkeypatch.setattr(cycle, "assess_shadow", challenge)
    result = run_batch(TestSessionLocal, None, execute=True, automatic_only=True, max_calls=2,
                       api_key="test-key", model="test", clock=lambda: clock[0], sleep=advance)
    assert result["reserved_by_run"] == 2
    advance(MIN_REQUEST_INTERVAL_SECONDS + 1)
    kwargs = dict(execute=True, api_key="test-key", model="test", base_url="https://example.org", clock=lambda: clock[0])
    used, events, failed = cycle.challenge_candidates(TestSessionLocal, None, **kwargs)
    assert used == 1 and not failed
    assert calls == ["generate", "review", "challenge"]
    with TestSessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(EditorialRelease)) == 1
        assert calls_reserved_today(db, now=clock[0]) == 3
    advance(MIN_REQUEST_INTERVAL_SECONDS + 1)
    assert cycle.challenge_candidates(TestSessionLocal, None, **kwargs)[0] == 0
    assert calls == ["generate", "review", "challenge"]
