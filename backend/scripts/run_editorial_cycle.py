"""Budget-capped automated editorial cycle; dry run by default."""
import argparse
from datetime import UTC, datetime, timedelta
import json
import time

import httpx

from sqlalchemy import select, text

from app.api.story_analysis import service
from app.core.settings import settings
from app.db.session import SessionLocal
from app.models.editorial import EditorialAssessment, EditorialGeneration, EditorialRelease
from app.services.editorial_analysis import EditorialDraft, EditorialInput, _digest, load_editorial_input
from app.services.editorial_batch import run_batch
from app.services.editorial_budget import calls_reserved_today, reserve_call, finish_call
from app.services.editorial_publication import (
    AUTO_POLICY, AUTO_MIN_MEDIA, AUTO_MIN_REPORTS, AUTO_MIN_PERSPECTIVES,
    assessed_decision, authorize_release, current_release, latest_assessment,
)
from app.services.editorial_review import REVIEW_VERSION, CHALLENGE_VERSION, assess_shadow
from app.services.editorial_storage import generation_is_current, save_assessment


def now():
    return datetime.now(UTC)


def challenge_candidates(session_factory, analysis, *, execute, api_key, model, base_url, clock=now):
    events = []
    with session_factory() as db:
        ids = list(db.scalars(select(EditorialGeneration.id)
            .where(EditorialGeneration.deleted_at.is_(None),
                   EditorialGeneration.created_at >= clock() - timedelta(days=7))
            .order_by(EditorialGeneration.created_at.desc()).limit(20)))
    used = 0
    for gid in ids:
        with session_factory.begin() as db:
            db.execute(text("SET LOCAL statement_timeout = '10s'"))
            row = db.get(EditorialGeneration, gid)
            if row is None:
                continue
            latest = latest_assessment(db, row)
            if latest is None or not latest.passed:
                continue
            if (row.decision["independent_media"] < AUTO_MIN_MEDIA
                    or row.decision["original_reports"] < AUTO_MIN_REPORTS
                    or row.decision["distinct_perspective_candidates"] < AUTO_MIN_PERSPECTIVES):
                continue
            if db.scalar(select(EditorialRelease.id).where(
                EditorialRelease.generation_id == gid,
                EditorialRelease.deleted_at.is_not(None),
            ).limit(1)) is not None:
                continue
            current = load_editorial_input(db, story_id=row.story_id, service=analysis)
            if not generation_is_current(row, current):
                continue
            if latest.reviewer_version == CHALLENGE_VERSION:
                if assessed_decision(db, row=row, assessment=latest, current=current,
                                     now=clock(), policy=AUTO_POLICY) is not None:
                    if execute:
                        try:
                            release = authorize_release(db, row=row, assessment=latest,
                                current=current, expected_digest=row.draft_digest,
                                reviewer="automatic-two-checks-v1", now=clock(), policy=AUTO_POLICY)
                            events.append({"generation": str(gid), "release": str(release.id)})
                        except ValueError:
                            events.append({"generation": str(gid), "status": "authorization_held"})
                    else:
                        events.append({"generation": str(gid), "status": "authorization_candidate"})
                continue
            if latest.reviewer_version != REVIEW_VERSION or used:
                continue
            if assessed_decision(db, row=row, assessment=latest, current=current, now=clock()) is None:
                continue
            if not execute:
                events.append({"generation": str(gid), "status": "challenge_candidate"})
                continue
            attempt, reason = reserve_call(db, story_id=row.story_id, stage="review",
                key_digest=_digest(["challenge", str(gid), row.draft_digest, CHALLENGE_VERSION, model]),
                model=model, now=clock(), generation_id=gid)
            if attempt is None:
                events.append({"generation": str(gid), "status": reason})
                continue
            source = EditorialInput.model_validate(row.selected_input)
            draft = EditorialDraft.model_validate(row.draft)
            story_id = row.story_id
            used += 1
        usage = {}
        try:
            report, usage = assess_shadow(source, draft, api_key=api_key, model=model,
                                          base_url=base_url, challenge=True)
            with session_factory.begin() as db:
                db.execute(text("SET LOCAL statement_timeout = '10s'"))
                row = db.get(EditorialGeneration, gid)
                current = load_editorial_input(db, story_id=story_id, service=analysis)
                if row is None or not generation_is_current(row, current):
                    finish_call(db, attempt, status="stale", now=clock(), usage=usage)
                    events.append({"generation": str(gid), "status": "challenge_stale"})
                    continue
                assessment = save_assessment(db, row=row, current=current, report=report,
                                             model=model, usage=usage, challenge=True)
                finish_call(db, attempt, status="succeeded", now=clock(), usage=usage)
                events.append({"generation": str(gid), "challenge_passed": assessment.passed})
                if assessed_decision(db, row=row, assessment=assessment, current=current,
                                     now=clock(), policy=AUTO_POLICY) is not None:
                    try:
                        release = authorize_release(db, row=row, assessment=assessment,
                            current=current, expected_digest=row.draft_digest,
                            reviewer="automatic-two-checks-v1", now=clock(), policy=AUTO_POLICY)
                        events.append({"generation": str(gid), "release": str(release.id)})
                    except ValueError:
                        events.append({"generation": str(gid), "status": "authorization_held"})
        except Exception as exc:
            with session_factory.begin() as db:
                finish_call(db, attempt, status="failed", now=clock(), usage=usage,
                            error_code=(f"HTTP_{exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__))
            events.append({"generation": str(gid), "status": "challenge_failed"})
            return used, events, True
    return used, events, False


def readiness(session_factory, analysis):
    with session_factory() as db:
        db.execute(text("SET LOCAL statement_timeout = '10s'"))
        releases = list(db.scalars(select(EditorialRelease).where(
            EditorialRelease.deleted_at.is_(None),
        ).order_by(EditorialRelease.authorized_at.desc()).limit(12)))
        valid = []
        for release in releases:
            if current_release(db, release=release, service=analysis, now=now()) is not None:
                valid.append(str(release.generation_id))
        return {"current_releases": len(valid), "generation_ids": valid,
                "daily_reserved": calls_reserved_today(db, now=now())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--readiness-only", action="store_true")
    args = parser.parse_args()
    if args.readiness_only:
        print(json.dumps(readiness(SessionLocal, service)))
        return 0
    kwargs = dict(execute=args.execute, api_key=settings.openai_api_key,
                  model=settings.claim_relation_openai_model,
                  base_url=settings.claim_relation_openai_base_url)
    used, checks, failed = challenge_candidates(SessionLocal, service, **kwargs)
    batch = None
    if not failed:
        batch = run_batch(SessionLocal, service, max_calls=2, scan_limit=20, automatic_only=True, **kwargs)
        failed = any(e["status"] == "batch_stopped_on_provider_failure" for e in batch["events"])
        # A newly stored primary review should be challenged before another
        # ingestion/reclustering cycle can invalidate its exact evidence.
        # All calls still reserve through the common ledger (max 4/cycle).
        if args.execute and not failed:
            extra, later, failed = challenge_candidates(SessionLocal, service, **kwargs)
            checks.extend(later)
            if extra == 0 and not failed and any(e.get("status") == "rate_window" for e in later):
                time.sleep(61.1)
                _, later, failed = challenge_candidates(SessionLocal, service, **kwargs)
                checks.extend(later)
    print(json.dumps({"mode": "execute" if args.execute else "dry-run", "checks": checks,
                      "batch": batch, **readiness(SessionLocal, service)}))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
