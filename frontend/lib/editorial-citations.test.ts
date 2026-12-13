import { describe, expect, it } from "vitest";
import { citationIndex } from "./editorial-citations";
import type { EditorialDraft, OriginalReport, OriginalClaim } from "./editorial-types";

describe("editorial citations", () => {
  it("numbers only used original reports, deduplicates and flags unknown claims", () => {
    const draft: EditorialDraft = {
      language: "de", is_debate: true, title: "Test", selection_reason: "Test",
      summary: [{ text: "Text", claim_ids: ["c2", "c1", "unknown", "c3"] }],
      common_ground: [], perspectives: [], differences: [], open_questions: [],
      international_comparison: [],
    };
    const report = (id: string): OriginalReport => ({
      article_id: id, source_id: id, source_name: id, country: "DE", language: "de",
      title: id, url: "https://example.org/" + id, confirmation_role: "editorial",
      independence_key: id,
    });
    const claim = (id: string, article: string): OriginalClaim => ({
      claim_id: id, article_id: article, group_id: "g", text: id, attributed_holders: [], evidence: [],
    });
    const result = citationIndex(draft, [report("a"), report("b"), report("unused")],
      [claim("c1", "a"), claim("c2", "b"), claim("c3", "b")]);
    expect(result.entries.map((entry) => entry.report.article_id)).toEqual(["b", "a"]);
    expect(result.entries[0].claims.map((item) => item.claim_id)).toEqual(["c2", "c3"]);
    expect(result.references(["c1", "c2", "c3"])).toEqual([1, 2]);
    expect(result.missingCount).toBe(1);
  });
});
