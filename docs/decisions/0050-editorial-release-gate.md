# ADR 0050 — Exact-generation release boundary, initially disabled

A passing advisory assessment must not implicitly publish an editorial draft.
Add a separate release authorization record bound to the exact generation,
assessment, current review policy and digest. The initial bootstrap policy
requires an explicitly reviewed operator authorization; this is a calibration
and rollout control, not a requirement for permanent manual publication.
A calibrated automatic policy can later authorize through the same boundary.

The new public API is disabled by default (EDITORIAL_PUBLICATION_ENABLED=false).
Even when enabled, it only returns active authorizations for recent stories
whose exact integrated input and assessment still pass the structural and
semantic gates. A changed input, new negative assessment, policy version
change, revocation or retention hides the release; no legacy-news fallback.
The API returns only cited original reports and claim evidence, not internal
review or model metadata. Bound public list validation and return an incomplete
indicator rather than silently treating a timeout as a complete list.

The operator CLI can authorize or revoke one exact generation; no scheduling,
automatic approval, paid model call or public frontend switch is added here.
The existing public pages remain unchanged until the new release-only UI and
the calibrated publication policy can be switched coherently.
