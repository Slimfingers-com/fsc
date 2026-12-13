# ADR 0064 — Coordinate membership refresh with source-rich entity/claim extraction

The live multilingual control had 27 articles, 23 with current claim
vectors but only one membership with entity IDs, despite eight articles
having extracted entities. Prioritize existing recent-feature refresh
candidates in source-rich stories (at least three independent content
sources and three articles) using the existing coverage summary as a hint.
Keep the same reserved refresh quota and fallback to other eligible
memberships. Sort by oldest processing within the cohort.

For the vector-triggered refresh, consider only the four selected
current claim vectors, with the same model/hash/confidence/nonempty
conditions and stable ordering as the signal loader. A freshly embedded
fifth irrelevant claim should not permanently consume candidate discovery.
No matching threshold, paid call, state identity or publication rule changes.

Bound the source-rich cohort to 45 stories before evaluating per-article predicates;
fall back to the original indexed recent order. Avoid a full recent-corpus sort.
