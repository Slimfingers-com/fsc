import hashlib
import json
import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Callable
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, or_, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.clustering.features import (
    TITLE_FEATURE_VERSION,
    extract_title_terms,
)
from app.clustering.provider import (
    StoryCandidate,
    ClaimSignal,
    StoryClusterer,
    StoryClusteringInput,
    StoryClusteringResult,
)
from app.enums.article_pipeline import ArticlePipeline
from app.models.article import Article
from app.models.entity import ArticleEntity
from app.models.topic import ArticleTopic
from app.models.article_processing import ArticleProcessingState
from app.models.feed import Feed
from app.models.source import Source
from app.repositories.article_processing import (
    ArticleProcessingCandidate,
    ArticleProcessingClaim,
    ArticleProcessingLeaseLostError,
    ArticleProcessingRepository,
)
from app.repositories.story import StoryRepository
from app.services.story_feature_priority import recent_feature_article_ids
from app.services.story_claim_signals import load_claim_signals


logger = logging.getLogger(__name__)


class StoryClusteringInputChangedError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PreparedStoryClustering:
    article_title: str | None
    input_hash: str
    article: StoryClusteringInput
    candidates: tuple[StoryCandidate, ...]


@dataclass(frozen=True, slots=True)
class AppliedStoryClustering:
    story_id: UUID
    membership_id: UUID
    changed: bool
    match_kind: str


@dataclass(frozen=True, slots=True)
class StoryClusteringBatchResult:
    selected: int
    processed: int
    skipped: int
    failed: int


