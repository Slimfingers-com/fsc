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


def test_identical_url_does_not_inflate_independence():
    source, draft = fixture()
    source.reports[0].url = source.reports[1].url + "#fragment"
    for index, report in enumerate(source.reports):
        report.independence_key = str(index % 5)
    decision = evaluate_draft(source, draft)
    assert decision.independent_media == 4
    assert decision.original_reports == 7


def test_shadow_request_is_bounded_and_cannot_self_approve(monkeypatch):
    from app.services.editorial_shadow import generate_shadow, prompt_aliases, _remap_draft

    source, draft = fixture()
    aliases = prompt_aliases(source)
    model_draft = _remap_draft(draft.model_dump(mode="json"), aliases, strict=True)
    import json
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "status": "completed",
                "output": [{"type": "message", "content": [
                    {"type": "output_text", "text": json.dumps(model_draft)}
                ]}],
                "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30},
            }

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr("app.services.editorial_shadow.httpx.post", fake_post)
    selected, result, usage = generate_shadow(
        source, api_key="test-key", model="test-model", max_characters=6000
    )
    assert len(calls) == 1
    request = calls[0][1]["json"]
    assert request["store"] is False
    assert request["text"]["format"]["strict"] is True
    assert request["max_output_tokens"] <= 4000
    assert len(request["input"][1]["content"]) <= 6000
    assert usage["total_tokens"] == 30
    assert result == draft
    schema = request["text"]["format"]["schema"]
    assert schema["$defs"]["CitedText"]["properties"]["claim_ids"]["items"]["enum"] == list(aliases.values())
    assert schema["$defs"]["Perspective"]["properties"]["claim_ids"]["items"]["enum"] == list(aliases.values())
    assert not evaluate_draft(selected, result).eligible


def test_shadow_does_not_spend_on_undersourced_input(monkeypatch):
    from app.services.editorial_shadow import generate_shadow

    source, _ = fixture()
    source.reports = source.reports[:2]

    def unexpected_call(*args, **kwargs):
        pytest.fail("undersourced candidate must not trigger paid generation")

    monkeypatch.setattr("app.services.editorial_shadow.httpx.post", unexpected_call)
    with pytest.raises(ValueError, match="minimum independent report coverage"):
        generate_shadow(source, api_key="test-key", model="test-model")


def test_unknown_model_alias_fails_closed(monkeypatch):
    from app.services.editorial_shadow import generate_shadow, prompt_aliases, _remap_draft
    import json

    source, draft = fixture()
    model_draft = _remap_draft(draft.model_dump(mode="json"), prompt_aliases(source), strict=True)
    model_draft["summary"][0]["claim_ids"] = ["CLM9999"]

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": "completed", "output": [
                {"type": "message", "content": [{"type": "output_text", "text": json.dumps(model_draft)}]}
            ]}

    monkeypatch.setattr("app.services.editorial_shadow.httpx.post", lambda *a, **k: Response())
    with pytest.raises(ValueError, match="unknown provider citation alias"):
        generate_shadow(source, api_key="test-key", model="test-model")


def test_prompt_prefers_explicit_positions_within_reports_without_losing_families():
    from app.services.editorial_retrieval import candidate_signal_score

    source, _ = fixture()
    for claim in source.claims:
        claim.text = "A routine report."
    original_ids = {c.claim_id for c in source.claims}
    position = deepcopy(source.claims[0])
    position.claim_id = "zz-position"
    position.group_id = "position"
    position.text = "The union opposes the proposal and argues it would increase costs."
    position.attributed_holders = ["The union"]
    source.claims.append(position)
    selected = select_prompt_input(source, max_characters=6000)
    article_claims = [c.claim_id for c in selected.claims if c.article_id == position.article_id]
    assert article_claims[0] == position.claim_id
    assert {r.independence_key for r in selected.reports} == {r.independence_key for r in source.reports}
    assert original_ids.issubset({c.claim_id for c in selected.claims})
    assert candidate_signal_score(source) == (1, 1, 1)
    reverse = source.model_copy(update={"reports": list(reversed(source.reports)),
                                       "claims": list(reversed(source.claims))})
    assert select_prompt_input(reverse, max_characters=6000) == selected


def test_retrieval_signal_counts_independent_editorial_families_not_wire_copies():
    from app.services.editorial_retrieval import candidate_signal_score
    source, _ = fixture()
    source.claims[0].text = "Die Gewerkschaft kritisiert den Vorschlag."
    source.claims[5].text = "The union criticizes the proposal."
    source.claims[0].attributed_holders = ["Union"]
    source.claims[5].attributed_holders = ["Union"]
    source.claims[1].text = "Die Regierung unterstützt das Vorhaben."
    source.reports[1].confirmation_role = "primary"
    assert candidate_signal_score(source) == (1, 1, 2)


def test_uncertain_provenance_cannot_inflate_counts_or_pass_publication():
    source, draft = fixture()
    source.reports[0].dependency_warnings = ["unresolved_agency:associated-press"]
    decision = evaluate_draft(source, draft, trusted_review_digest=review_digest(source, draft))
    assert not decision.eligible
    assert "unresolved_source_dependency" in decision.reasons
    assert decision.original_reports == 7
    # Another article in the same family still exists; do not overcollapse it.
    assert decision.independent_media == 5


def test_prompt_excludes_unresolved_provenance_before_spending():
    source, _ = fixture()
    source.reports[0].dependency_warnings = ["unresolved_agency:associated-press"]
    selected = select_prompt_input(source)
    assert source.reports[0].article_id not in {r.article_id for r in selected.reports}
    assert source.claims[0].claim_id not in {c.claim_id for c in selected.claims}
