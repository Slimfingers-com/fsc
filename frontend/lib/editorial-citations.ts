import type { EditorialDraft, OriginalClaim, OriginalReport } from "./editorial-types";

export function citationIndex(draft: EditorialDraft, reports: OriginalReport[], claims: OriginalClaim[]) {
  const byClaim = new Map(claims.map((claim) => [claim.claim_id, claim]));
  const byArticle = new Map(reports.map((report) => [report.article_id, report]));
  const cited = new Map<string, { number: number; report: OriginalReport; claims: OriginalClaim[] }>();
  const missing = new Set<string>();
  for (const block of [
    ...draft.summary, ...draft.common_ground, ...draft.perspectives, ...draft.differences,
    ...draft.international_comparison, ...draft.open_questions,
  ]) {
    for (const id of block.claim_ids) {
      const claim = byClaim.get(id);
      const report = claim && byArticle.get(claim.article_id);
      if (!claim || !report) {
        missing.add(id);
        continue;
      }
      let entry = cited.get(report.article_id);
      if (!entry) {
        entry = { number: cited.size + 1, report, claims: [] };
        cited.set(report.article_id, entry);
      }
      if (!entry.claims.some((item) => item.claim_id === id)) entry.claims.push(claim);
    }
  }
  return {
    entries: [...cited.values()],
    missingCount: missing.size,
    references(ids: string[]) {
      const numbers = new Set<number>();
      for (const id of ids) {
        const claim = byClaim.get(id);
        const entry = claim && cited.get(claim.article_id);
        if (entry) numbers.add(entry.number);
      }
      return [...numbers].sort((a, b) => a - b);
    },
  };
}
