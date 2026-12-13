from copy import deepcopy
from uuid import uuid4

import pytest

from app.services.editorial_analysis import (
    CitedText, EditorialDraft, EditorialInput, OriginalClaim, OriginalReport,
    Perspective, candidate_ids, evaluate_draft, load_editorial_input, review_digest,
)
from app.services.editorial_shadow import select_prompt_input
from tests.coverage_helpers import build_complete_analysis_story


def fixture():
    reports, claims = [], []
    for index in range(8):
        reports.append(OriginalReport(
            article_id=f"a{index}", source_id=f"s{index}",
            source_name=f"Medium {index}", country="DE" if index % 2 else "GB",
            language="de" if index % 2 else "en",
            title=f"Report {index}", url=f"https://example.org/{index}",
            confirmation_role="editorial", independence_key=f"family{index % 5}",
        ))
        claims.append(OriginalClaim(
            claim_id=f"c{index}", article_id=f"a{index}",
            group_id=f"g{index % 2}", text="Original statement",
            attributed_holders=[], evidence=[],
        ))
    source = EditorialInput(story_id=str(uuid4()), generations={"coverage": "1"},
                            reports=reports, claims=claims)
    draft = EditorialDraft(
        language="de", is_debate=True, selection_reason="Verschiedene Positionen",
        title="Debatte", summary=[CitedText(text="Zusammenfassung",
                                           claim_ids=[c.claim_id for c in claims])],
        common_ground=[CitedText(text="Gemeinsamkeit", claim_ids=["c0", "c2"])],
        perspectives=[
            Perspective(actor="A", position="Position eins", claim_ids=["c0"]),
            Perspective(actor="B", position="Position zwei", claim_ids=["c1"]),
        ],
        differences=[], open_questions=[], international_comparison=[],
    )
    return source, draft


def test_international_draft_requires_independent_review():
    source, draft = fixture()
    decision = evaluate_draft(source, draft)
    assert decision.independent_media == 5
    assert decision.original_reports == 8
    assert decision.reasons == ["semantic_review_required"]
    assert evaluate_draft(source, draft, trusted_review_digest=decision.review_digest).eligible
    draft.title = "Geändert"
    assert not evaluate_draft(source, draft, trusted_review_digest=decision.review_digest).eligible


@pytest.mark.parametrize("change,reason", [
    ("same_family", "insufficient_independent_media"),
    ("advocacy", "insufficient_independent_media"),
    ("duplicate_report", "insufficient_original_reports"),
    ("unknown_claim", "unknown_citation"),
    ("same_position", "insufficient_distinct_perspectives"),
    ("same_group", "insufficient_distinct_perspectives"),
    ("routine", "not_a_debate"),
    ("not_german", "not_german"),
    ("uncited", "uncited_or_empty_section"),
])
def test_gate_fail_closed(change, reason):
    source, draft = fixture()
    if change == "same_family":
        for report in source.reports:
            report.independence_key = "one"
    elif change == "advocacy":
        for report in source.reports:
            report.confirmation_role = "advocacy"
    elif change == "duplicate_report":
        source.reports[0].url = source.reports[1].url
    elif change == "unknown_claim":
        draft.summary[0].claim_ids.append("invented")
    elif change == "same_position":
        draft.perspectives[1].position = draft.perspectives[0].position
    elif change == "same_group":
        draft.perspectives[1].claim_ids = ["c2"]
    elif change == "routine":
        draft.is_debate = False
    elif change == "not_german":
        draft.language = "en"
    elif change == "uncited":
        draft.summary[0].claim_ids = []
    decision = evaluate_draft(source, draft, trusted_review_digest=review_digest(source, draft))
    assert not decision.eligible
    assert reason in decision.reasons


def test_prompt_input_is_bounded_and_keeps_source_families():
    source, _ = fixture()
    for index in range(30):
        claim = deepcopy(source.claims[0])
        claim.claim_id = f"extra{index}"
        claim.text = "X" * 1000
        source.claims.append(claim)
    selected = select_prompt_input(source, max_characters=6000)
    assert len(selected.model_dump_json()) <= 6000
    assert len({r.independence_key for r in selected.reports}) == 5
    assert len(selected.claims) < len(source.claims)
    assert {c.article_id for c in selected.claims} == {r.article_id for r in selected.reports}


def test_small_current_story_not_candidate(db):
    from app.api.story_analysis import service
    data = build_complete_analysis_story(db)
    story_id = data["story"].id
    assert story_id not in candidate_ids(db)
    assert load_editorial_input(db, story_id=story_id, service=service) is None
