# ADR 0058 — Distinguish archived assessments from current evidence diagnostics

Stored editorial generations and advisory assessments are immutable.
Display a separate current structural evaluation of the same draft against
the latest integrated evidence in the protected detail API and preview.
Never reuse the historical trusted review digest in that evaluation.
Expose current dependency warnings on previously selected reports.
If current integrated evidence is unavailable, clearly show that no
current diagnosis is possible. No public API change, approval, paid model
call, or relaxation of the exact-generation publication gate.
