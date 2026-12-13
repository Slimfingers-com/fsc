"""Import one exact, current draft into internal generation storage; never publishes."""
import argparse
import json
from pathlib import Path
from uuid import UUID

from app.api.story_analysis import service
from app.db.session import SessionLocal
from app.services.editorial_analysis import EditorialDraft, EditorialInput, load_editorial_input
from app.services.editorial_review import REVIEW_VERSION, ReviewReport
from app.services.editorial_storage import save_assessment, save_generation


def read_artifact(path: Path, marker: str):
    if path.stat().st_size > 250000:
        raise ValueError("artifact exceeds bounded size")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    matches = [row for row in rows if row.get(marker) is True]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one {marker} artifact")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--assessment", type=Path)
    args = parser.parse_args()
    artifact = read_artifact(args.artifact, "shadow_only")
    selected = EditorialInput.model_validate(artifact["selected_input"])
    draft = EditorialDraft.model_validate(artifact["draft"])
    with SessionLocal.begin() as db:
        current = load_editorial_input(db, story_id=UUID(selected.story_id), service=service)
        if current is None:
            raise ValueError("no current integrated story analysis")
        row = save_generation(db, current=current, selected=selected, draft=draft,
                              provider=artifact["provider"], model=artifact["model"],
                              usage=artifact["usage"])
        result = {"generation_id": str(row.id), "published": False}
        if args.assessment:
            assessment = read_artifact(args.assessment, "advisory_only")
            if (assessment["review_digest"] != row.draft_digest
                    or assessment["reviewer_version"] != REVIEW_VERSION):
                raise ValueError("assessment refers to a different draft or review policy")
            stored = save_assessment(
                db, row=row, current=current,
                report=ReviewReport.model_validate(assessment["report"]),
                model=assessment["reviewer_model"], usage=assessment["usage"],
            )
            result.update(assessment_id=str(stored.id), advisory_passed=stored.passed)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
