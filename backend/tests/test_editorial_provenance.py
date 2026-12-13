from types import SimpleNamespace
from uuid import uuid4

from app.core.agency_provenance import detect_agency_dateline, detect_agency_provenance
from app.services.editorial_provenance import unresolved_source_dependencies


def row(slug, text, author=None):
    aid = uuid4()
    return SimpleNamespace(
        article=SimpleNamespace(id=aid, normalized_text=text, author=author),
        source=SimpleNamespace(slug=slug),
    )


def test_explicit_wire_credit_and_shared_narrative_lead_warn_without_verifying(db):
    suffix = "a significant step toward his coalition goal to unseat the incumbent prime minister who had served longer than any predecessor in the history of the country"
    a = row("publisher-a", f"JERUSALEM (AP) — The opposition leader said Sunday {suffix}",
            "The Associated Press")
    b = row("publisher-b", f"The opposition leader stated that this was {suffix}")
    c = row("publisher-c", "The parliament is scheduled to vote on Monday.")
    rows = [a, b, c]
    keys = {x.article.id: x.source.slug for x in rows}
    result = unresolved_source_dependencies(db, rows, keys)
    assert "unresolved_agency:associated-press" in result[a.article.id]
    assert f"possible_shared_lead:{b.article.id}" in result[a.article.id]
    assert f"possible_shared_lead:{a.article.id}" in result[b.article.id]
    assert c.article.id not in result
    # Existing verified family identity already handles shared content.
    keys[b.article.id] = keys[a.article.id]
    result = unresolved_source_dependencies(db, rows, keys)
    assert result[a.article.id] == ["unresolved_agency:associated-press"]
    assert b.article.id not in result


def test_common_quote_and_incidental_agency_reference_are_not_wire_provenance(db):
    quote = "This is an unusually long statement by the spokesperson that could be quoted independently by many publications without any copied editorial content"
    a = row("publisher-a", f'The spokesperson said "{quote}". Other coverage follows.')
    b = row("publisher-b", f'The official explained "{quote}". A separate report follows.')
    assert not unresolved_source_dependencies(db, [a, b],
        {a.article.id: "a", b.article.id: "b"})
    assert detect_agency_dateline("The witness told AP that the situation was unclear.") is None
    assert detect_agency_dateline("BERLIN (dpa) - A report") == "dpa"
    assert detect_agency_provenance(author="The Associated Press", provider=None).source_slug == "associated-press"


def test_agency_own_report_is_not_marked_as_unresolved(db):
    a = row("associated-press", "JERUSALEM (AP) — A report", "The Associated Press")
    assert not unresolved_source_dependencies(db, [a], {a.article.id: "ap"})
