"""Plan or persist pending agency candidates for recent editorial stories."""
import argparse
from dataclasses import asdict
import json

from sqlalchemy import text
from app.db.session import SessionLocal
from app.services.editorial_agency_discovery import discover_editorial_agencies


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--story-limit", type=int, default=16)
    parser.add_argument("--article-limit", type=int, default=300)
    args = parser.parse_args()
    with SessionLocal.begin() as db:
        if not args.apply:
            db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = '15s'"))
        db.execute(text("SET LOCAL lock_timeout = '2s'"))
        report = discover_editorial_agencies(db, apply=args.apply,
                    story_limit=args.story_limit, article_limit=args.article_limit)
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", **asdict(report)}))


if __name__ == "__main__":
    main()
