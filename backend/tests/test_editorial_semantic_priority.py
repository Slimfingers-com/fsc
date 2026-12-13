from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.enums.source_type import SourceType
from app.models.claim import ArticleClaim
from app.models.story import StoryArticle
from app.services.semantic_priority import editorial_priority_article_ids
from tests.conftest import TestSessionLocal
from tests.coverage_helpers import build_complete_analysis_story
from tests.test_semantic_embedding_runner import create_committed_articles, make_runner


def build_candidate(db, count=8):
    return build_complete_analysis_story(db, specs=[
        {"source_type": SourceType.NEWS, "claim_text": "The plan begins Monday.",
         "ownership": f"Owner {index}"}
        for index in range(count)
    ])


def test_priority_selects_only_recent_stale_active_evidence(db):
    rich = build_candidate(db)
    small = build_candidate(db, count=2)
    now = datetime.now(UTC)
    fresh, removed, inactive, old, excluded = rich["claims"][:5]
    fresh.semantic_embedding = [1.0, 0.0]
    fresh.semantic_model = "test-semantic-model"
    fresh.semantic_input_hash = fresh.claim_hash
    removed.deleted_at = now
    rich["sources"][2].active = False
    membership = db.scalar(select(StoryArticle).where(StoryArticle.article_id == old.article_id))
    membership.article_time = now - timedelta(days=8)
    db.flush()
    ids = set(editorial_priority_article_ids(
        db, now=now, model="test-semantic-model", dimensions=2, limit=25,
        excluded_article_ids={excluded.article_id},
    ))
    assert ids == {claim.article_id for claim in rich["claims"][5:]}
    assert not ids.intersection(claim.article_id for claim in small["claims"])


def test_priority_uses_reserved_quota_without_displacing_live_work():
    with TestSessionLocal.begin() as db:
        data = build_candidate(db)
        target_ids = {article.id for article in data["articles"]}
    live_id = create_committed_articles(1, created_at=datetime.now(UTC)+timedelta(seconds=1))[0]
    runner = make_runner(worker_id="editorial-priority", live_claim_fraction=0.5)
    result = runner.run_pending(limit=2)
    assert (result.selected, result.processed, result.failed) == (2, 2, 0)
    with TestSessionLocal() as db:
        embedded = set(db.scalars(select(ArticleClaim.article_id).where(
            ArticleClaim.semantic_embedding.is_not(None)
        )))
    assert live_id in embedded
    assert len(embedded.intersection(target_ids)) == 1
    assert len(embedded) == 2


def test_priority_timeout_does_not_discard_live_claim(monkeypatch):
    create_committed_articles(2)
    runner = make_runner(worker_id="priority-timeout", live_claim_fraction=0.5)
    from sqlalchemy.exc import OperationalError

    class Cancelled(Exception):
        sqlstate = "57014"

    def timeout(*args, **kwargs):
        raise OperationalError("statement", {}, Cancelled())

    monkeypatch.setattr("app.services.semantic_embedding.editorial_priority_article_ids", timeout)
    result = runner.run_pending(limit=2)
    assert (result.selected, result.processed, result.skipped, result.failed) == (2, 2, 0, 0)
