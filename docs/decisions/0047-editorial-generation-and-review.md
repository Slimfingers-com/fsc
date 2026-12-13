# ADR 0047 — Versioned editorial generation and advisory review

The German editorial draft is an internal versioned artifact, not a public
analysis. Persist the exact selected original reports and claim evidence,
the draft, the structural decision, full current input digest and model
metadata. Require the selected input to match the current validated
integrated analysis exactly before import. Duplicate imports are idempotent;
changes create new versions. The freshness gate compares the entire current
input digest, exact selected evidence and generation identity. Deleting a
story under the established retention policy cascades to its editorial
generations and advisory assessments.

A separate bounded reviewer invocation checks the event, actual debate,
perspectives, fairness, uncertainty, German fidelity, comparison and every
text block. Missing, duplicate, failed or uncertain checks are not a pass.
Store review evidence and version against the exact draft digest. A passed
assessment is NOT a publication authorization: the current configured
model can be used in a separate critical invocation, but it is not an
independent human or independently calibrated verifier. Keep automation
and public routes disabled until reviewed representative cases establish
acceptable precision. No extra recurring paid calls or retries are added.

The CLI supports a one-shot advisory review of an existing shadow artifact
and an explicit import of an exact current generation. Historical artifacts
whose story or sources changed must be regenerated rather than silently
relabelled as current. This stage introduces no public endpoint.
