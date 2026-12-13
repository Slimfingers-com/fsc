"""Conservative editorial source-dependency warnings, not provenance mutations.

Existing verified provenance remains authoritative for family identity.
Unresolved explicit wire credits and unusually long shared narrative leads
must not inflate editorial minima or pass the publication gate. Similarity
is an inspection signal only, never automatic attribution or verification.
"""
from collections import defaultdict
from itertools import combinations
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.agency_provenance import detect_agency_dateline, detect_agency_provenance
from app.models.source import Source
from app.models.source_dependency import ArticleProvenance

LEAD_WORDS = 120
SHINGLE_WORDS = 16
MAX_PAIR_CHECK_ARTICLES = 100


def _lead_shingles(value: str | None) -> set[tuple[str, ...]]:
    # Ignore explicitly quoted material: multiple outlets can independently
    # report the same statement. Never use title overlap alone.
    text = re.sub(r'["“„][^"”\n]{1,800}["”]', ' ', (value or "")[:4000])
    words = re.findall(r"\w+", text.casefold())[:LEAD_WORDS]
    return {tuple(words[i:i+SHINGLE_WORDS])
            for i in range(len(words)-SHINGLE_WORDS+1)}


def unresolved_source_dependencies(
    db: Session, source_rows, keys: dict[UUID, str],
) -> dict[UUID, list[str]]:
    rows = {row.article.id: row for row in source_rows}
    if not rows:
        return {}
    decisions = db.execute(select(
        ArticleProvenance.article_id, ArticleProvenance.upstream_article_id,
        Source.slug, ArticleProvenance.review_status,
    ).join(Source, Source.id == ArticleProvenance.upstream_source_id).where(
        ArticleProvenance.article_id.in_(list(rows)),
        ArticleProvenance.deleted_at.is_(None),
    )).all()
    reviewed_agencies = defaultdict(set)
    rejected_pairs = set()
    warnings = defaultdict(set)
    for aid, upstream_aid, slug, status in decisions:
        value = getattr(status, "value", status)
        if value in ("verified", "rejected"):
            reviewed_agencies[aid].add(slug)
        if value == "rejected" and upstream_aid is not None:
            rejected_pairs.add(frozenset((aid, upstream_aid)))
        if value == "pending":
            warnings[aid].add(f"pending_provenance:{slug}")

    for aid, row in rows.items():
        article = row.article
        metadata = detect_agency_provenance(author=article.author, provider=None)
        agencies = {detect_agency_dateline(article.normalized_text)}
        if metadata:
            agencies.add(metadata.source_slug)
        for slug in agencies - {None, row.source.slug}:
            if slug not in reviewed_agencies[aid]:
                warnings[aid].add(f"unresolved_agency:{slug}")

    # Compare bounded narrative-lead fingerprints. If the story exceeds the
    # pair-check bound, flag the unexamined reports rather than claim they
    # have all been checked for duplicated content.
    ordered = sorted(rows, key=str)
    checked = ordered[:MAX_PAIR_CHECK_ARTICLES]
    for aid in ordered[MAX_PAIR_CHECK_ARTICLES:]:
        warnings[aid].add("dependency_check_deferred")
    shingles = {aid: _lead_shingles(rows[aid].article.normalized_text) for aid in checked}
    for left, right in combinations(checked, 2):
        if keys[left] == keys[right] or frozenset((left, right)) in rejected_pairs:
            continue
        if shingles[left] & shingles[right]:
            warnings[left].add(f"possible_shared_lead:{right}")
            warnings[right].add(f"possible_shared_lead:{left}")
    return {aid: sorted(values) for aid, values in warnings.items() if values}
