"""Read-only cross-language false-split candidate audit using stored claim vectors.

The scores are retrieval signals, not merge decisions. No API requests, no
article embedding backfill, and no mutations of Story or Article state.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, replace
from uuid import UUID
from types import SimpleNamespace
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.core.settings import settings
from app.db.session import SessionLocal
from app.semantic.provider import cosine_similarity
from app.models.article import Article
from app.models.source import Source
from app.repositories.source_dependency import SourceDependencyRepository
from app.services.source_independence import SourceIndependenceResolver
from app.services.editorial_provenance import unresolved_source_dependencies


@dataclass(frozen=True)
class Sample:
    story_id: str
    story_language: str
    article_id: str
    source_id: str
    language: str
    article_time: datetime
    title: str
    claim_id: str
    group_id: str
    claim: str
    model: str
    vector: tuple[float, ...]
    family_key: str | None = None
    dependency_warnings: tuple[str, ...] = ()


def ranked_matches(
    left: list[Sample], right: list[Sample], *, window_hours: int = 48,
    distinct_families_only: bool = False,
) -> list[tuple[float, Sample, Sample]]:
    """Disjoint source/article/group matches; repeated wire copies are not proof."""
    scores = []
    for a in left:
        for b in right:
            if a.language == b.language or a.model != b.model:
                continue
            if distinct_families_only and (not a.family_key or not b.family_key
                    or a.family_key == b.family_key
                    or a.dependency_warnings or b.dependency_warnings):
                continue
            if len(a.vector) != len(b.vector) or not a.vector:
                continue
            if abs(a.article_time - b.article_time) > timedelta(hours=window_hours):
                continue
            score = cosine_similarity(a.vector, b.vector)
            if score > 0:
                scores.append((score, a, b))
    scores.sort(key=lambda item: (-item[0], item[1].claim_id, item[2].claim_id))
    selected = []
    used_left: set[tuple[str, str]] = set()
    used_right: set[tuple[str, str]] = set()
    used_families: set[str] = set()
    for score, a, b in scores:
        keys_a = {("article", a.article_id), ("source", a.source_id), ("group", a.group_id)}
        keys_b = {("article", b.article_id), ("source", b.source_id), ("group", b.group_id)}
        if keys_a & used_left or keys_b & used_right:
            continue
        families = {a.family_key, b.family_key} - {None}
        if distinct_families_only and families & used_families:
            continue
        used_families.update(families)
        selected.append((score, a, b))
        used_left.update(keys_a)
        used_right.update(keys_b)
        if len(selected) == 3:
            break
    return selected


SAMPLE_SQL = """
WITH recent AS (
    SELECT s.id, s.language_code, c.independent_content_source_count,
           c.article_count, c.analyzed_at
    FROM stories s
    JOIN story_coverage_summaries c ON c.story_id=s.id AND c.deleted_at IS NULL
    WHERE s.deleted_at IS NULL
      AND s.language_code IN ('de','en','mul')
      AND c.independent_content_source_count >= 3
      AND EXISTS (
          SELECT 1 FROM story_articles sa WHERE sa.story_id=s.id
          AND sa.deleted_at IS NULL AND sa.article_time >= :cutoff
      )
), ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY language_code
        ORDER BY independent_content_source_count DESC,
                 article_count DESC, analyzed_at DESC, id
    ) AS sample_rank
    FROM recent
)
SELECT r.id AS story_id, r.language_code AS story_language, q.*
FROM ranked r
JOIN LATERAL (
    SELECT *
    FROM (
        SELECT candidates.*,
               row_number() OVER (
                   PARTITION BY language
                   ORDER BY source_rank, confidence DESC, article_time DESC, claim_id
               ) AS language_rank
        FROM (
            SELECT distinct_groups.*,
                   row_number() OVER (
                       PARTITION BY language, source_id
                       ORDER BY confidence DESC, article_time DESC, claim_id
                   ) AS source_rank
            FROM (
            SELECT DISTINCT ON (a.language_code, f.source_id, g.id)
                a.id AS article_id, f.source_id, a.language_code AS language,
                sa.article_time, a.title, ac.id AS claim_id, g.id AS group_id,
                ac.claim_text AS claim, ac.semantic_model AS model,
                ac.semantic_embedding AS vector, ac.confidence
            FROM story_articles sa
            JOIN articles a ON a.id=sa.article_id
            JOIN feeds f ON f.id=a.feed_id
            JOIN sources src ON src.id=f.source_id
            JOIN article_claims ac ON ac.article_id=a.id
            JOIN story_claim_group_members gm ON gm.claim_id=ac.id
                 AND gm.deleted_at IS NULL
            JOIN story_claim_groups g ON g.id=gm.group_id
                 AND g.story_id=sa.story_id AND g.deleted_at IS NULL
            WHERE sa.story_id=r.id AND sa.deleted_at IS NULL
              AND a.deleted_at IS NULL AND a.normalized_at IS NOT NULL
              AND f.active AND f.deleted_at IS NULL
              AND src.active AND src.deleted_at IS NULL
              AND a.language_code IN ('de','en')
              AND ac.deleted_at IS NULL AND ac.semantic_model=:model
              AND ac.semantic_embedding IS NOT NULL
              AND ac.semantic_input_hash = ac.claim_hash
              AND sa.article_time >= :cutoff
            ORDER BY a.language_code, f.source_id, g.id, ac.confidence DESC,
                     sa.article_time DESC, ac.id
            ) distinct_groups
        ) candidates
        WHERE source_rank <= 3
    ) language_ranked
    WHERE language_rank <= :claims_per_language
) q ON TRUE
WHERE r.sample_rank <= :stories_per_language
ORDER BY r.language_code, r.sample_rank, q.language, q.language_rank
"""


def load_samples(*, days: int, stories_per_language: int, claims_per_language: int):
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = '45s'"))
        rows = db.execute(text(SAMPLE_SQL), {
            "cutoff": datetime.now(UTC) - timedelta(days=days),
            "model": settings.semantic_embedding_model,
            "stories_per_language": stories_per_language,
            "claims_per_language": claims_per_language,
        }).mappings()
        samples = [Sample(
            story_id=str(r["story_id"]), story_language=r["story_language"],
            article_id=str(r["article_id"]), source_id=str(r["source_id"]),
            language=r["language"], article_time=r["article_time"],
            title=r["title"] or "", claim_id=str(r["claim_id"]),
            group_id=str(r["group_id"]), claim=r["claim"], model=r["model"],
            vector=tuple(r["vector"]),
        ) for r in rows]
        return annotate_families(db, samples)


def annotate_families(db, samples: list[Sample]) -> list[Sample]:
    if not samples:
        return []
    repository = SourceDependencyRepository()
    article_ids = {UUID(sample.article_id) for sample in samples}
    source_ids = {UUID(sample.source_id) for sample in samples}
    provenance = repository.load_verified_article_provenance(db, article_ids=list(article_ids))
    source_ids.update(item.upstream_source_id for item in provenance)
    relations = repository.load_independence_relations(db, seed_source_ids=source_ids)
    resolver = SourceIndependenceResolver(relations=tuple(relations), provenance=tuple(provenance))
    keys = resolver.article_component_keys(articles=tuple({
        (UUID(s.article_id), UUID(s.source_id), s.article_time) for s in samples
    }))
    articles = {a.id: a for a in db.scalars(select(Article).where(Article.id.in_(article_ids)))}
    sources = {r.id: r for r in db.scalars(select(Source).where(Source.id.in_(source_ids)))}
    # The warning helper uses bounded per-story narrative comparisons and the
    # same explicit credit/pending provenance rules as editorial selection.
    warnings = {}
    groups = {}
    for sample in samples:
        aid, sid = UUID(sample.article_id), UUID(sample.source_id)
        if aid in articles and sid in sources:
            groups.setdefault(sample.story_id, {})[aid] = SimpleNamespace(article=articles[aid], source=sources[sid])
    for rows in groups.values():
        warnings.update(unresolved_source_dependencies(db, rows.values(), keys))
    return [replace(s, family_key=keys.get(UUID(s.article_id)),
                    dependency_warnings=tuple(warnings.get(UUID(s.article_id), [])))
            for s in samples]


def audit(samples: list[Sample], *, minimum_score: float, limit: int) -> dict:
    by_story: dict[str, list[Sample]] = {}
    for sample in samples:
        by_story.setdefault(sample.story_id, []).append(sample)
    german = [items for items in by_story.values() if items[0].story_language == "de"]
    english = [items for items in by_story.values() if items[0].story_language == "en"]
    multilingual = [items for items in by_story.values() if items[0].story_language == "mul"]

    def serialize(matches):
        return [{
            "similarity": round(score, 4),
            "left": {"story_id": a.story_id, "article_id": a.article_id,
                     "source_id": a.source_id, "title": a.title, "claim": a.claim,
                     "family_key": a.family_key, "dependency_warnings": list(a.dependency_warnings)},
            "right": {"story_id": b.story_id, "article_id": b.article_id,
                      "source_id": b.source_id, "title": b.title, "claim": b.claim,
                      "family_key": b.family_key, "dependency_warnings": list(b.dependency_warnings)},
        } for score, a, b in matches]

    candidate_pairs = []
    family_candidates = []
    for left in german:
        for right in english:
            matches = ranked_matches(left, right)
            if not matches or matches[0][0] < minimum_score:
                continue
            # Prefer two independently sampled claim pairs over one strong
            # match. A high score alone does not establish a shared event.
            rank = (sum(score >= minimum_score for score, _, _ in matches),
                    matches[0][0])
            candidate_pairs.append((rank, matches))
            independent = ranked_matches(left, right, distinct_families_only=True)
            if independent and independent[0][0] >= minimum_score:
                rank = (sum(score >= minimum_score for score, _, _ in independent), independent[0][0])
                family_candidates.append((rank, independent))
    candidate_pairs.sort(key=lambda item: item[0], reverse=True)
    family_candidates.sort(key=lambda item: item[0], reverse=True)
    controls = []
    for items in multilingual:
        matches = ranked_matches(
            [x for x in items if x.language == "de"],
            [x for x in items if x.language == "en"],
        )
        if matches:
            controls.append(serialize(matches))
    return {
        "shadow_only": True, "minimum_retrieval_score": minimum_score,
        "sampled_stories": {"de": len(german), "en": len(english), "mul": len(multilingual)},
        "sampled_claims": len(samples),
        "cross_language_pairs_above_threshold": len(candidate_pairs),
        "known_distinct_family_pairs_above_threshold": len(family_candidates),
        "known_distinct_family_review_candidates": [serialize(matches) for _, matches in family_candidates[:limit]],
        "existing_multilingual_cluster_controls_not_ground_truth": controls,
        "review_candidates": [serialize(matches) for _, matches in candidate_pairs[:limit]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--stories-per-language", type=int, default=15)
    parser.add_argument("--claims-per-language", type=int, default=12)
    parser.add_argument("--minimum-score", type=float, default=0.60)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if not (1 <= args.days <= 7 and 1 <= args.stories_per_language <= 30
            and 2 <= args.claims_per_language <= 12
            and 0 <= args.minimum_score <= 1 and 1 <= args.limit <= 50):
        parser.error("audit bounds exceeded")
    samples = load_samples(days=args.days, stories_per_language=args.stories_per_language,
                           claims_per_language=args.claims_per_language)
    print(json.dumps(audit(samples, minimum_score=args.minimum_score, limit=args.limit),
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
