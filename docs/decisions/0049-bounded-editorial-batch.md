# ADR 0049 — Bounded internal editorial batch and durable API reservations

The integrated editorial path needs an explicit, repeatable batch before
automatic publication. Run it in dry-run mode by default. An explicit execute
invocation scans at most 20 recent quantitative candidates, attempts at most
four generation/review requests (default two), and shares a hard cap of six
reserved requests per UTC day across all batch processes.

Reserve a unique exact input/model/policy identity transactionally before
each request and commit before network I/O. Failed, stale and abandoned
attempts consume budget. No retries for the same identity; at most one
generation attempt per story per UTC day. A PostgreSQL advisory lock
serializes budget reservation only, never provider calls. Deleting a story
does not refund the budget; its identifiers become null in the attempt ledger.
The ledger contains no article text, only identifiers/digests and usage.
The batch cap is not a global OpenAI account spend limit and does not include
the existing manually invoked shadow utilities or the embedding worker.

Use existing bounded prompt/output sizes and exact generation/assessment
storage. Recheck full current input after provider calls; discard stale
results. Review only structurally valid drafts; resume unreviewed current
generations on a later invocation. No scheduled execution, automatic
revision, approval or public publication in this stage. Representative
review calibration remains required before public cutover.

## Production follow-up

The initial controlled batch stored two routine-news rejections, but two
further requests failed with HTTP errors. In addition to the daily cap,
enforce a shared minimum interval of 61 seconds between batch reservations
using the same advisory lock. Wait at most once for the next rate window,
outside database transactions; never retry the provider request itself.
Record a sanitized HTTP status and stop the batch on provider HTTP/network
errors instead of spending more reservations on subsequent candidates.
The interval conservatively protects the existing 2 RPM / 30k TPM limits
but cannot guarantee the entire account's quota when other paths are active.
