"""One advisory review of a stored shadow artifact (never publishes)."""
import argparse
import json
from pathlib import Path

from app.core.settings import settings
from app.services.editorial_analysis import EditorialDraft, EditorialInput
from app.services.editorial_review import assess_shadow, assessment_record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    if args.artifact.stat().st_size > 250000:
        parser.error("artifact exceeds bounded size")
    rows = [json.loads(line) for line in args.artifact.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    matching = [row for row in rows if row.get("shadow_only") and "selected_input" in row]
    if len(matching) != 1:
        parser.error("expected exactly one editorial shadow artifact")
    row = matching[0]
    source = EditorialInput.model_validate(row["selected_input"])
    draft = EditorialDraft.model_validate(row["draft"])
    report, usage = assess_shadow(
        source, draft, api_key=settings.openai_api_key,
        model=settings.claim_relation_openai_model,
        base_url=settings.claim_relation_openai_base_url,
    )
    print(json.dumps({"advisory_only": True, **assessment_record(
        source, draft, report, model=settings.claim_relation_openai_model, usage=usage
    )}, ensure_ascii=False))


if __name__ == "__main__":
    main()