class StoryClusteringService:
    CONFIG_VERSION = "3"

    def __init__(
        self,
        *,
        clusterer: StoryClusterer,
        repository: StoryRepository | None = None,
        config_version: str = CONFIG_VERSION,
    ) -> None:
        if not config_version:
            raise ValueError(
                "config_version must not be empty"
            )

        self.clusterer = clusterer
        self.repository = repository or StoryRepository()
        self.config_version = config_version

    def processing_configuration_version(
        self,
        *,
        window_hours: float,
        candidate_limit: int,
    ) -> str:
        if window_hours <= 0:
            raise ValueError(
                "window_hours must be greater than zero"
            )

        if candidate_limit <= 0:
            raise ValueError(
                "candidate_limit must be greater than zero"
            )

        payload = {
            "service_config_version": self.config_version,
            "title_feature_version": TITLE_FEATURE_VERSION,
            "clusterer_configuration": (
                self.clusterer.configuration()
            ),
            "window_hours": window_hours,
            "candidate_limit": candidate_limit,
        }

        return hashlib.sha256(
            json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode()
        ).hexdigest()

    def clustering_hash(
        self,
        article: Article,
        *,
        entity_ids: tuple[UUID, ...],
        topic_ids: tuple[UUID, ...],
        claim_signals: tuple[ClaimSignal, ...] = (),
    ) -> str:
        feature_title = (
            article.normalized_title
            or article.title
        )

        article_time = (
            article.published_at
            or article.created_at
        )

        payload = {
            "article_title": article.title or "",
            "article_time": article_time.isoformat(),
            "language_code": article.language_code or "",
            "semantic_model": article.semantic_model or "",
            "semantic_input_hash": article.semantic_input_hash or "",
            "title_feature_version": TITLE_FEATURE_VERSION,
            "title_terms": list(
                extract_title_terms(
                    feature_title
                )
            ),
            "entity_ids": [
                str(value)
                for value in sorted(
                    entity_ids,
                    key=str,
                )
            ],
            "topic_ids": [
                str(value)
                for value in sorted(
                    topic_ids,
                    key=str,
                )
            ],
        }

        if entity_ids and len(claim_signals) >= 2 and article.language_code in ("de", "en"):
            payload["cross_language_claim_signals_v1"] = [
                [c.claim_hash, c.model, hashlib.sha256(json.dumps(c.vector).encode()).hexdigest()]
                for c in sorted(claim_signals, key=lambda c: (c.model, c.claim_hash))
            ]
        return hashlib.sha256(
            json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode()
        ).hexdigest()

    def candidate(
        self,
        article: Article,
        *,
        entity_ids: tuple[UUID, ...],
        topic_ids: tuple[UUID, ...],
        window_hours: float,
        candidate_limit: int,
        claim_signals: tuple[ClaimSignal, ...] = (),
    ) -> ArticleProcessingCandidate:
        return ArticleProcessingCandidate(
            article_id=article.id,
            input_hash=self.clustering_hash(
                article,
                entity_ids=entity_ids,
                topic_ids=topic_ids,
                claim_signals=claim_signals,
            ),
            provider=self.clusterer.provider,
            provider_version=self.clusterer.version,
            configuration_version=(
                self.processing_configuration_version(
                    window_hours=window_hours,
                    candidate_limit=candidate_limit,
                )
            ),
        )

    def prepare(
        self,
        db: Session,
        *,
        article_id: UUID,
        window_hours: float,
        candidate_limit: int,
    ) -> PreparedStoryClustering | None:
        article = db.scalar(
            select(Article)
            .join(
                Feed,
                Feed.id == Article.feed_id,
            )
            .join(
                Source,
                Source.id == Feed.source_id,
            )
            .where(
                Article.id == article_id,
                Article.deleted_at.is_(None),
                Article.normalized_at.is_not(None),
                Article.normalized_text.is_not(None),
                Feed.deleted_at.is_(None),
                Feed.active.is_(True),
                Source.deleted_at.is_(None),
                Source.active.is_(True),
            )
            .with_for_update(
                of=Article,
                key_share=True,
            )
            .execution_options(
                populate_existing=True
            )
        )

        if article is None:
            return None

        entity_ids_by_article, topic_ids_by_article = (
            self.repository.load_feature_ids(
                db,
                [article.id],
            )
        )

        entity_ids = entity_ids_by_article[
            article.id
        ]
        topic_ids = topic_ids_by_article[
            article.id
        ]

        signals = load_claim_signals(db, [article.id]).get(article.id, ()) if entity_ids and article.language_code in ("de", "en") else ()
        input_hash = self.clustering_hash(
            article,
            entity_ids=entity_ids,
            topic_ids=topic_ids,
            claim_signals=signals,
        )

        feature_title = (
            article.normalized_title
            or article.title
        )

        clustering_input = StoryClusteringInput(
            article_id=article.id,
            language_code=article.language_code,
            article_time=(
                article.published_at
                or article.created_at
            ),
            title_terms=extract_title_terms(
                feature_title
            ),
            entity_ids=entity_ids,
            topic_ids=topic_ids,
            semantic_embedding=(
                tuple(article.semantic_embedding)
                if article.semantic_embedding
                else None
            ),
            semantic_model=article.semantic_model,
            claim_signals=signals,
        )

        candidates = self.repository.list_candidates(
            db,
            article=clustering_input,
            window_hours=window_hours,
            limit=candidate_limit,
        )

        if len(signals) >= 2:
            cross_ids = [c.article_id for c in candidates
                         if c.language_code in ("de", "en") and c.language_code != article.language_code
                         and set(entity_ids) & set(c.entity_ids)][:40]
            cross = load_claim_signals(db, cross_ids)
            candidates = tuple(replace(c, claim_signals=cross.get(c.article_id, ()))
                               for c in candidates)
        return PreparedStoryClustering(
            article_title=article.title,
            input_hash=input_hash,
            article=clustering_input,
            candidates=candidates,
        )

    def cluster(
        self,
        prepared: PreparedStoryClustering,
    ) -> StoryClusteringResult:
        return self.clusterer.cluster(
            prepared.article,
            prepared.candidates,
        )

    def cluster_article(
        self,
        db: Session,
        *,
        article_id: UUID,
        processing_run_id: UUID,
        clustered_at: datetime,
        window_hours: float,
        candidate_limit: int,
        expected_input_hash: str | None = None,
    ) -> AppliedStoryClustering | None:
        self.repository.acquire_processing_coordination_lock(
            db
        )

        if not self.repository.is_clustering_eligible(
            db,
            article_id,
        ):
            return None

        self.repository.acquire_clustering_lock(db)

        prepared = self.prepare(
            db,
            article_id=article_id,
            window_hours=window_hours,
            candidate_limit=candidate_limit,
        )

        if prepared is None:
            return None

        if (
            expected_input_hash is not None
            and prepared.input_hash
            != expected_input_hash
        ):
            raise StoryClusteringInputChangedError(
                "story clustering input changed after claim"
            )

        result = self.cluster(prepared)

        self._validate_result(
            prepared,
            result,
        )

        return self._apply_result_locked(
            db,
            prepared=prepared,
            result=result,
            processing_run_id=processing_run_id,
            clustered_at=clustered_at,
        )

    def apply_result(
        self,
        db: Session,
        *,
        prepared: PreparedStoryClustering,
        result: StoryClusteringResult,
        processing_run_id: UUID,
        clustered_at: datetime,
    ) -> AppliedStoryClustering:
        self._validate_result(
            prepared,
            result,
        )

        self.repository.acquire_processing_coordination_lock(
            db
        )
        self.repository.acquire_clustering_lock(db)

        return self._apply_result_locked(
            db,
            prepared=prepared,
            result=result,
            processing_run_id=processing_run_id,
            clustered_at=clustered_at,
        )

    @staticmethod
    def _validate_result(
        prepared: PreparedStoryClustering,
        result: StoryClusteringResult,
    ) -> None:
        if not 0.0 <= result.similarity_score <= 1.0:
            raise ValueError(
                "similarity_score must be between zero and one"
            )

        if result.story_id is None:
            return

        candidate_story_ids = {
            candidate.story_id
            for candidate in prepared.candidates
        }

        if result.story_id not in candidate_story_ids:
            raise ValueError(
                "clusterer returned a story "
                "outside the candidate set"
            )

    def _apply_result_locked(
        self,
        db: Session,
        *,
        prepared: PreparedStoryClustering,
        result: StoryClusteringResult,
        processing_run_id: UUID,
        clustered_at: datetime,
    ) -> AppliedStoryClustering:
        existing_run_membership = (
            self.repository.get_membership_by_processing_run(
                db,
                processing_run_id,
            )
        )

        if existing_run_membership is not None:
            return AppliedStoryClustering(
                story_id=existing_run_membership.story_id,
                membership_id=existing_run_membership.id,
                changed=False,
                match_kind=existing_run_membership.match_kind,
            )

        existing = self.repository.get_active_membership(
            db,
            prepared.article.article_id,
            for_update=True,
        )

        if result.story_id is None:
            retained_story = None

            if existing is not None:
                existing_story = (
                    self.repository.get_story(
                        db,
                        existing.story_id,
                        for_update=True,
                    )
                )

                if (
                    existing_story is not None
                    and not self.repository.has_other_active_memberships(
                        db,
                        story_id=existing.story_id,
                        article_id=(
                            prepared.article.article_id
                        ),
                    )
                ):
                    retained_story = existing_story

            if retained_story is not None:
                target_story_id = retained_story.id
                match_kind = "retained"
            else:
                target_story = (
                    self.repository.create_story(
                        db,
                        language_code=(
                            prepared.article.language_code
                        ),
                    )
                )
                target_story_id = target_story.id
                match_kind = "created"
        else:
            target_story = self.repository.get_story(
                db,
                result.story_id,
                for_update=True,
            )

            if target_story is None:
                raise ValueError(
                    "clusterer target story is not active"
                )

            target_story_id = target_story.id

            if (
                existing is not None
                and existing.story_id
                == target_story_id
            ):
                match_kind = "retained"
            else:
                match_kind = "matched"

        match_details = self._build_match_details(
            result
        )

        membership = self.repository.replace_membership(
            db,
            story_id=target_story_id,
            article_id=prepared.article.article_id,
            processing_run_id=processing_run_id,
            article_title=prepared.article_title,
            article_time=prepared.article.article_time,
            title_terms=prepared.article.title_terms,
            entity_ids=prepared.article.entity_ids,
            topic_ids=prepared.article.topic_ids,
            semantic_embedding=prepared.article.semantic_embedding,
            semantic_model=prepared.article.semantic_model,
            similarity_score=result.similarity_score,
            match_kind=match_kind,
            match_details=match_details,
            clustered_at=clustered_at,
        )

        self.repository.refresh_story_language(
            db,
            story_id=membership.story_id,
        )

        if (
            existing is not None
            and existing.story_id
            != membership.story_id
        ):
            deactivated = self.repository.deactivate_story_if_orphan(
                db,
                story_id=existing.story_id,
                now=clustered_at,
            )
            if not deactivated:
                self.repository.refresh_story_language(
                    db,
                    story_id=existing.story_id,
                )

        return AppliedStoryClustering(
            story_id=membership.story_id,
            membership_id=membership.id,
            changed=True,
            match_kind=membership.match_kind,
        )

    @staticmethod
    def _build_match_details(
        result: StoryClusteringResult,
    ) -> dict[str, object]:
        details = dict(result.details)

        details["matched_membership_id"] = (
            str(result.matched_membership_id)
            if result.matched_membership_id
            is not None
            else None
        )
        details["matched_article_id"] = (
            str(result.matched_article_id)
            if result.matched_article_id
            is not None
            else None
        )

        return details

