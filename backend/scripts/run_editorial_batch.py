"""Preview or explicitly run a bounded, unpublished editorial batch."""
import argparse
import json

from app.api.story_analysis import service
from app.core.settings import settings
from app.db.session import SessionLocal
from app.services.editorial_batch import run_batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--max-calls", type=int, default=2, choices=range(1, 5))
    parser.add_argument("--scan-limit", type=int, default=8, choices=range(1, 21))
    args = parser.parse_args()
    result = run_batch(
        SessionLocal, service, execute=args.execute, max_calls=args.max_calls,
        scan_limit=args.scan_limit, api_key=settings.openai_api_key,
        model=settings.claim_relation_openai_model,
        base_url=settings.claim_relation_openai_base_url,
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
