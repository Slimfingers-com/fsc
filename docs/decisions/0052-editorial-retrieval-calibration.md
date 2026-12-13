# ADR 0052 — Prioritize useful evidence without keyword publication gates

A source-rich event can still be routine news. Input selection previously
chose claims in UUID order. Under the existing hard character budget, rank
explicit position language and already extracted attribution within each
article. Retain the family/article round robin and stable tie-breaks.
Both supporting and opposing language receives the same ranking. This is
only retrieval, not a classification: words alone do not prove a debate.

The batch performs a bounded unpaid preflight over its existing candidate
set, ranking the number of independent editorial families carrying position
signals, attribution and distinct claim groups. No candidate is removed.
Unknown or timed-out candidates retain a fallback rank; normal freshness,
minimum coverage, semantic review and authorization gates remain unchanged.

For multilingual retrieval diagnostics, use a seven-day sample matching the
existing priority pool. Allow up to three distinct claim groups per source,
round robin across sources before additional claims. Stored vectors must
match current claim hashes. The 48-hour event-pair comparison window remains.
No automatic merges, extra provider budget or public cutover.
