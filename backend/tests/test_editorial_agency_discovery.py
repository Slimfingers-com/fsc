from app.enums.source_type import SourceType
from app.enums.source_dependency import ArticleProvenanceReviewStatus
from app.repositories.source_dependency import SourceDependencyRepository
from app.services.editorial_agency_discovery import discover_editorial_agencies
from tests.coverage_helpers import build_complete_analysis_story
from tests.test_agency_provenance_backfill import _source


def test_discovery_only_creates_pending_explicit_credits(db):
    agency = _source(db, "Associated Press", "agency-scope-ap", SourceType.AGENCY)
    data = build_complete_analysis_story(db, specs=[
        {"source_type": SourceType.NEWS, "claim_text": f"Report {i}.", "ownership": f"Owner {i}"}
        for i in range(8)
    ])
    byline, dateline, conflicting, incidental = data["articles"][:4]
    byline.author = "The Associated Press"
    dateline.author = None
    dateline.normalized_text = "BERLIN (AP) — A new report."
    conflicting.author = "Reuters"
    conflicting.normalized_text = "BERLIN (AP) — A different report."
    incidental.author = None
    incidental.normalized_text = "The official told AP that the situation had changed."
    db.flush()
    preview = discover_editorial_agencies(db)
    assert preview.scanned == 8
    assert (preview.proposed, preview.persisted, preview.conflicting_credit) == (2, 0, 1)
    result = discover_editorial_agencies(db, apply=True)
    assert (result.proposed, result.persisted) == (2, 2)
    repo = SourceDependencyRepository()
    for article in [byline, dateline]:
        rows = repo.list_article_provenance(db, article_id=article.id)
        assert len(rows) == 1
        assert rows[0].upstream_source_id == agency.id
        assert rows[0].review_status == ArticleProvenanceReviewStatus.PENDING
    assert not repo.list_article_provenance(db, article_id=conflicting.id)
    assert not repo.list_article_provenance(db, article_id=incidental.id)
    existing = repo.list_article_provenance(db, article_id=byline.id)[0]
    existing.review_status = ArticleProvenanceReviewStatus.REJECTED
    db.flush()
    repeated = discover_editorial_agencies(db, apply=True)
    assert repeated.existing == 2 and repeated.persisted == 0
    assert existing.review_status == ArticleProvenanceReviewStatus.REJECTED