class StoryClusteringRunner:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        service: StoryClusteringService,
        processing_repository: ArticleProcessingRepository | None = None,
        *,
        claim_ttl_seconds: float = 300,
        retry_base_seconds: float = 30,
        retry_max_seconds: float = 3600,
        window_hours: float,
        candidate_limit: int,
        live_claim_fraction: float = 0.8,
        worker_id: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if (
            claim_ttl_seconds <= 0
            or retry_base_seconds <= 0
            or retry_max_seconds < retry_base_seconds
            or window_hours <= 0
            or candidate_limit <= 0
            or not 0 < live_claim_fraction < 1
        ):
            raise ValueError(
                "story clustering runner settings are invalid"
            )

        self.session_factory = session_factory
        self.service = service
        self.processing_repository = (
            processing_repository
            or ArticleProcessingRepository()
        )

        self.claim_ttl_seconds = claim_ttl_seconds
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        self.window_hours = window_hours
        self.candidate_limit = candidate_limit
        self.live_claim_fraction = live_claim_fraction

        self.worker_id = worker_id or str(uuid4())
        self.clock = clock or (
            lambda: datetime.now(UTC)
        )

    def _claim_pending_pool(
        self,
        db: Session,
        *,
        limit: int,
        now: datetime,
        processed: bool,
        excluded_article_ids: set[UUID] | None = None,
    ) -> list[ArticleProcessingClaim]:
        if limit <= 0:
            return []

        claims: list[ArticleProcessingClaim] = []
        excluded_article_ids = (
            excluded_article_ids
            or set()
        )

        page_size = max(
            100,
            limit * 4,
        )

        last_created_at = None
        last_article_id = None

        state_join = and_(
            ArticleProcessingState.article_id
            == Article.id,
            ArticleProcessingState.pipeline
            == ArticlePipeline.STORY_CLUSTERING.value,
            ArticleProcessingState.deleted_at.is_(None),
        )

        while len(claims) < limit:
            conditions = [
                Article.deleted_at.is_(None),
                Article.normalized_at.is_not(None),
                Article.normalized_text.is_not(None),
                Feed.deleted_at.is_(None),
                Feed.active.is_(True),
                Source.deleted_at.is_(None),
                Source.active.is_(True),
            ]

            # Filter the already-current rows in SQL rather than
            # loading their entity/topic features and asking the
            # final atomic claim gate to reject them one page at a time.
            state = ArticleProcessingState
            claimable = or_(
                state.id.is_(None),
                and_(
                    or_(
                        state.retry_after.is_(None),
                        state.retry_after <= now,
                    ),
                    or_(
                        state.claim_expires_at.is_(None),
                        state.claim_expires_at <= now,
                    ),
                ),
            )
            conditions.append(claimable)
            if processed:
                version_stale = or_(
                    state.processed_provider.is_distinct_from(
                        self.service.clusterer.provider
                    ),
                    state.processed_provider_version.is_distinct_from(
                        self.service.clusterer.version
                    ),
                    state.processed_configuration_version.is_distinct_from(
                        self.service.processing_configuration_version(
                            window_hours=self.window_hours,
                            candidate_limit=self.candidate_limit,
                        )
                    ),
                )
                # Only Entity/Topic processing contributes upstream
                # feature changes. Claim-only Semantic processing does
                # not change Article semantic features; the actual
                # Article.semantic_embedded_at timestamp below covers
                # future article embedding updates.
                upstream_state = aliased(ArticleProcessingState)
                upstream_newer = exists(
                    select(upstream_state.id).where(
                        upstream_state.article_id == Article.id,
                        upstream_state.pipeline
                        == ArticlePipeline.ENTITY_TOPIC.value,
                        upstream_state.deleted_at.is_(None),
                        upstream_state.last_processed_at
                        > state.last_processed_at,
                    )
                    .correlate(Article, ArticleProcessingState)
                )
                entities_changed = exists(
                    select(ArticleEntity.id).where(
                        ArticleEntity.article_id == Article.id,
                        or_(
                            ArticleEntity.updated_at > state.last_processed_at,
                            ArticleEntity.deleted_at > state.last_processed_at,
                        ),
                    )
                    .correlate(Article, ArticleProcessingState)
                )
                topics_changed = exists(
                    select(ArticleTopic.id).where(
                        ArticleTopic.article_id == Article.id,
                        or_(
                            ArticleTopic.updated_at > state.last_processed_at,
                            ArticleTopic.deleted_at > state.last_processed_at,
                        ),
                    )
                    .correlate(Article, ArticleProcessingState)
                )
                conditions.extend(
                    [
                        state.processed_input_hash.is_not(None),
                        or_(
                            version_stale,
                            Article.updated_at > state.last_processed_at,
                            Article.semantic_embedded_at > state.last_processed_at,
                            upstream_newer,
                            entities_changed,
                            topics_changed,
                        ),
                    ]
                )
            else:
                conditions.append(
                    or_(
                        state.id.is_(None),
                        state.processed_input_hash.is_(None),
                    )
                )

            if excluded_article_ids:
                conditions.append(
                    Article.id.not_in(
                        excluded_article_ids
                    )
                )

            if (
                last_created_at is not None
                and last_article_id is not None
            ):
                if processed:
                    page_condition = or_(
                        Article.created_at > last_created_at,
                        and_(
                            Article.created_at == last_created_at,
                            Article.id > last_article_id,
                        ),
                    )
                else:
                    page_condition = or_(
                        Article.created_at < last_created_at,
                        and_(
                            Article.created_at == last_created_at,
                            Article.id < last_article_id,
                        ),
                    )
                conditions.append(page_condition)

            articles = list(
                db.scalars(
                    select(Article)
                    .join(Feed)
                    .join(Source)
                    .outerjoin(
                        ArticleProcessingState,
                        state_join,
                    )
                    .where(*conditions)
                    .order_by(
                        *(
                            (Article.created_at, Article.id)
                            if processed
                            else (
                                Article.created_at.desc(),
                                Article.id.desc(),
                            )
                        )
                    )
                    .limit(page_size)
                ).all()
            )

            if not articles:
                break

            article_ids = [
                article.id
                for article in articles
            ]

            (
                entity_ids_by_article,
                topic_ids_by_article,
            ) = self.service.repository.load_feature_ids(
                db,
                article_ids,
            )

            signals = load_claim_signals(db, [a.id for a in articles if entity_ids_by_article[a.id] and a.language_code in ('de', 'en')])
            candidates = [
                self.service.candidate(
                    article,
                    entity_ids=(
                        entity_ids_by_article[
                            article.id
                        ]
                    ),
                    topic_ids=(
                        topic_ids_by_article[
                            article.id
                        ]
                    ),
                    window_hours=self.window_hours,
                    candidate_limit=self.candidate_limit,
                    claim_signals=signals.get(article.id, ()),
                )
                for article in articles
            ]

            remaining = limit - len(claims)

            claims.extend(
                self.processing_repository.claim_candidates(
                    db,
                    pipeline=(
                        ArticlePipeline
                        .STORY_CLUSTERING
                        .value
                    ),
                    candidates=candidates,
                    worker_id=self.worker_id,
                    now=now,
                    claim_expires_at=(
                        now
                        + timedelta(
                            seconds=(
                                self.claim_ttl_seconds
                            )
                        )
                    ),
                    limit=remaining,
                )
            )

            last_article = articles[-1]
            last_created_at = (
                last_article.created_at
            )
            last_article_id = (
                last_article.id
            )

            if len(articles) < page_size:
                break

        return claims

    def _claim_recent_feature_refresh(
        self, db: Session, *, limit: int, now: datetime,
        excluded_article_ids: set[UUID],
    ) -> list[ArticleProcessingClaim]:
        """Refresh recent memberships missing already-extracted canonical entities."""
        if limit <= 0:
            return []
        try:
            with db.begin_nested():
                previous_timeout = db.scalar(text("SHOW statement_timeout"))
                timeout_ms = max(1, int(min(8, self.claim_ttl_seconds / 8) * 1000))
                db.execute(text("SELECT set_config('statement_timeout', :value, true)"),
                           {"value": f"{timeout_ms}ms"})
                article_ids = recent_feature_article_ids(
                    db, now=now, limit=min(40, max(8, limit * 4)),
                    excluded_article_ids=excluded_article_ids,
                )
                if not article_ids:
                    db.execute(text("SELECT set_config('statement_timeout', :value, true)"),
                               {"value": previous_timeout})
                    return []
                articles = {a.id: a for a in db.scalars(
                    select(Article).where(Article.id.in_(article_ids))
                )}
                entities, topics = self.service.repository.load_feature_ids(db, article_ids)
                signals = load_claim_signals(db, [aid for aid in article_ids if entities[aid]])
                candidates = [
                    self.service.candidate(
                        articles[aid], entity_ids=entities[aid], topic_ids=topics[aid],
                        window_hours=self.window_hours, candidate_limit=self.candidate_limit,
                        claim_signals=signals.get(aid, ()),
                    )
                    for aid in article_ids if aid in articles
                ]
                claimed_at = self.clock() if candidates else now
                claims = self.processing_repository.claim_candidates(
                    db, pipeline=ArticlePipeline.STORY_CLUSTERING.value,
                    candidates=candidates, worker_id=self.worker_id, now=claimed_at,
                    claim_expires_at=claimed_at+timedelta(seconds=self.claim_ttl_seconds),
                    limit=limit, preserve_candidate_order=True,
                )
                db.execute(text("SELECT set_config('statement_timeout', :value, true)"),
                           {"value": previous_timeout})
                if claims:
                    logger.info("Story recent feature refresh selected=%s", len(claims))
                return claims
        except OperationalError as exc:
            if getattr(exc.orig, "sqlstate", None) != "57014":
                raise
            logger.warning("Recent story feature discovery timed out; preserving live claims")
            return []

    def _claim_pending(
        self,
        db: Session,
        *,
        limit: int,
        now: datetime,
    ) -> list[ArticleProcessingClaim]:
        if limit <= 0:
            return []

        live_limit = (
            limit
            if limit == 1
            else max(
                1,
                int(
                    limit
                    * self.live_claim_fraction
                ),
            )
        )

        claims = self._claim_pending_pool(
            db,
            limit=live_limit,
            now=now,
            processed=False,
        )
        claimed_article_ids = {
            claim.article_id
            for claim in claims
        }

        # Reuse at most half of the reserved non-live allocation for
        # recent real feature changes; keep old-backfill capacity as well.
        refresh_limit = min(max(0, (limit - live_limit + 1) // 2),
                            limit - len(claims))
        refresh_claims = self._claim_recent_feature_refresh(
            db, limit=refresh_limit, now=now,
            excluded_article_ids=claimed_article_ids,
        )
        claims.extend(refresh_claims)
        claimed_article_ids.update(claim.article_id for claim in refresh_claims)

        backfill_limit = limit - len(claims)
        backfill_claims = self._claim_pending_pool(
            db,
            limit=backfill_limit,
            now=now,
            processed=True,
            excluded_article_ids=(
                claimed_article_ids
            ),
        )
        claims.extend(backfill_claims)
        claimed_article_ids.update(
            claim.article_id
            for claim in backfill_claims
        )

        remaining = limit - len(claims)
        if remaining > 0:
            claims.extend(
                self._claim_pending_pool(
                    db,
                    limit=remaining,
                    now=now,
                    processed=False,
                    excluded_article_ids=(
                        claimed_article_ids
                    ),
                )
            )

        return claims

    def _record_failure(
        self,
        db: Session,
        *,
        claim: ArticleProcessingClaim,
        failure_time: datetime,
        exc: Exception,
    ) -> None:
        delay = min(
            self.retry_max_seconds,
            self.retry_base_seconds
            * (
                2
                ** max(
                    claim.attempt_number - 1,
                    0,
                )
            ),
        )

        try:
            self.processing_repository.fail(
                db,
                state_id=claim.state_id,
                run_id=claim.run_id,
                worker_id=self.worker_id,
                now=failure_time,
                retry_after=(
                    failure_time
                    + timedelta(
                        seconds=delay
                    )
                ),
                error_code=type(exc).__name__,
                error_message=str(exc)[:2000],
            )

        except ArticleProcessingLeaseLostError:
            self.processing_repository.mark_lease_lost(
                db,
                run_id=claim.run_id,
                now=failure_time,
                error_message=(
                    "processing lease expired while "
                    "handling story clustering failure"
                ),
            )

    def run_pending(
        self,
        *,
        limit: int,
    ) -> StoryClusteringBatchResult:
        if limit <= 0:
            raise ValueError(
                "limit must be greater than zero"
            )

        processed = 0
        skipped = 0
        failed = 0

        with self.session_factory() as db:
            claim_now = self.clock()

            with db.begin():
                self.service.repository.acquire_cleanup_lock(
                    db
                )

                deactivated_article_ids = (
                    self.service.repository
                    .deactivate_ineligible_memberships(
                        db,
                        now=claim_now,
                    )
                )

                if deactivated_article_ids:
                    self.processing_repository.invalidate_processed(
                        db,
                        pipeline=(
                            ArticlePipeline
                            .STORY_CLUSTERING
                            .value
                        ),
                        article_ids=deactivated_article_ids,
                    )

                self.service.repository.deactivate_orphan_stories(
                    db,
                    now=claim_now,
                )

            with db.begin():
                claims = self._claim_pending(
                    db,
                    limit=limit,
                    now=claim_now,
                )

            for claim in claims:
                try:
                    with db.begin():
                        processing_time = self.clock()

                        self.service.repository.acquire_processing_coordination_lock(
                            db
                        )

                        lease_valid = (
                            self.processing_repository
                            .heartbeat(
                                db,
                                state_id=claim.state_id,
                                run_id=claim.run_id,
                                worker_id=self.worker_id,
                                now=processing_time,
                                claim_expires_at=(
                                    processing_time
                                    + timedelta(
                                        seconds=(
                                            self.claim_ttl_seconds
                                        )
                                    )
                                ),
                            )
                        )

                        if not lease_valid:
                            raise ArticleProcessingLeaseLostError(
                                "processing lease is no longer valid"
                            )

                        try:
                            applied = self.service.cluster_article(
                                db,
                                article_id=claim.article_id,
                                processing_run_id=claim.run_id,
                                clustered_at=processing_time,
                                window_hours=self.window_hours,
                                candidate_limit=self.candidate_limit,
                                expected_input_hash=claim.input_hash,
                            )
                        except StoryClusteringInputChangedError:
                            self.processing_repository.skip(
                                db,
                                state_id=claim.state_id,
                                run_id=claim.run_id,
                                worker_id=self.worker_id,
                                now=self.clock(),
                                reason=(
                                    "story clustering input "
                                    "changed after claim"
                                ),
                            )
                            skipped += 1
                            continue

                        if applied is None:
                            self.processing_repository.skip(
                                db,
                                state_id=claim.state_id,
                                run_id=claim.run_id,
                                worker_id=self.worker_id,
                                now=self.clock(),
                                reason=(
                                    "article became ineligible "
                                    "after story clustering claim"
                                ),
                            )
                            skipped += 1
                            continue

                        self.processing_repository.complete(
                            db,
                            state_id=claim.state_id,
                            run_id=claim.run_id,
                            worker_id=self.worker_id,
                            now=self.clock(),
                        )

                    processed += 1

                except ArticleProcessingLeaseLostError as exc:
                    db.rollback()

                    with db.begin():
                        self.processing_repository.mark_lease_lost(
                            db,
                            run_id=claim.run_id,
                            now=self.clock(),
                            error_message=str(exc),
                        )

                    skipped += 1

                except Exception as exc:
                    db.rollback()

                    failure_time = self.clock()

                    with db.begin():
                        self._record_failure(
                            db,
                            claim=claim,
                            failure_time=failure_time,
                            exc=exc,
                        )

                    failed += 1

                    logger.exception(
                        "Story clustering failed",
                        extra={
                            "article_id": str(
                                claim.article_id
                            ),
                            "provider": (
                                self.service
                                .clusterer
                                .provider
                            ),
                            "version": (
                                self.service
                                .clusterer
                                .version
                            ),
                            "processing_run_id": str(
                                claim.run_id
                            ),
                        },
                    )

        return StoryClusteringBatchResult(
            selected=len(claims),
            processed=processed,
            skipped=skipped,
            failed=failed,
        )
