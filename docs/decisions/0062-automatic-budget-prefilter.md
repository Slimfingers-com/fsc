# ADR 0062 — Avoid paid work below automatic release minima

Automatic cycles use the higher existing pilot coverage minima at cheap
candidate discovery, bounded input selection and before the first paid
review. Manual batch behavior and general publication minima remain
unchanged. No additional provider budget or retry. A generated draft
that misses the higher pilot thresholds is retained for diagnosis but
is not automatically reviewed. The launch smoke check consumes the
entire HTTP response rather than exiting the pipe early under pipefail.
