from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError

from app.analysis.provider import TextPart
from app.models.claim import ArticleClaim
from app.enums.article_identity_type import ArticleIdentityType
from app.enums.article_pipeline import ArticlePipeline
from app.enums.source_type import SourceType
from app.models.article import Article
from app.models.article_processing import (
    ArticleProcessingRun,
    ArticleProcessingState,
)
from app.models.feed import Feed
from app.models.source import Source
from app.services.semantic_embedding import (
    SemanticEmbeddingRunner,
    SemanticEmbeddingService,
)
from tests.conftest import TestSessionLocal


class VersionedProvider:
    provider = "test-semantic"
    model = "test-semantic-model"
    dimensions = 2

    def __init__(self, version: str) -> None:
        self.version = version

    def embed(self, texts):
        return tuple((1.0, 0.0) for _ in texts)


def create_committed_articles(
    count: int,
    *,
    created_at: datetime | None = None,
    with_claims: bool = True,
) -> list:
    token = uuid4().hex
    now = created_at or datetime.now(UTC)

    with TestSessionLocal.begin() as db:
        source = Source(
            name=token,
            normalized_name=token,
            slug=token,
            url=f"https://{token}.test",
            source_type=SourceType.NEWS,
        )
        feed = Feed(
            source=source,
            name="Main",
            url=f"https://{token}.test/feed",
        )

        articles = [
            Article(
                feed=feed,
                identity_type=ArticleIdentityType.DERIVED,
                identity_key=(uuid4().hex * 2),
                title="Semantic priority test",
                normalized_title="semantic priority test",
                normalized_text=f"Normalized body {index}",
                language_code="en",
                content_hash=(uuid4().hex * 2),
                normalization_version=1,
                normalized_at=now,
                published_at=now,
                created_at=now + timedelta(microseconds=index),
            )
            for index in range(count)
        ]
        db.add_all(articles)
        db.flush()
        if with_claims:
            for article in articles:
                run = ArticleProcessingRun(
                    article_id=article.id, processing_state_id=None,
                    pipeline=ArticlePipeline.CLAIM_EXTRACTION.value,
                    input_hash=uuid4().hex * 2, provider="test",
                    provider_version="1", configuration_version="1",
                    worker_id="test", attempt_number=1, started_at=now,
                    finished_at=now, outcome="succeeded",
                )
                db.add(run)
                db.flush()
                body = article.normalized_text
                db.add(ArticleClaim(
                    article_id=article.id, processing_run_id=run.id,
                    claim_text=body, normalized_claim=body.casefold(),
                    claim_hash=uuid4().hex * 2, text_source=TextPart.BODY,
                    start_offset=0, end_offset=len(body), sentence_index=0,
                    confidence=0.9, extraction_provider="test",
                    extraction_version="1", extracted_at=now,
                ))
            db.flush()
        return [article.id for article in articles]


def make_runner(
    *,
    worker_id: str,
    provider_version: str = "1",
    live_claim_fraction: float = 0.8,
) -> SemanticEmbeddingRunner:
    service = SemanticEmbeddingService(
        provider=VersionedProvider(provider_version),
        include_article_embeddings=False,
    )
    return SemanticEmbeddingRunner(
        TestSessionLocal,
        service,
        worker_id=worker_id,
        live_claim_fraction=live_claim_fraction,
    )


