"""Authenticated internal preview. Never a publication endpoint."""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.sources import require_source_admin
from app.api.story_analysis import service
from app.db.session import get_db
from app.models.editorial import EditorialAssessment, EditorialGeneration
from app.services.editorial_analysis import (
    EditorialDraft, EditorialInput, PublicationDecision, OriginalReport,
    evaluate_draft, load_editorial_input,
)
from app.services.editorial_review import ReviewReport
from app.services.editorial_storage import generation_is_current

router = APIRouter(prefix="/editorial-admin", tags=["editorial-admin"],
                   dependencies=[Depends(require_source_admin)])


class EditorialReviewRead(BaseModel):
    passed: bool
    model: str
    version: str
    created_at: datetime
    report: ReviewReport


class EditorialSummaryRead(BaseModel):
    id: UUID
    story_id: UUID
    title: str
    created_at: datetime
    independent_media: int
    original_reports: int
    perspectives: int
    review_status: str


class EditorialDetailRead(EditorialSummaryRead):
    current: bool
    current_decision: PublicationDecision | None = None
    current_warned_reports: list[OriginalReport] = Field(default_factory=list)
    model: str
    decision: PublicationDecision
    source: EditorialInput
    draft: EditorialDraft
    review: EditorialReviewRead | None


def latest_review(db: Session, row: EditorialGeneration) -> EditorialAssessment | None:
    return db.scalar(select(EditorialAssessment).where(
        EditorialAssessment.generation_id == row.id,
        EditorialAssessment.review_digest == row.draft_digest,
        EditorialAssessment.deleted_at.is_(None),
    ).order_by(EditorialAssessment.created_at.desc(), EditorialAssessment.id.desc()).limit(1))


def summary(row: EditorialGeneration, review: EditorialAssessment | None) -> EditorialSummaryRead:
    decision = PublicationDecision.model_validate(row.decision)
    return EditorialSummaryRead(
        id=row.id, story_id=row.story_id, title=row.draft["title"], created_at=row.created_at,
        independent_media=decision.independent_media, original_reports=decision.original_reports,
        perspectives=decision.distinct_perspective_candidates,
        review_status="not_reviewed" if review is None else ("passed" if review.passed else "failed"),
    )


@router.get("/generations", response_model=list[EditorialSummaryRead])
def list_generations(
    response: Response, limit: int = Query(default=20, ge=1, le=25),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    rows = db.scalars(select(EditorialGeneration).where(
        EditorialGeneration.deleted_at.is_(None),
    ).order_by(EditorialGeneration.created_at.desc(), EditorialGeneration.id.desc()).limit(limit))
    return [summary(row, latest_review(db, row)) for row in rows]


@router.get("/generations/{generation_id}", response_model=EditorialDetailRead)
def get_generation(generation_id: UUID, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    row = db.get(EditorialGeneration, generation_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(404, "Editorial generation not found")
    review = latest_review(db, row)
    current_input = load_editorial_input(db, story_id=row.story_id, service=service)
    draft = EditorialDraft.model_validate(row.draft)
    stored_source = EditorialInput.model_validate(row.selected_input)
    # Diagnostic only: do not attach the historical trusted review digest to
    # current evidence. The persisted input/draft and assessment stay immutable.
    current_decision = evaluate_draft(current_input, draft) if current_input else None
    stored_ids = {report.article_id for report in stored_source.reports}
    warned = [report for report in current_input.reports
              if report.article_id in stored_ids and report.dependency_warnings] if current_input else []
    return EditorialDetailRead(
        **summary(row, review).model_dump(),
        current=generation_is_current(row, current_input), model=row.model,
        current_decision=current_decision, current_warned_reports=warned,
        decision=PublicationDecision.model_validate(row.decision),
        source=stored_source,
        draft=draft,
        review=EditorialReviewRead(
            passed=review.passed, model=review.reviewer_model, version=review.reviewer_version,
            created_at=review.created_at, report=ReviewReport.model_validate(review.report),
        ) if review is not None else None,
    )
