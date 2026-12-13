"""Bounded physical retention of expired news, never active debate history.

Run after a verified local and offsite backup. Dry run by default. Each
batch is atomic, uses the existing Story coordination lock, and protects
historical memberships and provenance in addition to active memberships.
"""
from __future__ import annotations

import argparse
import shutil
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.repositories.story import StoryRepository


EXPIRED_STORIES = """
SELECT s.id FROM stories s
WHERE s.created_at < :cutoff
AND NOT EXISTS (
    SELECT 1 FROM story_articles sa JOIN articles a ON a.id = sa.article_id
    WHERE sa.story_id = s.id
    AND greatest(sa.article_time, a.created_at,
                 coalesce(a.published_at, a.created_at)) >= :cutoff
)
ORDER BY s.created_at, s.id LIMIT :batch
"""

ARTICLE_ELIGIBILITY = """
a.created_at < :cutoff
AND coalesce(a.published_at, a.created_at) < :cutoff
AND NOT EXISTS (SELECT 1 FROM story_articles sa WHERE sa.article_id = a.id)
AND NOT EXISTS (SELECT 1 FROM article_provenance p WHERE p.upstream_article_id = a.id)
AND NOT EXISTS (SELECT 1 FROM story_evidence e WHERE e.article_id = a.id)
AND NOT EXISTS (
    SELECT 1 FROM article_claims c
    WHERE c.article_id = a.id AND (
        EXISTS (SELECT 1 FROM story_claim_groups g WHERE g.representative_claim_id = c.id)
        OR EXISTS (SELECT 1 FROM story_claim_group_members m WHERE m.claim_id = c.id)
        OR EXISTS (SELECT 1 FROM story_evidence e WHERE e.claim_id = c.id)
    )
)
"""

EXPIRED_ARTICLES = f"""
SELECT a.id FROM articles a
WHERE {ARTICLE_ELIGIBILITY}
ORDER BY a.created_at, a.id LIMIT :batch
"""

# Explicitly remove the tables that restrict deletion of processing runs.
# The remaining dependent rows are removed by their declared cascades.
STORY_CHILDREN = (
    "story_missing_perspectives", "story_coverage_gaps",
    "story_coverage_summaries", "story_difference_summaries",
    "story_consensus_summaries", "story_claim_evidence",
    "story_evidence", "story_claim_relations", "story_claim_groups",
    "story_processing_runs", "stories",
)
ARTICLE_CHILDREN = (
    "article_perspectives", "article_claims", "article_entities",
    "article_topics", "article_provenance", "search_documents",
    "article_processing_runs", "articles",
)


def purge_batch(db: Session, *, cutoff: datetime, batch: int,
                execute: bool = False, story_batch: int | None = None) -> tuple[int, int]:
    if not 1 <= batch <= 2000:
        raise ValueError("batch must be between 1 and 2000")
    if story_batch is not None and not 1 <= story_batch <= 2000:
        raise ValueError("story_batch must be between 1 and 2000")
    db.execute(text("SET LOCAL lock_timeout = '2s'"))
    db.execute(text("SET LOCAL statement_timeout = '30s'"))
    if execute:
        StoryRepository().acquire_cleanup_lock(db)
        # Prevent new upstream references between selection and deletion.
        db.execute(text("LOCK TABLE article_provenance IN SHARE ROW EXCLUSIVE MODE"))
    params = {"cutoff": cutoff, "batch": batch}
    story_ids = list(db.scalars(text(EXPIRED_STORIES), {**params, "batch": story_batch or batch}))
    if execute and story_ids:
        # Keep publication dates stable during the final eligibility check.
        # The coordination lock prevents concurrent membership mutation.
        db.execute(text("""
            SELECT a.id FROM articles a
            WHERE EXISTS (
                SELECT 1 FROM story_articles sa
                WHERE sa.article_id = a.id AND sa.story_id = ANY(:ids)
            )
            ORDER BY a.id FOR UPDATE
        """), {"ids": story_ids}).all()
        story_ids = list(db.scalars(text("""
            SELECT s.id FROM stories s WHERE s.id = ANY(:ids)
            AND s.created_at < :cutoff AND NOT EXISTS (
                SELECT 1 FROM story_articles sa JOIN articles a ON a.id = sa.article_id
                WHERE sa.story_id = s.id
                AND greatest(sa.article_time, a.created_at,
                             coalesce(a.published_at, a.created_at)) >= :cutoff
            )
        """), {"ids": story_ids, "cutoff": cutoff}))
        for table in STORY_CHILDREN:
            column = "id" if table == "stories" else "story_id"
            db.execute(text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"),
                       {"ids": story_ids})
    # Keep the expensive ordered eligibility scan separate from row locking.
    # Adding FOR UPDATE to that scan can force a full hash anti-join and sort
    # on the production corpus, even for a handful of articles.
    article_ids = list(db.scalars(text(EXPIRED_ARTICLES), params))
    if execute and article_ids:
        article_ids = list(db.scalars(text("""
            SELECT a.id FROM articles a WHERE a.id = ANY(:ids)
            ORDER BY a.id FOR UPDATE OF a SKIP LOCKED
        """), {"ids": article_ids}))
        # A fresh statement after row locking rechecks every protection
        # predicate for only the locked IDs. FK references cannot be added
        # while those rows are locked; the story and provenance locks also
        # protect their respective membership/dependency changes.
        if article_ids:
            article_ids = list(db.scalars(text(f"""
                SELECT a.id FROM articles a
                WHERE a.id = ANY(:ids) AND {ARTICLE_ELIGIBILITY}
            """), {"ids": article_ids, "cutoff": cutoff}))
    if execute and article_ids:
        for table in ARTICLE_CHILDREN:
            column = "id" if table == "articles" else "article_id"
            db.execute(text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"),
                       {"ids": article_ids})
    return len(story_ids), len(article_ids)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--batch", type=int, default=500)
    parser.add_argument("--story-batch", type=int)
    parser.add_argument("--max-batches", type=int, default=20)
    parser.add_argument("--max-seconds", type=int, default=900)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.days < 30 or not 1 <= args.batch <= 2000 or not 1 <= args.max_batches <= 200 or not 1 <= args.max_seconds <= 1800:
        parser.error("retention >=30 days; batch 1..2000; max-batches 1..200; max-seconds 1..1800")
    if args.story_batch is not None and not 1 <= args.story_batch <= 2000:
        parser.error("story-batch must be between 1 and 2000")
    cutoff = datetime.now(UTC) - timedelta(days=args.days)
    deadline = time.monotonic() + args.max_seconds
    totals = [0, 0]
    for i in range(args.max_batches if args.execute else 1):
        if time.monotonic() >= deadline:
            break
        if args.execute and shutil.disk_usage("/app").free < 2 * 1024**3:
            print("RETENTION_STOP low disk headroom", flush=True)
            return 1
        with SessionLocal.begin() as db:
            counts = purge_batch(db, cutoff=cutoff, batch=args.batch, execute=args.execute, story_batch=args.story_batch)
        totals = [a + b for a, b in zip(totals, counts)]
        print(f"RETENTION batch={i+1} execute={args.execute} cutoff={cutoff.isoformat()} stories={counts[0]} articles={counts[1]}", flush=True)
        if not any(counts):
            break
        if args.execute:
            time.sleep(0.5)
    print(f"RETENTION_DONE execute={args.execute} stories={totals[0]} articles={totals[1]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