def test_runner_prioritizes_newest_unprocessed_articles():
    old_article_ids = create_committed_articles(
        3,
        created_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    newest_article_id = create_committed_articles(
        1,
        created_at=datetime(2026, 10, 5, tzinfo=UTC),
    )[0]

    runner = make_runner(
        worker_id="newest-live-semantic-worker",
    )
    result = runner.run_pending(limit=1)

    assert (
        result.selected,
        result.processed,
        result.skipped,
        result.failed,
    ) == (1, 1, 0, 0)

    with TestSessionLocal() as db:
        processed_ids = set(
            db.scalars(
                select(ArticleProcessingState.article_id).where(
                    ArticleProcessingState.pipeline
                    == ArticlePipeline.SEMANTIC_EMBEDDING.value,
                    ArticleProcessingState.processed_input_hash.is_not(None),
                )
            )
        )

    assert newest_article_id in processed_ids
    assert not processed_ids.intersection(old_article_ids)


def test_runner_prioritizes_live_work_and_reserves_backfill_capacity():
    old_article_ids = create_committed_articles(3)

    initial_runner = make_runner(
        worker_id="initial-semantic-worker",
    )
    initial = initial_runner.run_pending(limit=3)
    assert initial.processed == 3

    live_article_id = create_committed_articles(1)[0]

    runner = make_runner(
        worker_id="priority-semantic-worker",
        provider_version="2",
        live_claim_fraction=0.5,
    )
    result = runner.run_pending(limit=2)

    assert (
        result.selected,
        result.processed,
        result.skipped,
        result.failed,
    ) == (2, 2, 0, 0)

    with TestSessionLocal() as db:
        states = {
            state.article_id: state
            for state in db.scalars(
                select(ArticleProcessingState).where(
                    ArticleProcessingState.article_id.in_(
                        [*old_article_ids, live_article_id]
                    ),
                    ArticleProcessingState.pipeline
                    == ArticlePipeline.SEMANTIC_EMBEDDING.value,
                )
            )
        }

    assert (
        states[live_article_id].processed_provider_version
        == "2"
    )
    assert sum(
        states[article_id].processed_provider_version == "2"
        for article_id in old_article_ids
    ) == 1


def test_runner_reuses_unused_backfill_capacity_for_live_work():
    article_ids = create_committed_articles(3)

    runner = make_runner(
        worker_id="live-capacity-semantic-worker",
        live_claim_fraction=0.5,
    )
    result = runner.run_pending(limit=3)

    assert (
        result.selected,
        result.processed,
        result.skipped,
        result.failed,
    ) == (3, 3, 0, 0)

    with TestSessionLocal() as db:
        processed_count = db.scalar(
            select(func.count())
            .select_from(ArticleProcessingState)
            .where(
                ArticleProcessingState.article_id.in_(article_ids),
                ArticleProcessingState.pipeline
                == ArticlePipeline.SEMANTIC_EMBEDDING.value,
                ArticleProcessingState.processed_input_hash.is_not(None),
            )
        )

    assert processed_count == 3


def test_runner_reuses_unused_live_capacity_for_backfill_work():
    article_ids = create_committed_articles(3)

    initial_runner = make_runner(
        worker_id="initial-backfill-semantic-worker",
    )
    initial = initial_runner.run_pending(limit=3)
    assert initial.processed == 3

    runner = make_runner(
        worker_id="backfill-capacity-semantic-worker",
        provider_version="2",
        live_claim_fraction=0.5,
    )
    result = runner.run_pending(limit=3)

    assert (
        result.selected,
        result.processed,
        result.skipped,
        result.failed,
    ) == (3, 3, 0, 0)

    with TestSessionLocal() as db:
        upgraded_count = db.scalar(
            select(func.count())
            .select_from(ArticleProcessingState)
            .where(
                ArticleProcessingState.article_id.in_(article_ids),
                ArticleProcessingState.pipeline
                == ArticlePipeline.SEMANTIC_EMBEDDING.value,
                ArticleProcessingState.processed_provider_version == "2",
            )
        )

    assert upgraded_count == 3


def test_runner_preparation_does_not_lock_articles(monkeypatch):
    create_committed_articles(1)
    runner = make_runner(
        worker_id="lock-free-semantic-preparation-worker",
    )
    original = runner._eligible_article
    lock_modes = []

    def record_lock_mode(db, article_id, *, for_update=False):
        lock_modes.append(for_update)
        return original(
            db,
            article_id,
            for_update=for_update,
        )

    monkeypatch.setattr(
        runner,
        "_eligible_article",
        record_lock_mode,
    )
    result = runner.run_pending(limit=1)

    assert result.processed == 1
    # Optimistic preparation; final persistence still locks and
    # rechecks the full claim/article input identity.
    assert lock_modes == [False, True]


def test_runner_skips_expired_lease_without_paid_provider_call(
    monkeypatch,
):
    create_committed_articles(1)
    now = datetime.now(UTC)
    current_time = {"value": now}

    class CountingProvider(VersionedProvider):
        def __init__(self):
            super().__init__("1")
            self.calls = 0

        def embed(self, texts):
            self.calls += 1
            return super().embed(texts)

    provider = CountingProvider()
    service = SemanticEmbeddingService(
        provider=provider,
        include_article_embeddings=True,
    )
    runner = SemanticEmbeddingRunner(
        TestSessionLocal,
        service,
        worker_id="expired-lease-semantic-worker",
        clock=lambda: current_time["value"],
        claim_ttl_seconds=60,
    )
    original_bounded_batch = runner._bounded_batch

    def advance_time_after_preparation(items):
        result = original_bounded_batch(items)
        current_time["value"] = now + timedelta(seconds=65)
        return result

    monkeypatch.setattr(
        runner,
        "_bounded_batch",
        advance_time_after_preparation,
    )

    result = runner.run_pending(limit=1)
    assert (
        result.selected,
        result.processed,
        result.skipped,
        result.failed,
    ) == (1, 0, 1, 0)
    assert provider.calls == 0

    with TestSessionLocal() as db:
        last_run = db.scalar(
            select(ArticleProcessingRun)
            .where(
                ArticleProcessingRun.pipeline
                == ArticlePipeline.SEMANTIC_EMBEDDING.value,
                ArticleProcessingRun.worker_id
                == "expired-lease-semantic-worker",
            )
            .order_by(ArticleProcessingRun.started_at.desc())
            .limit(1)
        )
    assert last_run is not None
    assert last_run.outcome == "lease_lost"


def test_false_stale_candidates_have_bounded_rotating_scan(monkeypatch):
    old_ids = create_committed_articles(8)
    initial = make_runner(worker_id="initial-false-stale")
    assert initial.run_pending(limit=8).processed == 8
    with TestSessionLocal.begin() as db:
        db.execute(update(Article).where(Article.id.in_(old_ids)).values(
            updated_at=datetime.now(UTC) + timedelta(days=1)
        ))
    create_committed_articles(1)
    runner = make_runner(worker_id="bounded-false-stale", live_claim_fraction=0.5)
    monkeypatch.setattr(runner, "DISCOVERY_MAX_PAGES", 2)
    monkeypatch.setattr(runner, "DISCOVERY_MIN_CANDIDATES", 1)
    first = runner.run_pending(limit=2)
    assert first.processed == 1
    assert first.skipped == 0
    cursor = runner._backfill_cursor
    assert cursor is not None

    create_committed_articles(1)
    second = runner.run_pending(limit=2)
    assert second.processed == 1
    assert runner._backfill_cursor is not None
    assert runner._backfill_cursor > cursor


def test_stale_pool_timeout_preserves_live_claims(monkeypatch):
    create_committed_articles(2)
    runner = make_runner(worker_id="timeout-backfill", live_claim_fraction=0.5)
    original = runner._claim_pending_pool

    class Cancelled(Exception):
        sqlstate = "57014"

    def timeout_stale(db, **kwargs):
        if kwargs["processed"]:
            raise OperationalError("statement", {}, Cancelled())
        return original(db, **kwargs)

    monkeypatch.setattr(runner, "_claim_pending_pool", timeout_stale)
    result = runner.run_pending(limit=2)
    assert (result.selected, result.processed, result.skipped, result.failed) == (2, 2, 0, 0)


def test_claim_only_runner_skips_newer_articles_without_active_claims():
    article_id = create_committed_articles(1)[0]
    empty_ids = create_committed_articles(5, with_claims=False)
    runner = make_runner(worker_id="claim-only-real-work")
    result = runner.run_pending(limit=4)
    assert (result.selected, result.processed, result.failed) == (1, 1, 0)
    with TestSessionLocal() as db:
        claim = db.scalar(select(ArticleClaim).where(ArticleClaim.article_id == article_id))
        assert claim.semantic_embedding == [1.0, 0.0]
        state_ids = set(db.scalars(select(ArticleProcessingState.article_id).where(
            ArticleProcessingState.pipeline == ArticlePipeline.SEMANTIC_EMBEDDING.value
        )))
        assert state_ids == {article_id}
        assert not state_ids.intersection(empty_ids)


def test_claim_only_runner_excludes_soft_deleted_claims():
    article_id = create_committed_articles(1)[0]
    with TestSessionLocal.begin() as db:
        db.execute(update(ArticleClaim).where(ArticleClaim.article_id == article_id)
                   .values(deleted_at=datetime.now(UTC)))
    result = make_runner(worker_id="no-active-claim").run_pending(limit=2)
    assert result.selected == 0
