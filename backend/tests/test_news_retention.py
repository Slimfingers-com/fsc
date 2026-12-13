from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from scripts.purge_expired_news import purge_batch
from tests.coverage_helpers import build_complete_analysis_story


def age_story(db, data, old, *, keep_last_current=False):
    sid = data["story"].id
    db.execute(text("UPDATE stories SET created_at=:old WHERE id=:id"),
               {"old": old, "id": sid})
    articles = data["articles"][:-1] if keep_last_current else data["articles"]
    ids = [a.id for a in articles]
    db.execute(text("UPDATE articles SET created_at=:old, published_at=:old WHERE id=ANY(:ids)"),
               {"old": old, "ids": ids})
    db.execute(text("UPDATE story_articles SET article_time=:old WHERE article_id=ANY(:ids)"),
               {"old": old, "ids": ids})
    db.flush()


def exists(db, table, column, value):
    return bool(db.scalar(text(f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {column}=:id)"), {"id": value}))


def test_expired_story_and_processing_history_removed_but_current_debate_preserved(db):
    expired = build_complete_analysis_story(db, contradictory=True)
    current = build_complete_analysis_story(db)
    now = datetime.now(UTC)
    old = now - timedelta(days=45)
    cutoff = now - timedelta(days=30)
    age_story(db, expired, old)
    age_story(db, current, old, keep_last_current=True)
    old_id = expired["story"].id
    current_id = current["story"].id
    expired_articles = [a.id for a in expired["articles"]]
    current_articles = [a.id for a in current["articles"]]
    source_ids = [s.id for s in expired["sources"] + current["sources"]]
    assert purge_batch(db, cutoff=cutoff, batch=50) == (1, 0)
    assert exists(db, "stories", "id", old_id)
    assert purge_batch(db, cutoff=cutoff, batch=50, execute=True) == (1, len(expired_articles))
    assert not exists(db, "stories", "id", old_id)
    assert not exists(db, "story_processing_runs", "story_id", old_id)
    assert not exists(db, "story_coverage_summaries", "story_id", old_id)
    for aid in expired_articles:
        assert not exists(db, "articles", "id", aid)
        assert not exists(db, "article_processing_runs", "article_id", aid)
        assert not exists(db, "article_claims", "article_id", aid)
    assert exists(db, "stories", "id", current_id)
    assert exists(db, "story_coverage_summaries", "story_id", current_id)
    for aid in current_articles:
        assert exists(db, "articles", "id", aid)
    for sid in source_ids:
        assert exists(db, "sources", "id", sid)
    assert purge_batch(db, cutoff=cutoff, batch=50, execute=True) == (0, 0)


def test_recently_ingested_old_article_is_not_expired(db):
    data = build_complete_analysis_story(db)
    now = datetime.now(UTC)
    old = now - timedelta(days=45)
    age_story(db, data, old)
    aid = data["articles"][0].id
    db.execute(text("UPDATE articles SET created_at=:now WHERE id=:id"), {"now": now, "id": aid})
    assert purge_batch(db, cutoff=now-timedelta(days=30), batch=50, execute=True) == (0, 0)
    assert exists(db, "articles", "id", aid)


def test_upstream_article_remains_available_to_recent_coverage(db):
    expired = build_complete_analysis_story(db)
    current = build_complete_analysis_story(db)
    now = datetime.now(UTC)
    age_story(db, expired, now-timedelta(days=45))
    upstream = expired["articles"][0].id
    db.execute(text("""
        INSERT INTO article_provenance
            (id, article_id, upstream_article_id, upstream_source_id,
             relation_kind, confidence, detection_method, review_status,
             created_at, updated_at)
        VALUES (gen_random_uuid(), :article, :upstream, :source,
                'supplied_by', 1.0, 'manual', 'verified', now(), now())
    """), {"article": current["articles"][0].id, "upstream": upstream,
            "source": expired["sources"][0].id})
    assert purge_batch(db, cutoff=now-timedelta(days=30), batch=50, execute=True) == (1, 1)
    assert exists(db, "articles", "id", upstream)
    assert exists(db, "article_provenance", "upstream_article_id", upstream)


def test_story_batch_is_bounded_independently_of_article_batch(db):
    first = build_complete_analysis_story(db)
    second = build_complete_analysis_story(db)
    now = datetime.now(UTC)
    age_story(db, first, now-timedelta(days=45))
    age_story(db, second, now-timedelta(days=44))
    assert purge_batch(db, cutoff=now-timedelta(days=30), batch=50,
                       story_batch=1, execute=True) == (1, len(first["articles"]))
    assert exists(db, "stories", "id", second["story"].id)
    assert not exists(db, "stories", "id", first["story"].id)
