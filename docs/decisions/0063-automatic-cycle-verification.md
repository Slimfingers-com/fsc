# ADR 0063 — Verify the complete automatic cycle and guarded cutover

Keep the automatic coverage gates and prioritized staged audit from #254.
Exercise the real budget ledger, generation, primary review, independent
second call and release policy with a fake provider. Verify the host
cutover script in an isolated mock host (insufficient releases, successful
activation with secret-preserving backup, and failed uptime rollback).
Report HTTP failures from the challenge stage and propagate provider batch
failure to the scheduler. No new paid calls, changes to thresholds or
actual production cutover during tests.
