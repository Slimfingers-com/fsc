from datetime import UTC, datetime, timedelta
from copy import deepcopy

import pytest
from app.models.story import Story
from app.services.editorial_analysis import Perspective
from app.services.editorial_publication import AUTO_POLICY, assessed_decision, authorize_release, revoke_release
from app.services.editorial_storage import save_generation, save_assessment
from tests.test_editorial_analysis import fixture
from tests.test_editorial_storage_review import passing_report


def test_auto_release_requires_two_current_reviews_and_higher_coverage(db, monkeypatch):
    source, draft = fixture()
    for i in range(8, 12):
        report = deepcopy(source.reports[0])
        report.article_id = f"a{i}"
        report.url = f"https://example.org/{i}"
        report.independence_key = f"family{i}"
        source.reports.append(report)
        claim = deepcopy(source.claims[0])
        claim.article_id, claim.claim_id, claim.group_id = f"a{i}", f"c{i}", f"g{i}"
        source.claims.append(claim)
        draft.summary[0].claim_ids.append(claim.claim_id)
    draft.perspectives.append(Perspective(actor="C", position="Dritte Position", claim_ids=["c8"]))
    story = Story(language_code="mul")
    db.add(story)
    db.flush()
    source.story_id = str(story.id)
    row = save_generation(db, current=source, selected=source, draft=draft,
                          provider="test", model="generator", usage={})
    primary = save_assessment(db, row=row, current=source,
                    report=passing_report(draft), model="reviewer", usage={})
    monkeypatch.setattr("app.services.editorial_publication.recent_story", lambda *a, **k: True)
    now = datetime.now(UTC)
    assert assessed_decision(db, row=row, assessment=primary, current=source, now=now, policy=AUTO_POLICY) is None
    challenge = save_assessment(db, row=row, current=source,
                    report=passing_report(draft), model="reviewer", usage={}, challenge=True)
    challenge.created_at = now + timedelta(seconds=1)
    db.flush()
    assert assessed_decision(db, row=row, assessment=challenge, current=source, now=now, policy=AUTO_POLICY)
    args = dict(row=row, assessment=challenge, current=source, expected_digest=row.draft_digest,
                reviewer="auto", now=now, policy=AUTO_POLICY)
    release = authorize_release(db, **args)
    assert release.policy_version == AUTO_POLICY
    assert revoke_release(db, release_id=release.id, now=now)
    with pytest.raises(ValueError, match="revoked"):
        authorize_release(db, **args)
    stale = deepcopy(source)
    stale.generations["coverage"] = "new"
    assert assessed_decision(db, row=row, assessment=challenge, current=stale, now=now, policy=AUTO_POLICY) is None
    bad = passing_report(draft)
    bad.same_event.verdict = "uncertain"
    latest = save_assessment(db, row=row, current=source, report=bad, model="reviewer", usage={}, challenge=True)
    latest.created_at = now + timedelta(seconds=2)
    db.flush()
    assert assessed_decision(db, row=row, assessment=challenge, current=source, now=now, policy=AUTO_POLICY) is None
