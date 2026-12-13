# ADR 0061 — Conservative DE/EN claim-supported article clustering

Use existing current claim vectors, not new paid article embeddings, to
augment the article matcher. Two distinct non-paraphrase claim pairs must
score at least 0.78 (one at least 0.82), with canonical entity anchoring
(two shared entities or one entity and two shared specific title terms),
and a 24-hour window. Same model, compatible dimensions; no single-vector
or topic-only match. This does not lower previous thresholds. Read at most
four claims per article and up to forty existing cross-language candidates.
Include own claim vector identity in the clustering input hash; prioritize
recent memberships with newly available vectors using the existing quota.
Membership updates still use the existing atomic claim and matcher path.
The earlier one-match production sample does not qualify as sufficient
evidence. Synthetic positive and negative regression cases are not a
claim of representative live calibration. No bulk story merges or new
provider costs.
