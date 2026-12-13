"""Read-only editorial shadow audit. One paid request only with --generate."""
import argparse
import json
from uuid import UUID

from app.api.story_analysis import service
from app.core.settings import settings
from app.db.session import SessionLocal
from app.services.editorial_analysis import (
    candidate_ids, cited_media_counts, evaluate_draft, load_editorial_input,
)
from app.services.editorial_shadow import generate_shadow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--story-id", type=UUID)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--max-characters", type=int, default=24000)
    args = parser.parse_args()
    if args.generate and args.story_id is None:
        parser.error("--generate requires an explicit --story-id")
    with SessionLocal() as db:
        ids = [args.story_id] if args.story_id else candidate_ids(db, limit=args.limit)
    for story_id in ids:
        with SessionLocal() as db:
            source = load_editorial_input(db, story_id=story_id, service=service)
        if source is None:
            print(json.dumps({"story_id": str(story_id), "current": False}), flush=True)
            continue
        media, reports = cited_media_counts(source, {claim.claim_id for claim in source.claims})
        print(json.dumps({
            "story_id": str(story_id), "current": True,
            "independent_editorial_media": media, "original_editorial_reports": reports,
            "countries": sorted({r.country for r in source.reports if r.country}),
            "languages": sorted({r.language for r in source.reports if r.language}),
            "claim_count": len(source.claims),
            "example_titles": list(dict.fromkeys(r.title for r in source.reports))[:3],
        }, ensure_ascii=False), flush=True)
        if args.generate:
            selected, draft, usage = generate_shadow(
                source, api_key=settings.openai_api_key,
                model=settings.claim_relation_openai_model,
                base_url=settings.claim_relation_openai_base_url,
                max_characters=args.max_characters,
            )
            decision = evaluate_draft(selected, draft)
            print(json.dumps({
                "shadow_only": True, "usage": usage,
                "decision": decision.model_dump(mode="json"),
                "draft": draft.model_dump(mode="json"),
                "selected_input": selected.model_dump(mode="json"),
                "provider": "openai-responses",
                "model": settings.claim_relation_openai_model,
            }, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
