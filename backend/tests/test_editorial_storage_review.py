from copy import deepcopy

import pytest
from sqlalchemy import delete, func, select

from app.models.editorial import EditorialAssessment, EditorialGeneration
from app.models.story import Story
from app.services.editorial_analysis import evaluate_draft
from app.services.editorial_review import (
    GLOBAL_CHECKS, ReviewReport, assess_shadow, review_blocks, review_passes,
)
from app.services.editorial_storage import (
    generation_is_current, save_assessment, save_generation, selected_matches_current,
)
from tests.test_editorial_analysis import fixture


def passing_report(draft):
    check = {"verdict": "pass", "reason": "supported by the cited evidence"}
    return ReviewReport.model_validate({
        **{key: check for key in GLOBAL_CHECKS},
        "blocks": [{"block_id": key, **check} for key in review_blocks(draft)],
    })


def test_review_requires_all_blocks_and_checks():
    _, draft = fixture()
    report = passing_report(draft)
    assert review_passes(draft, report)
    report.blocks.pop()
    assert not review_passes(draft, report)
    report = passing_report(draft)
    report.blocks.append(deepcopy(report.blocks[0]))
    assert not review_passes(draft, report)
    report = passing_report(draft)
    report.same_event.verdict = "uncertain"
    assert not review_passes(draft, report)
    report = passing_report(draft)
    report.blocks[0].reason = " "
    assert not review_passes(draft, report)


def test_review_is_one_bounded_advisory_call(monkeypatch):
    source, draft = fixture()
    report = passing_report(draft)
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": "completed", "output": [
                {"type": "message", "content": [
                    {"type": "output_text", "text": report.model_dump_json()}
                ]}], "usage": {"total_tokens": 23}}

    def post(url, **kwargs):
        calls.append(kwargs["json"])
        return Response()

    monkeypatch.setattr("app.services.editorial_review.httpx.post", post)
    result, usage = assess_shadow(source, draft, api_key="test-key", model="test-model")
    assert result == report and usage["total_tokens"] == 23
    assert len(calls) == 1 and calls[0]["store"] is False
    assert not evaluate_draft(source, draft).eligible
    draft.is_debate = False
    with pytest.raises(ValueError, match="structural gate"):
        assess_shadow(source, draft, api_key="test-key", model="test-model")
    assert len(calls) == 1


def test_storage_is_versioned_current_and_unpublished(db):
    source, draft = fixture()
    story = Story(language_code="mul")
    db.add(story)
    db.flush()
    source.story_id = str(story.id)
    kwargs = dict(current=source, selected=source, draft=draft,
                  provider="test", model="generator", usage={})
    row = save_generation(db, **kwargs)
    assert row.id == save_generation(db, **kwargs).id
    assert generation_is_current(row, source)
    assert row.decision["eligible"] is False
    assessment = save_assessment(db, row=row, current=source,
                                 report=passing_report(draft), model="reviewer", usage={})
    assert assessment.passed and assessment.review_digest == row.draft_digest
    assert row.decision["eligible"] is False
    new_source = deepcopy(source)
    new_source.generations["coverage"] = "2"
    assert not generation_is_current(row, new_source)
    with pytest.raises(ValueError, match="stale"):
        save_assessment(db, row=row, current=new_source, report=passing_report(draft),
                        model="reviewer", usage={})
    new_draft = deepcopy(draft)
    new_draft.title = "Neu"
    second = save_generation(db, **{**kwargs, "draft": new_draft})
    assert second.id != row.id
    # Retention physically deletes expired stories; all editorial rows follow.
    db.execute(delete(Story).where(Story.id == story.id))
    assert db.scalar(select(func.count()).select_from(EditorialGeneration)) == 0
    assert db.scalar(select(func.count()).select_from(EditorialAssessment)) == 0


def test_selection_rejects_tampered_and_duplicate_originals():
    source, _ = fixture()
    chosen = deepcopy(source)
    assert selected_matches_current(chosen, source)
    chosen.claims[0].text = "invented"
    assert not selected_matches_current(chosen, source)
    chosen = deepcopy(source)
    chosen.reports.append(deepcopy(chosen.reports[0]))
    assert not selected_matches_current(chosen, source)
    chosen = deepcopy(source)
    chosen.claims.pop()
    assert not selected_matches_current(chosen, source)


def test_internal_ids_are_not_public_text():
    source, draft = fixture()
    draft.selection_reason += " 08348428-eff6-4ee2-a0fa-9a1efec9d76d"
    assert "internal_identifier_in_visible_text" in evaluate_draft(source, draft).reasons


def test_explicit_revision_preserves_exact_source_and_never_approves(monkeypatch):
    from app.services.editorial_revision import revise_shadow

    source, draft = fixture()
    report = passing_report(draft)
    report.same_event.verdict = "uncertain"
    updated = deepcopy(draft)
    updated.title = "Überarbeitet"
    requests = []

    def request(input_source, **kwargs):
        requests.append((input_source.model_dump(mode="json"), kwargs))
        return updated, {"total_tokens": 15}

    monkeypatch.setattr("app.services.editorial_revision._request_draft", request)
    result, usage = revise_shadow(source, draft, report, api_key="test-key", model="test-model")
    assert result == updated and usage["total_tokens"] == 15
    assert len(requests) == 1
    assert requests[0][0] == source.model_dump(mode="json")
    assert requests[0][1]["previous_draft"] == draft
    assert not evaluate_draft(source, result).eligible
    with pytest.raises(ValueError, match="does not need revision"):
        revise_shadow(source, draft, passing_report(draft), api_key="test-key", model="test-model")
    assert len(requests) == 1
