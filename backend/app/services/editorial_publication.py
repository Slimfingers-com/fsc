"""Controlled publication gate, separate from the advisory model assessment.

Bootstrap operator authorizations are intentionally explicit. A future
calibrated automated authorization policy can use this boundary, but a
model pass by itself must never create a release.
"""
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models.editorial import EditorialAssessment, EditorialGeneration, EditorialRelease
from app.models.story import Story, StoryArticle
from app.services.editorial_analysis import (
    EditorialDraft, EditorialInput, PublicationDecision, evaluate_draft, load_editorial_input,
)
from app.services.editorial_review import REVIEW_VERSION, ReviewReport, review_passes
from app.services.editorial_storage import generation_is_current

BOOTSTRAP_POLICY = "bootstrap-operator-v1"
PUBLIC_RECENT_DAYS = 7


def recent_story(db: Session, story_id: UUID, *, now: datetime) -> bool:
    return bool(db.scalar(select(exists().where(
        StoryArticle.story_id == story_id, StoryArticle.deleted_at.is_(None),
        StoryArticle.article_time >= now - timedelta(days=PUBLIC_RECENT_DAYS),
    ))))


def latest_assessment(db: Session, row: EditorialGeneration) -> EditorialAssessment | None:
    return db.scalar(select(EditorialAssessment).where(
        EditorialAssessment.generation_id == row.id,
        EditorialAssessment.deleted_at.is_(None),
    ).order_by(EditorialAssessment.created_at.desc(), EditorialAssessment.id.desc()).limit(1))


def assessed_decision(
    db: Session, *, row: EditorialGeneration, assessment: EditorialAssessment | None,
    current: EditorialInput | None, now: datetime,
) -> PublicationDecision | None:
    if (assessment is None or assessment.deleted_at is not None
            or assessment.generation_id != row.id or not assessment.passed
            or assessment.review_digest != row.draft_digest
            or assessment.reviewer_version != REVIEW_VERSION):
        return None
    latest = latest_assessment(db, row)
    if latest is None or latest.id != assessment.id:
        return None
    if not generation_is_current(row, current) or not recent_story(db, row.story_id, now=now):
        return None
    source = EditorialInput.model_validate(row.selected_input)
    draft = EditorialDraft.model_validate(row.draft)
    report = ReviewReport.model_validate(assessment.report)
    if not review_passes(draft, report):
        return None
    result = evaluate_draft(source, draft, trusted_review_digest=assessment.review_digest)
    return result if result.eligible else None


def authorize_release(
    db: Session, *, row: EditorialGeneration, assessment: EditorialAssessment,
    current: EditorialInput, expected_digest: str, reviewer: str, now: datetime,
) -> EditorialRelease:
    reviewer = reviewer.strip()
    if not reviewer or len(reviewer) > 100 or expected_digest != row.draft_digest:
        raise ValueError("explicit reviewer and exact draft digest required")
    # Serialize authorization changes per story, not across the whole corpus.
    story_id = db.scalar(select(Story.id).where(
        Story.id == row.story_id, Story.deleted_at.is_(None),
    ).with_for_update())
    if story_id is None or assessed_decision(
        db, row=row, assessment=assessment, current=current, now=now,
    ) is None:
        raise ValueError("generation does not pass the current publication requirements")
    active = db.scalar(select(EditorialRelease).where(
        EditorialRelease.story_id == row.story_id,
        EditorialRelease.deleted_at.is_(None),
    ).with_for_update())
    if active is not None:
        if (active.generation_id == row.id and active.assessment_id == assessment.id
                and active.review_digest == row.draft_digest):
            return active
        active.deleted_at = now
        db.flush()
    result = EditorialRelease(
        story_id=row.story_id, generation_id=row.id, assessment_id=assessment.id,
        review_digest=row.draft_digest, policy_version=BOOTSTRAP_POLICY,
        authorized_by=reviewer, authorized_at=now,
    )
    db.add(result)
    db.flush()
    return result


def revoke_release(db: Session, *, release_id: UUID, now: datetime) -> bool:
    row = db.scalar(select(EditorialRelease).where(
        EditorialRelease.id == release_id, EditorialRelease.deleted_at.is_(None),
    ).with_for_update())
    if row is None:
        return False
    row.deleted_at = now
    db.flush()
    return True


def current_release(
    db: Session, *, release: EditorialRelease, service, now: datetime,
) -> tuple[EditorialGeneration, PublicationDecision] | None:
    if (release.deleted_at is not None or release.policy_version != BOOTSTRAP_POLICY
            or release.authorized_at < now - timedelta(days=PUBLIC_RECENT_DAYS)):
        return None
    row = db.get(EditorialGeneration, release.generation_id)
    assessment = db.get(EditorialAssessment, release.assessment_id)
    if (row is None or row.story_id != release.story_id
            or row.draft_digest != release.review_digest):
        return None
    current = load_editorial_input(db, story_id=row.story_id, service=service)
    decision = assessed_decision(db, row=row, assessment=assessment, current=current, now=now)
    return (row, decision) if decision is not None else None


def cited_source(source: EditorialInput, draft: EditorialDraft) -> EditorialInput:
    used = {cid for block in [
        *draft.summary, *draft.common_ground, *draft.perspectives, *draft.differences,
        *draft.international_comparison, *draft.open_questions,
    ] for cid in block.claim_ids}
    claims = [claim for claim in source.claims if claim.claim_id in used]
    article_ids = {claim.article_id for claim in claims}
    return source.model_copy(update={
        "reports": [report for report in source.reports if report.article_id in article_ids],
        "claims": claims,
    })
