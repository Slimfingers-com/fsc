# ADR 0048 — Prioritize current editorial evidence within the semantic budget

The production worker can now persist claim vectors, but the latest
well-covered editorial stories had no current vectors. Prioritize a bounded
sample of recent source-rich stories within the existing non-live capacity,
without increasing configured batch size, provider text budget or concurrency.

This is a retrieval heuristic only. Recent stories (seven days) with at least
three independent content-source families and three articles qualify for the
priority pool; richer coverage ranks first within each language. Select at most
45 stories with up to 15 per language, and round-robin stale/missing active claim
articles across stories. Keep the existing live allocation, normal processing
identity, retries, lease checks and provider character limits. Isolate priority
query timeouts from already-claimed live work. Use the existing backfill pool
for any unused capacity. No model changes, mass replay, automatic story merge
or extra paid synthesis jobs. The audit must only use claim vectors whose
input hash matches the current claim. Re-evaluate multilingual false splits
with real data before modifying public story assignments.
