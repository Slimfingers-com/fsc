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
          ) OR (cardinality(sa.entity_ids)>0 AND EXISTS (
              SELECT 1 FROM article_claims ac WHERE ac.article_id=a.id
                AND ac.deleted_at IS NULL AND ac.semantic_embedding IS NOT NULL
                AND ac.semantic_input_hash=ac.claim_hash
                AND ac.semantic_embedded_at>st.last_processed_at
          ) AND (SELECT count(*) FROM article_claims ac WHERE ac.article_id=a.id
                AND ac.deleted_at IS NULL AND ac.semantic_embedding IS NOT NULL
                AND ac.semantic_input_hash=ac.claim_hash AND ac.confidence>=0.7)>=2))
    """
    params = {"cutoff": now - timedelta(days=7), "now": now, "limit": limit}
    if excluded_article_ids:
        sql += " AND sa.article_id NOT IN :excluded"
        params["excluded"] = list(excluded_article_ids)
    # Newest first within the dedicated recent pool. Keep old-history
    # discovery separate, and never raise the total worker batch size.
    sql += " ORDER BY sa.article_time DESC, sa.article_id LIMIT :limit"
    stmt = text(sql)
    if excluded_article_ids:
        stmt = stmt.bindparams(bindparam("excluded", expanding=True))
    return list(db.scalars(stmt, params).all())
