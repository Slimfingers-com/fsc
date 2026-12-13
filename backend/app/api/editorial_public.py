"""Release-only public API. Disabled by default; no legacy-story fallback."""
from datetime import UTC, datetime, timedelta
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.story_analysis import service
from app.core.settings import settings
from app.db.session import get_db
from app.models.editorial import EditorialRelease
from app.services.editorial_analysis import EditorialDraft, EditorialInput, OriginalClaim, OriginalReport
from app.services.editorial_publication import PUBLIC_RECENT_DAYS, cited_source, current_release

router = APIRouter(prefix="/editorial", tags=["editorial-public"])


class PublicEditorialSummary(BaseModel):
    generation_id: UUID
    story_id: UUID
    title: str
    excerpt: str
    authorized_at: datetime
    independent_media: int
    original_reports: int
    perspectives: int
    countries: list[str]
    languages: list[str]


class PublicEditorialList(BaseModel):
    items: list[PublicEditorialSummary]
    incomplete: bool


class PublicSources(BaseModel):
    reports: list[OriginalReport]
    claims: list[OriginalClaim]


class PublicEditorialDetail(PublicEditorialSummary):
    draft: EditorialDraft
    source: PublicSources


def require_publication():
    if not settings.editorial_publication_enabled:
        raise HTTPException(404, "Editorial publication is not enabled",
                            headers={"Cache-Control": "no-store"})


def bounded_current(db, release, now):
    with db.begin_nested():
        previous = db.scalar(text("SHOW statement_timeout"))
        db.execute(text("SET LOCAL statement_timeout = '2s'"))
        result = current_release(db, release=release, service=service, now=now)
        db.execute(text("SELECT set_config('statement_timeout', :value, true)"),
                   {"value": previous})
        return result


def make_detail(release, row, decision):
    draft = EditorialDraft.model_validate(row.draft)
    source = cited_source(EditorialInput.model_validate(row.selected_input), draft)
    return PublicEditorialDetail(
        generation_id=row.id, story_id=row.story_id, title=draft.title,
        excerpt=" ".join(block.text for block in draft.summary[:2]),
        authorized_at=release.authorized_at, independent_media=decision.independent_media,
        original_reports=decision.original_reports,
        perspectives=decision.distinct_perspective_candidates,
        countries=sorted({r.country for r in source.reports if r.country}),
        languages=sorted({r.language for r in source.reports if r.language}),
        draft=draft, source=PublicSources(reports=source.reports, claims=source.claims),
    )


@router.get("/generations", response_model=PublicEditorialList, dependencies=[Depends(require_publication)])
def list_releases(
    response: Response, limit: int = Query(default=6, ge=1, le=8),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    now = datetime.now(UTC)
    rows = db.scalars(select(EditorialRelease).where(
        EditorialRelease.deleted_at.is_(None),
        EditorialRelease.authorized_at >= now - timedelta(days=PUBLIC_RECENT_DAYS),
    ).order_by(EditorialRelease.authorized_at.desc(), EditorialRelease.id.desc()).limit(12)).all()
    result = []
    incomplete = False
    deadline = time.monotonic() + 5
    for release in rows:
        if time.monotonic() >= deadline:
            incomplete = True
            break
        try:
            current = bounded_current(db, release, now)
        except OperationalError as exc:
            if getattr(exc.orig, "sqlstate", None) != "57014":
                raise
            incomplete = True
            continue
        if current is None:
            continue
        item = make_detail(release, *current)
        result.append(PublicEditorialSummary.model_validate(
            item.model_dump(exclude={"source", "draft"})
        ))
        if len(result) >= limit:
            break
    return PublicEditorialList(items=result, incomplete=incomplete)


@router.get("/generations/{generation_id}", response_model=PublicEditorialDetail,
            dependencies=[Depends(require_publication)])
def get_release(generation_id: UUID, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    release = db.scalar(select(EditorialRelease).where(
        EditorialRelease.generation_id == generation_id,
        EditorialRelease.deleted_at.is_(None),
    ))
    if release is not None:
        try:
            current = bounded_current(db, release, datetime.now(UTC))
        except OperationalError as exc:
            if getattr(exc.orig, "sqlstate", None) != "57014":
                raise
            raise HTTPException(503, "Current editorial evidence could not be verified",
                                headers={"Cache-Control": "no-store"}) from exc
        if current is not None:
            return make_detail(release, *current)
    raise HTTPException(404, "No current authorized editorial generation",
                        headers={"Cache-Control": "no-store"})
