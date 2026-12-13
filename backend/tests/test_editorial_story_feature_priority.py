from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from app.analysis.provider import EntityType, TextPart
from app.models.article_processing import ArticleProcessingState
from app.models.entity import ArticleEntity, Entity
from app.models.story import StoryArticle
from app.services.story_feature_priority import recent_feature_article_ids
from tests.test_editorial_semantic_priority import build_candidate


def test_source_rich_memberships_are_refreshed_before_singleton_or_small_story(db):
    rich = build_candidate(db)
    small = build_candidate(db, count=2)
    now = datetime.now(UTC)
    entity = Entity(canonical_name="Berlin", normalized_name="berlin",
                    entity_type=EntityType.LOCATION)
    db.add(entity)
    db.flush()
    targets = [rich["articles"][0], small["articles"][0]]
    for index, article in enumerate(targets):
        article.language_code = "en"
        membership = db.scalar(select(StoryArticle).where(
            StoryArticle.article_id == article.id, StoryArticle.deleted_at.is_(None)
        ))
        membership.article_time = now - timedelta(days=2-index)
        membership.entity_ids = []
        db.add(ArticleEntity(article_id=article.id, entity_id=entity.id,
            mention_text="Berlin", normalized_mention="berlin", entity_type=EntityType.LOCATION,
            text_source=TextPart.TITLE, start_offset=0, end_offset=6, confidence=0.9,
            salience=0.9, extraction_provider="test", extraction_version="1"))
        state = db.scalar(select(ArticleProcessingState).where(
            ArticleProcessingState.article_id == article.id,
            ArticleProcessingState.pipeline == "story_clustering",
            ArticleProcessingState.deleted_at.is_(None)))
        if state is None:
            state = ArticleProcessingState(article_id=article.id, pipeline="story_clustering")
            db.add(state)
        state.processed_input_hash = "a"*64
        state.processed_provider = "test"
        state.processed_provider_version = "1"
        state.processed_configuration_version = "1"
        state.last_processed_at = now - timedelta(days=1, hours=1-index)
    db.flush()
    ids = recent_feature_article_ids(db, now=now, limit=8)
    assert ids[:2] == [a.id for a in targets]
    assert recent_feature_article_ids(db, now=now, limit=1,
          excluded_article_ids={targets[0].id}) == [targets[1].id]
