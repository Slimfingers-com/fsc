# ADR 0054 — Hold publication for unresolved article source dependencies

A reviewed draft passed with eight counted media, but manual inspection
found an explicit AP byline/dateline and highly overlapping narrative lead
in reports counted as independent. Existing verified provenance remains
the canonical dependency identity; do not auto-verify inferred relations.

Recognize the complete byline "The Associated Press" and strong start-of-
article agency datelines. For editorial input, expose pending provenance,
unresolved wire credits and matching 16-word narrative lead shingles across
otherwise distinct families as warnings. Ignore quoted passages and bound
lead/pair checks. Similarity is a warning, not proof of syndication. An
explicit reviewed agency record or rejected article pair resolves the
corresponding signal; verified family identity already collapses duplicates.

Exclude warned reports from both quantitative editorial minima and reject
drafts citing unresolved dependencies. Do not alter general Consensus or
Coverage counts, source catalogs, or verified provenance automatically.
Add warnings to the exact persisted evidence schema so old generations
require a fresh assessment before release. Admin preview shows warnings.
No paid calls, automatic provenance verification, or public cutover.
