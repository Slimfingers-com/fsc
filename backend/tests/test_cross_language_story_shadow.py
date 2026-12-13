from dataclasses import replace
from datetime import UTC, datetime, timedelta

from scripts.audit_cross_language_story_pairs import Sample, audit, ranked_matches


def sample(key, language, vector=(1.0, 0.0), **kwargs):
    base = Sample(
        story_id=language, story_language=language, article_id=key,
        source_id=key, language=language, article_time=datetime.now(UTC),
        title=key, claim_id=key, group_id=key, claim=key,
        model="model", vector=vector,
    )
    return replace(base, **kwargs)


def test_multiple_matches_must_use_distinct_sources_articles_and_groups():
    left = [
        sample("a", "de"), sample("b", "de", (0.0, 1.0)),
        sample("duplicate", "de", source_id="a"),
    ]
    right = [
        sample("c", "en"), sample("d", "en", (0.0, 1.0)),
        sample("duplicate-en", "en", group_id="c"),
    ]
    matches = ranked_matches(left, right)
    assert len(matches) == 2
    assert all(score == 1 for score, _, _ in matches)


def test_invalid_cross_language_pairs_ignored():
    a = sample("a", "de")
    assert not ranked_matches([a], [sample("b", "de")])
    assert not ranked_matches([a], [sample("b", "en", model="other")])
    assert not ranked_matches([a], [sample("b", "en", (1.0,))])
    assert not ranked_matches([a], [
        sample("b", "en", article_time=a.article_time - timedelta(days=3))
    ])


def test_audit_ranks_candidates_and_never_calls_them_merges():
    samples = [sample("a", "de"), sample("b", "en")]
    output = audit(samples, minimum_score=0.6, limit=1)
    assert output["shadow_only"]
    assert output["cross_language_pairs_above_threshold"] == 1
    assert output["review_candidates"][0][0]["similarity"] == 1


def test_sql_sample_allows_multiple_distinct_groups_per_source_with_round_robin():
    from scripts.audit_cross_language_story_pairs import SAMPLE_SQL
    assert "DISTINCT ON (a.language_code, f.source_id, g.id)" in SAMPLE_SQL
    assert "PARTITION BY language, source_id" in SAMPLE_SQL
    assert "ORDER BY source_rank, confidence DESC" in SAMPLE_SQL
    assert "WHERE source_rank <= 3" in SAMPLE_SQL
    assert "ac.semantic_input_hash = ac.claim_hash" in SAMPLE_SQL


def test_family_aware_audit_does_not_count_syndication_or_unresolved_sources():
    a = sample("a", "de", family_key="wire")
    b = sample("b", "en", family_key="wire")
    assert ranked_matches([a], [b])
    assert not ranked_matches([a], [b], distinct_families_only=True)
    b = replace(b, family_key="editorial-b", dependency_warnings=("pending_provenance:wire",))
    assert not ranked_matches([a], [b], distinct_families_only=True)
    b = replace(b, dependency_warnings=())
    c = sample("c", "de", family_key="editorial-b")
    d = sample("d", "en", family_key="editorial-d")
    matches = ranked_matches([a, c], [b, d], distinct_families_only=True)
    assert len(matches) == 1
    output = audit([a, b], minimum_score=0.6, limit=1)
    assert output["cross_language_pairs_above_threshold"] == 1
    assert output["known_distinct_family_pairs_above_threshold"] == 1
    assert audit([a, replace(b, family_key="wire")], minimum_score=0.6, limit=1)["known_distinct_family_pairs_above_threshold"] == 0
