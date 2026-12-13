# ADR 0056 — Materialize explicit agency warnings as pending review candidates

The editorial publication gate detects unrecorded agency credits, but a
warning alone cannot be resolved through the established provenance queue.
Add an explicit bounded command for current source-rich story candidates
(up to 20 stories, 500 recent articles). Exact bylines and strong datelines
can create pending supplied-by records only. Conflicting byline/dateline
signals are skipped, existing decisions including rejected are preserved,
and missing upstream sources are reported without creating source records.
No inference from similarity, no automatic approval, no scheduled execution.
Dry-run is read-only and default. Reuse existing provenance uniqueness and
review interface.
