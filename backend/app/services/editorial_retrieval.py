"""Unpaid retrieval hints, never a truth, ideology or debate classifier.

Explicit position language in German/English and existing attribution help
select useful evidence under a fixed prompt budget. Both supporting and
opposing positions receive the same priority. No candidate is excluded for
missing words, and no new evidence is inferred.
"""
from __future__ import annotations

import re

from app.services.editorial_analysis import EditorialInput, OriginalClaim

POSITION_LANGUAGE = re.compile(
    r"\b(?:kritisi\w*|befürwort\w*|unterstütz\w*|lehn\w*|"
    r"ablehn\w*|widerspr\w*|forder\w*|warn\w*|argumentier\w*|"
    r"begrüß\w*|verteidig\w*|oppos\w*|support\w*|"
    r"criticiz\w*|criticis\w*|reject\w*|argu\w*|defend\w*|"
    r"warn\w*|demand\w*|urg(?:e|es|ed|ing)|call(?:s|ed|ing)? for)\b",
    re.IGNORECASE,
)


def has_position_signal(claim: OriginalClaim) -> bool:
    return bool(POSITION_LANGUAGE.search(claim.text))


def claim_order_key(claim: OriginalClaim) -> tuple:
    return (
        not has_position_signal(claim),
        not bool(claim.attributed_holders),
        not bool(claim.evidence),
        claim.claim_id,
    )


def candidate_signal_score(source: EditorialInput) -> tuple[int, int, int]:
    reports = {r.article_id: r for r in source.reports if r.confirmation_role == "editorial" and not r.dependency_warnings}
    families, attributed, groups = set(), set(), set()
    for claim in source.claims:
        report = reports.get(claim.article_id)
        if report is None:
            continue
        if has_position_signal(claim):
            families.add(report.independence_key)
            groups.add(claim.group_id)
        if claim.attributed_holders:
            attributed.add(report.independence_key)
    return len(families), len(attributed), len(groups)
