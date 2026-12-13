"""Explicit bootstrap authorization or revocation; no provider calls."""
import argparse
import json
from datetime import UTC, datetime
from uuid import UUID

from app.api.story_analysis import service
from app.core.settings import settings
from app.db.session import SessionLocal
from app.models.editorial import EditorialAssessment, EditorialGeneration
from app.services.editorial_analysis import load_editorial_input
from app.services.editorial_publication import authorize_release, revoke_release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    authorize = sub.add_parser("authorize")
    authorize.add_argument("--generation-id", type=UUID, required=True)
    authorize.add_argument("--assessment-id", type=UUID, required=True)
    authorize.add_argument("--expected-digest", required=True)
    authorize.add_argument("--reviewer", required=True)
    revoke = sub.add_parser("revoke")
    revoke.add_argument("--release-id", type=UUID, required=True)
    args = parser.parse_args()
    now = datetime.now(UTC)
    with SessionLocal.begin() as db:
        if args.action == "revoke":
            result = {"revoked": revoke_release(db, release_id=args.release_id, now=now)}
        else:
            row = db.get(EditorialGeneration, args.generation_id)
            assessment = db.get(EditorialAssessment, args.assessment_id)
            if row is None or assessment is None:
                raise ValueError("generation or assessment not found")
            current = load_editorial_input(db, story_id=row.story_id, service=service)
            if current is None:
                raise ValueError("no current integrated input")
            release = authorize_release(
                db, row=row, assessment=assessment, current=current,
                expected_digest=args.expected_digest, reviewer=args.reviewer, now=now,
            )
            result = {"release_id": str(release.id), "generation_id": str(row.id),
                      "publication_switch_enabled": settings.editorial_publication_enabled}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
