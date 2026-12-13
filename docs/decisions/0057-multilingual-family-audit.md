# ADR 0057 — Separate multilingual retrieval from source-family support

The first production cross-language sample has plausible semantic matches.
A repeated wire item is still a useful retrieval signal, but not an
independent corroboration. Keep raw shadow candidates and additionally
report candidates using distinct known source families across both sides,
excluding unresolved editorial dependency warnings. Reuse the existing
verified provenance and editorial relation resolver; never claim that
metadata-distinct families prove independent reporting. Keep the 48-hour
comparison window, existing score, sample bounds and no-merge policy.
No new model requests or production story assignments.
