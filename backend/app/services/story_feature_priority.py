"""Bounded discovery of recent memberships missing extracted entity IDs.

No new matching rule or direct membership write. The existing clustering
service computes exact input identity and applies its normal matcher/locks.
"""
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session


def recent_feature_article_ids(
    db: Session, *, now: datetime, limit: int,
    excluded_article_ids: set[UUID] | None = None,
) -> list[UUID]:
    if not 1 <= limit <= 40:
        raise ValueError("recent feature limit must be 1..40")
    sql = """
        SELECT sa.article_id
        FROM story_articles sa
        JOIN stories s ON s.id=sa.story_id AND s.deleted_at IS NULL
        JOIN articles a ON a.id=sa.article_id
        JOIN feeds f ON f.id=a.feed_id
        JOIN sources src ON src.id=f.source_id
        JOIN article_processing_states st ON st.article_id=a.id
            AND st.pipeline='story_clustering' AND st.deleted_at IS NULL
        WHERE sa.deleted_at IS NULL AND sa.article_time>=:cutoff
          AND a.deleted_at IS NULL AND a.normalized_at IS NOT NULL
          AND a.normalized_text IS NOT NULL AND a.language_code IN ('de','en')
          AND f.deleted_at IS NULL AND f.active
          AND src.deleted_at IS NULL AND src.active
          AND st.processed_input_hash IS NOT NULL
          AND (st.retry_after IS NULL OR st.retry_after<=:now)
          AND (st.claim_expires_at IS NULL OR st.claim_expires_at<=:now)
          AND (EXISTS (
              SELECT 1 FROM article_entities ae
              JOIN entities e ON e.id=ae.entity_id AND e.deleted_at IS NULL
              WHERE ae.article_id=a.id AND ae.deleted_at IS NULL
                AND NOT (ae.entity_id=ANY(sa.entity_ids))
          ) OR (cardinality(sa.entity_ids)>0 AND (
              SELECT count(*)>=2 AND max(q.semantic_embedded_at)>st.last_processed_at
              FROM (
                  SELECT ac.semantic_embedded_at FROM article_claims ac
                  WHERE ac.article_id=a.id AND ac.deleted_at IS NULL
                    AND ac.semantic_embedding IS NOT NULL AND cardinality(ac.semantic_embedding)>0
                    AND ac.semantic_model IS NOT NULL
                    AND ac.semantic_input_hash=ac.claim_hash AND ac.confidence>=0.7
                  ORDER BY ac.confidence DESC, ac.sentence_index, ac.id LIMIT 4
              ) q
          )))
    """
    cutoff = now - timedelta(days=7)
    excluded = set(excluded_article_ids or ())
    # Bound source-rich discovery before performing the expensive exact
    # per-article feature predicates. Do not sort the entire recent corpus.
    priority = """
        WITH rich_stories AS MATERIALIZED (
            SELECT c.story_id
            FROM story_coverage_summaries c
            JOIN stories s ON s.id=c.story_id AND s.deleted_at IS NULL
            WHERE c.deleted_at IS NULL AND c.independent_content_source_count>=3
              AND c.article_count>=3
              AND EXISTS (SELECT 1 FROM story_articles sa
                  WHERE sa.story_id=c.story_id AND sa.deleted_at IS NULL
                    AND sa.article_time>=:cutoff)
            ORDER BY c.independent_content_source_count DESC,
                     c.article_count DESC, c.story_id LIMIT 45
        )
    """
    def find(*, rich: bool, capacity: int):
        query = sql
        if rich:
            query = priority + query.replace(
                "FROM story_articles sa",
                "FROM rich_stories r JOIN story_articles sa ON sa.story_id=r.story_id",
                1,
            )
        params = {"cutoff": cutoff, "now": now, "limit": capacity}
        if excluded:
            query += " AND sa.article_id NOT IN :excluded"
            params["excluded"] = list(excluded)
        # Keep the existing indexed recency order for the general fallback.
        query += (" ORDER BY st.last_processed_at ASC, sa.article_time DESC, sa.article_id"
                  if rich else " ORDER BY sa.article_time DESC, sa.article_id")
        query += " LIMIT :limit"
        stmt = text(query)
        if excluded:
            stmt = stmt.bindparams(bindparam("excluded", expanding=True))
        return list(db.scalars(stmt, params).all())

    selected = find(rich=True, capacity=limit)
    if len(selected) < limit:
        excluded.update(selected)
        selected.extend(find(rich=False, capacity=limit-len(selected)))
    return selected
