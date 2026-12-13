from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from app.models.story import StoryArticle
from app.services.entity_priority import editorial_entity_priority_article_ids
from tests.test_editorial_semantic_priority import build_candidate


def test_entity_priority_only_recent_active_source_rich_articles(db):
    rich = build_candidate(db)
    small = build_candidate(db, count=2)
    now = datetime.now(UTC)
    for story in (rich, small):
        story["story"].language_code = "en"
        for article in story["articles"]:
            article.language_code = "en"
    inactive, old, excluded = rich["articles"][:3]
    rich["sources"][0].active = False
    membership = db.scalar(select(StoryArticle).where(StoryArticle.article_id == old.id))
    membership.article_time = now - timedelta(days=8)
    db.flush()
    ids = set(editorial_entity_priority_article_ids(
        db, now=now, limit=25, excluded_article_ids={excluded.id},
    ))
    assert ids == {a.id for a in rich["articles"][3:]}
    assert not ids.intersection(a.id for a in small["articles"])
