from copy import deepcopy
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from app.models.editorial import EditorialAssessment, EditorialAttempt, EditorialGeneration
from app.models.story import Story
from app.services.editorial_batch import run_batch
from app.services.editorial_budget import DAILY_CALL_LIMIT, calls_reserved_today, finish_call, reserve_call
from tests.conftest import TestSessionLocal
from tests.test_editorial_analysis import fixture
from tests.test_editorial_storage_review import passing_report


def test_daily_budget_counts_failed_and_abandoned_reservations(db):
    now = datetime.now(UTC)
    story = Story(language_code="de")
    db.add(story)
    db.flush()
    for i in range(DAILY_CALL_LIMIT):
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
    kwargs = dict(execute=True, max_calls=1, api_key="test-key", model="test")
    first = run_batch(TestSessionLocal, None, **kwargs)
    assert first["reserved_by_run"] == 1
    assert calls == ["generate"]
    second = run_batch(TestSessionLocal, None, **kwargs)
    assert second["reserved_by_run"] == 1
    assert calls == ["generate", "review"]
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
