# ADR 0062 — Avoid paying for unpublishable candidates and prioritize current evidence

Production dry-run showed 16 candidate stories, six without current
integrated input and only five with bounded evidence sufficient for the
automatic pilot. Reserve up to half of the existing newest downstream
audit cohort for quantitatively eligible editorial stories; keep the
existing stability window, live and rotating quotas, per-story claims
and exact generation validation. Use automatic-only coverage minima
before paid generation and before paid primary review. Manual diagnostic
runs retain general minima. No higher daily limit. Fix the cutover HTTP
marker check to read the entire response (avoid SIGPIPE under pipefail).
