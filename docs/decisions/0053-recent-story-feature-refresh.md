# ADR 0053 — Refresh recent extracted story features

Production showed that many recent articles had canonical entity mentions
after their initial story assignment, but the membership still lacked those
features. The existing generic historical stale scan did not promptly revisit
them. Reserve part of the existing non-live story-clustering quota for
recent (seven days) German/English articles with an active canonical entity
missing in their active membership. Keep live work and remaining historical
backfill. Bound the new query and isolate timeouts in a savepoint.

Do not change the clustering rule, thresholds, membership mutation locks,
identity, provenance or cross-language acceptance. Process candidates
through the existing claim gate and matcher, not direct updates. No paid
requests and no automatic new merge policy.
