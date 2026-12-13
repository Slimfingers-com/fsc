"""One explicitly requested revision of an existing failed shadow artifact."""
import argparse
import json
from pathlib import Path

from app.core.settings import settings
from app.services.editorial_analysis import (
    EditorialDraft, EditorialInput, evaluate_draft, review_digest,
)
from app.services.editorial_review import REVIEW_VERSION, ReviewReport
from app.services.editorial_revision import revise_shadow
from scripts.store_editorial_shadow import read_artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("assessment", type=Path)
    args = parser.parse_args()
    original = read_artifact(args.artifact, "shadow_only")
    assessment = read_artifact(args.assessment, "advisory_only")
    source = EditorialInput.model_validate(original["selected_input"])
    draft = EditorialDraft.model_validate(original["draft"])
    digest = review_digest(source, draft)
    if assessment["review_digest"] != digest or assessment["reviewer_version"] not in {"1", REVIEW_VERSION}:
        raise ValueError("assessment does not refer to this original generation")
    revised, usage = revise_shadow(
        source, draft, ReviewReport.model_validate(assessment["report"]),
        api_key=settings.openai_api_key, model=settings.claim_relation_openai_model,
        base_url=settings.claim_relation_openai_base_url,
    )
    print(json.dumps({
        "shadow_only": True, "revision_of": digest, "usage": usage,
        "decision": evaluate_draft(source, revised).model_dump(mode="json"),
        "draft": revised.model_dump(mode="json"),
        "selected_input": source.model_dump(mode="json"),
        "provider": "openai-responses", "model": settings.claim_relation_openai_model,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
