# ADR 0046 — International editorial analysis, German publication

Status: accepted product direction, implementation staged (2026-12-13).

## Product decision

FSC is a debate analysis product rather than a news aggregation site.
Analyze the existing DE, AT, CH, GB and US catalog together, regardless
of original article language; publish German explanations and link all
original sources. Other countries can be integrated without changing
the language policy. Do not equate language, publisher country,
political position, or source independence.

A public analysis must have:
- at least 5 independent editorial media (target 10–30);
- at least 8 relevant original reports (target 20–50);
- at least 2 genuinely distinct perspectives (target 4–8);
- a clear German summary, cross-source comparison and supporting original
  claims/evidence, with explicit uncertainty where warranted.

Routine factual news without a meaningful debate, undersourced topics,
stale analyses and unsupported claims stay internal. Never fabricate
conflict for balance. A different actor, quote, country, or claim group
does not by itself establish a different perspective. Agency and
broadcaster dependencies use the existing provenance/independence model;
primary evidence and advocacy are context, not independent media.

## Architecture and implementation sequence

1. Measure the live event and cross-language clustering frontier. Improve
   recall using evaluated multilingual fixtures and shadow comparisons,
   not looser thresholds without false-merge regression evidence.
2. Select quantitative candidates from current integrated analysis.
   Assemble the entire multilingual original-claim and attribution
   context, retaining original links, country and dependency metadata.
3. Produce a structured German shadow draft: summary, common ground,
   perspectives, differences, open questions, international comparison.
   Cite claim IDs, resolve links server-side, bound input/output and
   paid calls. Do not present model classifications as facts.
4. Apply the publication gate to cited relevant original media, not
   the raw story source count. A trusted semantic review must verify
   actual perspective distinction, evidence entailment and German
   fidelity. Bind approval to the exact input and output digest.
5. Persist versioned editorial generations, add review and invalidation,
   calibrate automated review, then replace the public list and detail
   surfaces. All public routes must enforce the same gate; no fallback
   to two-source routine stories. The news collection remains internal.

This first implementation is shadow-only and leaves the existing public
routes untouched until the new product path can be validated and switched
as a coherent release. It does not claim that existing clustered stories,
the generated draft, or a structural gate satisfy semantic acceptance.
A source count including experts is a cheap candidate prefilter only;
the final gate uses cited editorial source families and original URLs.

No automatic paid calls, publication, database migration or production
write is introduced by this foundation. The existing v1.0 acceptance
hold (issue #29) remains.
