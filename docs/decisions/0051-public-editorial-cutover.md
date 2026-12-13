# ADR 0051 — Coherent release-only public frontend

The new publication mode uses the shared runtime
EDITORIAL_PUBLICATION_ENABLED switch in backend and frontend. It defaults
to false. The homepage and analysis index then show only currently authorized
editorial generations; there is no raw-news fallback on errors or empty
results. Legacy event list/detail/analysis URLs redirect to the debate index
before fetching their old content. Metadata generation for legacy story
details also avoids loading the old story when the switch is active.

The public analysis route uses the same cited-content renderer as the
authenticated editorial preview, without internal review metadata.
Original reports remain in their original language. Unknown references
fail closed. Public API requests are not cached so revocation and stale
input checks take effect on every request. The uptime monitor recognizes
the new page landmarks and reports incomplete release-list retrieval.

Keep the switch off until representative review calibration, sufficient
current releases, and a coordinated deployment check. No paid calls,
authorization, or environment switch are performed by this change.
