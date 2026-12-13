from copy import deepcopy
from datetime import UTC, datetime

import pytest

from app.core.settings import settings
from app.models.story import Story
from app.services.editorial_publication import authorize_release, revoke_release
from app.services.editorial_storage import save_assessment, save_generation
from tests.test_editorial_analysis import fixture
from tests.test_editorial_storage_review import passing_report


def prepare(db, monkeypatch):
    source, draft = fixture()
    story = Story(language_code="mul")
    db.add(story)
    db.flush()
    source.story_id = str(story.id)
    row = save_generation(db, current=source, selected=source, draft=draft,
                          provider="test", model="generator", usage={})
    assessment = save_assessment(db, row=row, current=source,
                                 report=passing_report(draft), model="reviewer", usage={})
    monkeypatch.setattr("app.services.editorial_publication.recent_story", lambda *a, **k: True)
    monkeypatch.setattr("app.services.editorial_publication.load_editorial_input", lambda *a, **k: source)
    return source, draft, row, assessment


def test_public_api_requires_switch_and_separate_current_authorization(client, db, monkeypatch):
    source, draft, row, assessment = prepare(db, monkeypatch)
    base = "/editorial/generations"
    detail = f"{base}/{row.id}"
    monkeypatch.setattr(settings, "editorial_publication_enabled", False)
    assert client.get(base).status_code == 404
    assert client.get(detail).status_code == 404
    monkeypatch.setattr(settings, "editorial_publication_enabled", True)
    assert client.get(base).json()["items"] == []
    assert client.get(detail).status_code == 404
    now = datetime.now(UTC)
    with pytest.raises(ValueError, match="exact draft digest"):
        authorize_release(db, row=row, assessment=assessment, current=source,
                          expected_digest="wrong", reviewer="operator", now=now)
    release = authorize_release(db, row=row, assessment=assessment, current=source,
                                expected_digest=row.draft_digest, reviewer="operator", now=now)
    db.flush()
    assert row.decision["eligible"] is False
    assert client.get(base).json()["items"][0]["independent_media"] == 5
    response = client.get(detail)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert payload["draft"]["title"] == draft.title
    assert len(payload["source"]["reports"]) == 8
    assert "review" not in payload and "decision" not in payload
    changed = deepcopy(source)
    changed.generations["coverage"] = "changed"
    monkeypatch.setattr("app.services.editorial_publication.load_editorial_input", lambda *a, **k: changed)
    assert client.get(detail).status_code == 404
    assert client.get(base).json()["items"] == []
    monkeypatch.setattr("app.services.editorial_publication.load_editorial_input", lambda *a, **k: source)
    assert revoke_release(db, release_id=release.id, now=now)
    assert client.get(detail).status_code == 404


def test_later_failed_review_hides_previously_authorized_generation(client, db, monkeypatch):
    source, draft, row, assessment = prepare(db, monkeypatch)
    monkeypatch.setattr(settings, "editorial_publication_enabled", True)
    now = datetime.now(UTC)
    authorize_release(db, row=row, assessment=assessment, current=source,
                      expected_digest=row.draft_digest, reviewer="operator", now=now)
    bad = passing_report(draft)
    bad.genuine_debate.verdict = "uncertain"
    later = save_assessment(db, row=row, current=source, report=bad, model="reviewer", usage={})
    from datetime import timedelta
    later.created_at = now + timedelta(seconds=1)
    db.flush()
    assert not later.passed
    assert client.get(f"/editorial/generations/{row.id}").status_code == 404
