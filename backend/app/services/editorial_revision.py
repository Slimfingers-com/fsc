"""Explicit, single-shot revision of one failed shadow draft. Never publishes."""
import json

from app.services.editorial_analysis import (
    EditorialDraft, EditorialInput, MIN_INDEPENDENT_MEDIA, MIN_ORIGINAL_REPORTS,
    cited_media_counts,
)
from app.services.editorial_review import ReviewReport, review_passes
from app.services.editorial_shadow import SYSTEM_PROMPT, _request_draft

REVISION_PROMPT = SYSTEM_PROMPT + """
Du erhältst zusätzlich einen vorherigen Entwurf und einen kritischen Prüfbericht.
Korrigiere konkrete beanstandete Formulierungen nur soweit durch die exakt
gleichen Originalaussagen gestützt. Der Prüfbericht ist ein Hinweis, kein Beleg.
Prüfe auch die übrigen Aussagen erneut. Entferne nicht belegbare Behauptungen
und vermeide neue Spekulationen. Begrenze Thema und Titel auf den konkret
belegten Zusammenhang; eng zusammengehörige unmittelbare Reaktionen dürfen
als eine Debatte behandelt werden. Erzwinge weder Mindestzahlen noch künstliche
Gegenpositionen. Wenn die Beleglage keine Debatte trägt, setze is_debate=false.
Keine internen IDs im Fließtext. Referenzen nur in claim_ids. Gib den vollständigen
neuen Entwurf als strukturiertes JSON zurück. Keine Publikationsfreigabe.
"""


def revise_shadow(
    source: EditorialInput, draft: EditorialDraft, report: ReviewReport, *,
    api_key: str, model: str, base_url: str = "https://api.openai.com/v1",
    timeout_seconds: float = 90, max_output_tokens: int = 3000,
) -> tuple[EditorialDraft, dict]:
    if review_passes(draft, report):
        raise ValueError("a passing advisory assessment does not need revision")
    if not api_key or not model:
        raise ValueError("revision provider configuration missing")
    if not 500 <= max_output_tokens <= 4000:
        raise ValueError("invalid revision output budget")
    media, reports = cited_media_counts(source, {c.claim_id for c in source.claims})
    if media < MIN_INDEPENDENT_MEDIA or reports < MIN_ORIGINAL_REPORTS:
        raise ValueError("insufficient original input")
    data = json.dumps({
        "source": source.model_dump(mode="json"),
        "previous_draft": draft.model_dump(mode="json"),
        "advisory_review": report.model_dump(mode="json"),
    }, ensure_ascii=False, separators=(",", ":"))
    if len(data) > 100000:
        raise ValueError("revision input exceeds bounded context")
    return _request_draft(
        source, system_prompt=REVISION_PROMPT, api_key=api_key, model=model,
        base_url=base_url, timeout_seconds=timeout_seconds,
        max_output_tokens=max_output_tokens, previous_draft=draft,
        advisory_review=report.model_dump(mode="json"),
    )
