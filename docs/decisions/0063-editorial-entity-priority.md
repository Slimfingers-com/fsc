# ADR 0063 — Coordinate local entity extraction with semantic priority

Recent production comparison pairs had current claim vectors but mostly no
entity features, preventing the conservative DE/EN matcher from considering
them. Reserve at most 20 percent (20 articles) of the existing entity worker
batch for unprocessed articles in the same recent source-rich coverage pool.
Use language/story round robin, existing eligibility/lease/identity checks
and bounded savepoint query. Keep normal candidates and provider unchanged.
No automatic story merge, relaxed matcher or new API calls.
