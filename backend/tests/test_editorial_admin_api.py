from copy import deepcopy

from app.core.settings import settings
from app.models.story import Story
from app.services.editorial_storage import save_generation, save_assessment
from tests.test_editorial_analysis import fixture
from tests.test_editorial_storage_review import passing_report


def test_editorial_preview_is_private_and_checks_freshness(client, db, monkeypatch):
    monkeypatch.setattr(settings, "source_admin_api_key", "test-editorial-secret")
    headers = {"X-FSC-Admin-Key": "test-editorial-secret"}
    source, draft = fixture()
    story = Story(language_code="mul")
    db.add(story)
    db.flush()
    source.story_id = str(story.id)
    row = save_generation(db, current=source, selected=source, draft=draft,
                          provider="test", model="test-model", usage={})
    save_assessment(db, row=row, current=source, report=passing_report(draft),
                    model="reviewer", usage={})
    base = "/editorial-admin/generations"
    detail_path = f"{base}/{row.id}"
    assert client.get(base).status_code == 401
    assert client.get(detail_path).status_code == 401
    assert client.get(detail_path, headers={"X-FSC-Admin-Key": "wrong"}).status_code == 401
    monkeypatch.setattr("app.api.editorial_admin.load_editorial_input", lambda *a, **k: source)
    listing = client.get(base, headers=headers)
    assert listing.status_code == 200 and "no-store" in listing.headers["cache-control"]
    assert listing.json()[0]["review_status"] == "passed"
    assert "source" not in listing.json()[0]
    detail = client.get(detail_path, headers=headers)
    assert detail.status_code == 200 and "no-store" in detail.headers["cache-control"]
    assert detail.json()["current"] is True
    assert detail.json()["decision"]["eligible"] is False
    assert detail.json()["source"]["claims"] == source.model_dump(mode="json")["claims"]
    changed = deepcopy(source)
    changed.generations["coverage"] = "changed"
    monkeypatch.setattr("app.api.editorial_admin.load_editorial_input", lambda *a, **k: changed)
    changed.reports[0].dependency_warnings = ["unresolved_agency:associated-press"]
    updated = client.get(detail_path, headers=headers).json()
    assert updated["current"] is False
    assert updated["review"]["passed"] is True
    assert "unresolved_source_dependency" in updated["current_decision"]["reasons"]
    assert not updated["current_decision"]["eligible"]
    assert updated["current_warned_reports"][0]["article_id"] == changed.reports[0].article_id
    assert not updated["source"]["reports"][0]["dependency_warnings"]
    monkeypatch.setattr("app.api.editorial_admin.load_editorial_input", lambda *a, **k: None)
    unavailable = client.get(detail_path, headers=headers).json()
    assert unavailable["current"] is False and unavailable["current_decision"] is None
    assert client.get(base + "?limit=1000", headers=headers).status_code == 422
