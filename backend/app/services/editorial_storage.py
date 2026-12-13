"""Persistence for shadow generations and advisory reviews; no publication side effects."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.editorial import EditorialAssessment, EditorialGeneration
from app.services.editorial_analysis import (
    EditorialDraft, EditorialInput, _digest, evaluate_draft, review_digest,
)
from app.services.editorial_review import ReviewReport, assessment_record


def input_digest(source: EditorialInput) -> str:
    # Preserve the input content, but not arbitrary list ordering.
    data = source.model_dump(mode="json")
    data["reports"].sort(key=lambda row: row["article_id"])
    data["claims"].sort(key=lambda row: row["claim_id"])
    return _digest(data)


def selected_matches_current(selected: EditorialInput, current: EditorialInput) -> bool:
    if selected.story_id != current.story_id or selected.generations != current.generations:
        return False
    reports = {r.article_id: r for r in current.reports}
    claims = {c.claim_id: c for c in current.claims}
    selected_reports = {r.article_id for r in selected.reports}
    selected_claims = {c.claim_id for c in selected.claims}
    return (
        len(selected_reports) == len(selected.reports)
        and len(selected_claims) == len(selected.claims)
        and bool(selected_reports)
        and selected_reports == {c.article_id for c in selected.claims}
        and all(reports.get(r.article_id) == r for r in selected.reports)
        and all(claims.get(c.claim_id) == c for c in selected.claims)
    )


def generation_is_current(row: EditorialGeneration, current: EditorialInput | None) -> bool:
    if current is None or row.deleted_at is not None:
        return False
    selected = EditorialInput.model_validate(row.selected_input)
    draft = EditorialDraft.model_validate(row.draft)
    return (
        str(row.story_id) == current.story_id
        and input_digest(current) == row.input_digest
        and selected_matches_current(selected, current)
        and review_digest(selected, draft) == row.draft_digest
    )


def save_generation(
    db: Session, *, current: EditorialInput, selected: EditorialInput,
    draft: EditorialDraft, provider: str, model: str, usage: dict,
) -> EditorialGeneration:
    """Save an exact current selection; repeat imports are idempotent."""
    if not selected_matches_current(selected, current):
        raise ValueError("editorial input is stale or does not match original evidence")
    if len(selected.model_dump_json()) > 60000 or len(draft.model_dump_json()) > 40000:
        raise ValueError("editorial generation exceeds storage bounds")
    if not provider.strip() or not model.strip():
        raise ValueError("generation metadata required")
    decision = evaluate_draft(selected, draft)
    values = {
        "story_id": UUID(current.story_id), "input_digest": input_digest(current),
        "draft_digest": decision.review_digest,
        "selected_input": selected.model_dump(mode="json"),
        "draft": draft.model_dump(mode="json"),
        "decision": decision.model_dump(mode="json"),
        "provider": provider, "model": model, "usage": usage,
    }
    db.execute(insert(EditorialGeneration).values(**values).on_conflict_do_nothing(
        constraint="uq_editorial_generation_version"
    ))
    row = db.scalar(select(EditorialGeneration).where(
        EditorialGeneration.story_id == values["story_id"],
        EditorialGeneration.input_digest == values["input_digest"],
        EditorialGeneration.draft_digest == values["draft_digest"],
    ))
    if row is None or row.deleted_at is not None:
        raise ValueError("editorial generation is unavailable")
    return row


def save_assessment(
    db: Session, *, row: EditorialGeneration, current: EditorialInput,
    report: ReviewReport, model: str, usage: dict, challenge: bool = False,
) -> EditorialAssessment:
    if not generation_is_current(row, current):
        raise ValueError("cannot assess a stale editorial generation")
    source = EditorialInput.model_validate(row.selected_input)
    draft = EditorialDraft.model_validate(row.draft)
    if evaluate_draft(source, draft).reasons != ["semantic_review_required"]:
        raise ValueError("structural gate failed")
    values = assessment_record(source, draft, report, model=model, usage=usage, challenge=challenge)
    result = EditorialAssessment(generation_id=row.id, **values)
    db.add(result)
    db.flush()
    return result
