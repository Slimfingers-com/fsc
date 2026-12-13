"""Bounded pending-only agency discovery for recent editorial candidates."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.agency_provenance import detect_agency_dateline, detect_agency_provenance
from app.enums.source_dependency import ArticleProvenanceDetectionMethod, ArticleProvenanceKind
from app.models.article import Article
from app.models.feed import Feed
from app.models.source import Source
from app.models.source_dependency import ArticleProvenance
from app.models.story import Story, StoryArticle
from app.services.editorial_analysis import candidate_ids
from app.repositories.source_dependency import SourceDependencyRepository


@dataclass
class DiscoveryResult:
    scanned: int = 0
    proposed: int = 0
    persisted: int = 0
    existing: int = 0
    unresolved_agency: int = 0
    conflicting_credit: int = 0


def discover_editorial_agencies(db: Session, *, apply: bool = False,
                               story_limit: int = 16, article_limit: int = 300) -> DiscoveryResult:
    if not 1 <= story_limit <= 20 or not 1 <= article_limit <= 500:
        raise ValueError("editorial agency discovery bounds exceeded")
    stories = candidate_ids(db, limit=story_limit)
    result = DiscoveryResult()
    if not stories:
        return result
    rows = db.execute(
        select(Article, Source)
        .join(Feed, Feed.id == Article.feed_id)
        .join(Source, Source.id == Feed.source_id)
        .join(StoryArticle, StoryArticle.article_id == Article.id)
        .join(Story, Story.id == StoryArticle.story_id)
        .where(
            Story.id.in_(stories), Story.deleted_at.is_(None),
            StoryArticle.deleted_at.is_(None),
            StoryArticle.article_time >= datetime.now(UTC) - timedelta(days=7),
            Article.deleted_at.is_(None), Feed.deleted_at.is_(None), Feed.active.is_(True),
            Source.deleted_at.is_(None), Source.active.is_(True),
        )
        .order_by(StoryArticle.article_time.desc(), Article.id)
        .limit(article_limit)
    ).all()
    # Canonical active agency sources only. Existing manual/automatic decisions
    # (including rejection) are never overwritten.
    existing = set(db.execute(select(
        ArticleProvenance.article_id, ArticleProvenance.upstream_source_id,
    ).where(ArticleProvenance.deleted_at.is_(None),
            ArticleProvenance.article_id.in_([a.id for a, _ in rows]))).all())
    sources = {}
    repository = SourceDependencyRepository()
    seen = set()
    for article, publisher in rows:
        if article.id in seen:
            continue
        seen.add(article.id)
        result.scanned += 1
        byline = detect_agency_provenance(author=article.author, provider=None)
        dateline = detect_agency_dateline(article.normalized_text)
        if byline and dateline and byline.source_slug != dateline:
            result.conflicting_credit += 1
            continue
        slug = byline.source_slug if byline else dateline
        if slug is None or slug == publisher.slug:
            continue
        if slug not in sources:
            sources[slug] = db.scalar(select(Source).where(
                Source.slug == slug, Source.active.is_(True), Source.deleted_at.is_(None),
            ))
        agency = sources[slug]
        if agency is None:
            result.unresolved_agency += 1
            continue
        if agency.id == publisher.id:
            continue
        if (article.id, agency.id) in existing:
            result.existing += 1
            continue
        result.proposed += 1
        if not apply:
            continue
        inserted = repository.add_pending_article_provenance_candidate(
            db, article_id=article.id, upstream_source_id=agency.id,
            relation_kind=ArticleProvenanceKind.SUPPLIED_BY,
            confidence=byline.confidence if byline else 0.90,
            detection_method=(byline.detection_method if byline
                              else ArticleProvenanceDetectionMethod.OTHER),
            notes=("Explicit agency byline: " + byline.evidence[:200] if byline
                   else "Explicit agency dateline at start of stored article; review required."),
        )
        result.persisted += int(inserted)
    return result
