"""Bounded claim-embedding discovery for recent, well-covered story candidates.

Priority is a retrieval heuristic, not a debate/publication classification.
The existing runner controls leases, identity, provider use and batch budgets.
"""
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from app.enums.article_pipeline import ArticlePipeline
from app.models.article import Article
from app.models.article_processing import ArticleProcessingState
from app.models.claim import ArticleClaim
from app.models.coverage import StoryCoverageSummary
from app.models.feed import Feed
from app.models.source import Source
from app.models.story import Story, StoryArticle


def editorial_priority_article_ids(
    db: Session, *, now: datetime, model: str, dimensions: int | None,
    limit: int, excluded_article_ids: set[UUID] | None = None,
) -> list[UUID]:
    if not 1 <= limit <= 100:
        raise ValueError("editorial priority limit must be 1..100")
    cutoff = now - timedelta(days=7)
    coverage = StoryCoverageSummary
    # Match the cross-language audit's broad minimum of three independent
    # content sources, prioritizing richer coverage within each language.
    # This avoids making one language consume the whole candidate budget.
    ranked = (
        select(
            coverage.story_id.label("story_id"),
            func.row_number().over(
                partition_by=Story.language_code,
                order_by=(coverage.independent_content_source_count.desc(),
                          coverage.article_count.desc(), coverage.analyzed_at.desc(),
                          coverage.story_id),
            ).label("language_rank"),
            coverage.independent_content_source_count.label("source_count"),
        )
        .join(Story, Story.id == coverage.story_id)
        .where(
            Story.deleted_at.is_(None), coverage.deleted_at.is_(None),
            coverage.independent_content_source_count >= 3,
            coverage.article_count >= 3,
            exists(select(StoryArticle.id).where(
                StoryArticle.story_id == Story.id,
                StoryArticle.deleted_at.is_(None), StoryArticle.article_time >= cutoff,
            )),
        )
        .subquery()
    )
    selected_stories = (
        select(ranked.c.story_id, ranked.c.language_rank, ranked.c.source_count)
        .where(ranked.c.language_rank <= 15)
        .order_by(ranked.c.language_rank, ranked.c.source_count.desc(), ranked.c.story_id)
        .limit(45).cte("editorial_priority_stories").prefix_with("MATERIALIZED")
    )
    state = ArticleProcessingState
    stale = [
        ArticleClaim.semantic_embedding.is_(None),
        func.cardinality(ArticleClaim.semantic_embedding) == 0,
        ArticleClaim.semantic_model.is_distinct_from(model),
        ArticleClaim.semantic_input_hash.is_distinct_from(ArticleClaim.claim_hash),
    ]
    if dimensions is not None:
        stale.append(func.cardinality(ArticleClaim.semantic_embedding) != dimensions)
    eligible = (
        select(
            Article.id.label("article_id"),
            selected_stories.c.language_rank,
            selected_stories.c.source_count,
            func.row_number().over(
                partition_by=StoryArticle.story_id,
                order_by=(StoryArticle.article_time.desc(), Article.id),
            ).label("article_rank"),
        )
        .select_from(selected_stories)
        .join(StoryArticle, StoryArticle.story_id == selected_stories.c.story_id)
        .join(Article, Article.id == StoryArticle.article_id)
        .join(Feed, Feed.id == Article.feed_id)
        .join(Source, Source.id == Feed.source_id)
        .outerjoin(state, and_(
            state.article_id == Article.id,
            state.pipeline == ArticlePipeline.SEMANTIC_EMBEDDING.value,
            state.deleted_at.is_(None),
        ))
        .where(
            StoryArticle.deleted_at.is_(None), StoryArticle.article_time >= cutoff,
            Article.deleted_at.is_(None), Article.normalized_at.is_not(None),
            Article.normalized_text.is_not(None),
            Feed.active.is_(True), Feed.deleted_at.is_(None),
            Source.active.is_(True), Source.deleted_at.is_(None),
            or_(state.retry_after.is_(None), state.retry_after <= now),
            or_(state.claim_expires_at.is_(None), state.claim_expires_at <= now),
            exists(select(ArticleClaim.id).where(
                ArticleClaim.article_id == Article.id,
                ArticleClaim.deleted_at.is_(None), or_(*stale),
            )),
        )
    )
    if excluded_article_ids:
        eligible = eligible.where(Article.id.not_in(excluded_article_ids))
    eligible = eligible.subquery()
    # Round-robin across stories before taking a second article from any one.
    return list(db.scalars(
        select(eligible.c.article_id)
        .order_by(eligible.c.article_rank, eligible.c.language_rank,
                  eligible.c.source_count.desc(), eligible.c.article_id)
        .limit(limit)
    ).all())
