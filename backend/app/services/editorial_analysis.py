"""International editorial analysis foundation; no public publication side effects.

Counts come from cited original reports and the existing provenance resolver,
never from a model's self-reported source counts or political classifications.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.enums.confirmation_role import ConfirmationRole
from app.models.coverage import StoryCoverageSummary
from app.models.story import Story, StoryArticle
from app.services.story_analysis import StoryAnalysisService
from app.services.editorial_provenance import unresolved_source_dependencies


MIN_INDEPENDENT_MEDIA = 5
MIN_ORIGINAL_REPORTS = 8
MIN_PERSPECTIVES = 2


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OriginalReport(StrictModel):
    article_id: str
    source_id: str
    source_name: str
    country: str | None
    language: str | None
    title: str
    url: str
    confirmation_role: str
    independence_key: str
    dependency_warnings: list[str] = Field(default_factory=list)


class OriginalClaim(StrictModel):
    claim_id: str
    article_id: str
    group_id: str
    text: str
    attributed_holders: list[str]
    evidence: list[str]


class EditorialInput(StrictModel):
    story_id: str
    generations: dict[str, str]
    reports: list[OriginalReport]
    claims: list[OriginalClaim]


class CitedText(StrictModel):
    text: str
    claim_ids: list[str]


class Perspective(StrictModel):
    actor: str
    position: str
    claim_ids: list[str]


class EditorialDraft(StrictModel):
    language: str
    is_debate: bool
    selection_reason: str
    title: str
    summary: list[CitedText]
    common_ground: list[CitedText]
    perspectives: list[Perspective]
    differences: list[CitedText]
    open_questions: list[CitedText]
    international_comparison: list[CitedText]


class PublicationDecision(StrictModel):
    eligible: bool
    independent_media: int
    original_reports: int
    distinct_perspective_candidates: int
    reasons: list[str]
    review_digest: str


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()


def review_digest(source: EditorialInput, draft: EditorialDraft) -> str:
    return _digest([source.model_dump(mode="json"), draft.model_dump(mode="json")])


def _valid_url(value: str | None) -> bool:
    if not value:
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False


def candidate_ids(
    db: Session, *, limit: int = 20, recent_days: int = 7,
    min_media: int = MIN_INDEPENDENT_MEDIA, min_reports: int = MIN_ORIGINAL_REPORTS,
) -> list[UUID]:
    """Cheap quantitative prefilter, not a publication decision.

    No German-source requirement. Domestic and international original reports
    are equally eligible. Coverage counts can include expert analysis; the
    final gate independently checks cited editorial media only.
    """
    if not 1 <= limit <= 100 or not 1 <= recent_days <= 30:
        raise ValueError("invalid candidate bounds")
    if min_media < MIN_INDEPENDENT_MEDIA or min_reports < MIN_ORIGINAL_REPORTS:
        raise ValueError("candidate minima cannot be lowered")
    cutoff = datetime.now(UTC) - timedelta(days=recent_days)
    summary = StoryCoverageSummary
    return list(db.scalars(
        select(summary.story_id)
        .join(Story, Story.id == summary.story_id)
        .where(
            Story.deleted_at.is_(None),
            summary.deleted_at.is_(None),
            summary.independent_content_source_count >= min_media,
            summary.article_count >= min_reports,
            exists(select(StoryArticle.id).where(
                StoryArticle.story_id == Story.id,
                StoryArticle.deleted_at.is_(None),
                StoryArticle.article_time >= cutoff,
            )),
        )
        .order_by(
            summary.independent_content_source_count.desc(),
            summary.article_count.desc(),
            summary.analyzed_at.desc(),
            summary.story_id,
        )
        .limit(limit)
    ).all())


def load_editorial_input(
    db: Session, *, story_id: UUID, service: StoryAnalysisService
) -> EditorialInput | None:
    current = service.load_with_snapshot(db, story_id=story_id)
    if current is None:
        return None
    analysis, snapshot = current
    if (analysis.coverage.independent_content_source_count < MIN_INDEPENDENT_MEDIA
            or analysis.coverage.article_count < MIN_ORIGINAL_REPORTS):
        return None
    # Reuse the same verified agency/broadcaster/ownership resolution as
    # coverage; do not introduce a second notion of source independence.
    coverage = service.coverage_service
    resolver = coverage._independence_resolver(snapshot)
    keys = coverage._article_independence_keys(snapshot, resolver)
    warnings = unresolved_source_dependencies(db, snapshot.source_rows, keys)
    reports = {}
    for row in snapshot.source_rows:
        article, source = row.article, row.source
        if not _valid_url(article.link):
            continue
        reports[str(article.id)] = OriginalReport(
            article_id=str(article.id), source_id=str(source.id),
            source_name=source.name, country=source.country,
            language=article.language_code, title=article.title or "",
            url=article.link,
            confirmation_role=coverage._enum_value(article.confirmation_role),
            independence_key=keys[article.id],
            dependency_warnings=warnings.get(article.id, []),
        )
    holders: dict[str, set[str]] = {}
    for attribution in snapshot.consensus_snapshot.perspectives:
        if attribution.holder_entity_id is not None and attribution.holder_text:
            holders.setdefault(str(attribution.claim_id), set()).add(
                attribution.holder_text
            )
    claims = {}
    for group in analysis.claim_groups:
        evidence: dict[str, set[str]] = {}
        for item in group.evidence:
            evidence.setdefault(str(item.claim_id), set()).add(item.evidence_text)
        for member in group.members:
            claim_id = str(member.claim_id)
            article_id = str(member.article_id)
            if article_id not in reports or not member.claim_text.strip():
                continue
            claims[claim_id] = OriginalClaim(
                claim_id=claim_id, article_id=article_id, group_id=str(group.id),
                text=member.claim_text,
                attributed_holders=sorted(holders.get(claim_id, set())),
                evidence=sorted(evidence.get(claim_id, set())),
            )
    used = {claim.article_id for claim in claims.values()}
    return EditorialInput(
        story_id=str(story_id),
        generations=analysis.generations.model_dump(mode="json"),
        reports=[reports[key] for key in sorted(used)],
        claims=[claims[key] for key in sorted(claims)],
    )


def cited_media_counts(
    source: EditorialInput, claim_ids: set[str]
) -> tuple[int, int]:
    article_ids = {claim.article_id for claim in source.claims
                   if claim.claim_id in claim_ids}
    # Primary sources and advocacy may provide valuable evidence, but they
    # must not substitute for the agreed minimum of independent media.
    reports = [report for report in source.reports
               if report.article_id in article_ids
               and report.confirmation_role == ConfirmationRole.EDITORIAL.value
               and not report.dependency_warnings
               and _valid_url(report.url)]
    # The same original URL can occur in multiple feeds. Do not inflate
    # independence if conflicting family IDs refer to the identical report.
    # Preserve query parameters (they can identify different articles).
    families: dict[str, str] = {}
    urls: dict[str, str] = {}

    def root(key: str) -> str:
        families.setdefault(key, key)
        while families[key] != key:
            key = families[key]
        return key

    for report in reports:
        parts = urlsplit(report.url)
        canonical = parts._replace(
            scheme=parts.scheme.lower(), netloc=parts.netloc.lower(), fragment=""
        ).geturl()
        previous = urls.setdefault(canonical, report.independence_key)
        left, right = root(previous), root(report.independence_key)
        if left != right:
            families[right] = left
    return len({root(key) for key in families}), len(urls)


def evaluate_draft(
    source: EditorialInput, draft: EditorialDraft, *,
    trusted_review_digest: str | None = None,
) -> PublicationDecision:
    """Fail closed. A trusted semantic review must approve this exact version.

    Structural validation can detect missing citations and duplicate claims,
    but cannot prove a German summary is faithful or two positions genuinely
    differ. The draft generator can never approve its own output.
    """
    reasons: list[str] = []
    digest = review_digest(source, draft)
    if draft.language != "de":
        reasons.append("not_german")
    if not draft.is_debate:
        reasons.append("not_a_debate")
    if not draft.title.strip() or not draft.selection_reason.strip():
        reasons.append("missing_title_or_reason")
    if not draft.summary:
        reasons.append("missing_summary")
    if not (draft.common_ground or draft.differences or draft.international_comparison):
        reasons.append("missing_cross_source_comparison")
    claim_by_id = {claim.claim_id: claim for claim in source.claims}
    cited: set[str] = set()
    blocks = [
        *draft.summary, *draft.common_ground, *draft.differences,
        *draft.open_questions, *draft.international_comparison,
    ]
    for block in blocks:
        if not block.text.strip() or not block.claim_ids:
            reasons.append("uncited_or_empty_section")
        cited.update(block.claim_ids)
    visible_text = [draft.title, draft.selection_reason, *(block.text for block in blocks)]
    for perspective in draft.perspectives:
        visible_text.extend([perspective.actor, perspective.position])
    if any(re.search(r"\b(?:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|CLM\d{4})\b",
                     item, re.IGNORECASE) for item in visible_text):
        reasons.append("internal_identifier_in_visible_text")
    positions: set[str] = set()
    supports: set[frozenset[str]] = set()
    for perspective in draft.perspectives:
        normalized = " ".join(perspective.position.casefold().split())
        if not perspective.actor.strip() or not normalized or not perspective.claim_ids:
            reasons.append("uncited_or_empty_perspective")
            continue
        cited.update(perspective.claim_ids)
        groups = frozenset(claim_by_id[key].group_id for key in perspective.claim_ids
                           if key in claim_by_id)
        if groups and normalized not in positions and groups not in supports:
            positions.add(normalized)
            supports.add(groups)
    if cited - claim_by_id.keys():
        reasons.append("unknown_citation")
    if len(supports) < MIN_PERSPECTIVES:
        reasons.append("insufficient_distinct_perspectives")
    cited_articles = {claim_by_id[cid].article_id for cid in cited if cid in claim_by_id}
    if any(report.dependency_warnings for report in source.reports
           if report.article_id in cited_articles):
        reasons.append("unresolved_source_dependency")
    media, reports = cited_media_counts(source, cited)
    if media < MIN_INDEPENDENT_MEDIA:
        reasons.append("insufficient_independent_media")
    if reports < MIN_ORIGINAL_REPORTS:
        reasons.append("insufficient_original_reports")
    if trusted_review_digest != digest:
        reasons.append("semantic_review_required")
    return PublicationDecision(
        eligible=not reasons, independent_media=media, original_reports=reports,
        distinct_perspective_candidates=len(supports),
        reasons=list(dict.fromkeys(reasons)), review_digest=digest,
    )
