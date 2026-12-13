export type EditorialSummary = {
  id: string;
  story_id: string;
  title: string;
  created_at: string;
  independent_media: number;
  original_reports: number;
  perspectives: number;
  review_status: "not_reviewed" | "passed" | "failed";
};

export type OriginalReport = {
  article_id: string;
  source_id: string;
  source_name: string;
  country: string | null;
  language: string | null;
  title: string;
  url: string;
  confirmation_role: string;
  independence_key: string;
  dependency_warnings?: string[];
};

export type OriginalClaim = {
  claim_id: string;
  article_id: string;
  group_id: string;
  text: string;
  attributed_holders: string[];
  evidence: string[];
};

export type CitedText = { text: string; claim_ids: string[] };
export type Perspective = { actor: string; position: string; claim_ids: string[] };
export type EditorialDraft = {
  language: string;
  is_debate: boolean;
  title: string;
  selection_reason: string;
  summary: CitedText[];
  common_ground: CitedText[];
  perspectives: Perspective[];
  differences: CitedText[];
  open_questions: CitedText[];
  international_comparison: CitedText[];
};

export type ReviewCheck = { verdict: "pass" | "fail" | "uncertain"; reason: string };
export type EditorialDetail = EditorialSummary & {
  current: boolean;
  current_decision?: null | { eligible: boolean; reasons: string[]; independent_media: number; original_reports: number; distinct_perspective_candidates: number };
  current_warned_reports?: OriginalReport[];
  model: string;
  draft: EditorialDraft;
  source: { reports: OriginalReport[]; claims: OriginalClaim[] };
  decision: { eligible: boolean; reasons: string[] };
  review: null | {
    passed: boolean;
    model: string;
    version: string;
    created_at: string;
    report: {
      same_event: ReviewCheck;
      genuine_debate: ReviewCheck;
      distinct_perspectives: ReviewCheck;
      fair_representation: ReviewCheck;
      uncertainty: ReviewCheck;
      german_fidelity: ReviewCheck;
      cross_source_comparison: ReviewCheck;
      blocks: (ReviewCheck & { block_id: string })[];
    };
  };
};


export type PublicEditorialSummary = {
  generation_id: string;
  story_id: string;
  title: string;
  excerpt: string;
  authorized_at: string;
  independent_media: number;
  original_reports: number;
  perspectives: number;
  countries: string[];
  languages: string[];
};

export type PublicEditorialList = { items: PublicEditorialSummary[]; incomplete: boolean };
export type PublicEditorialDetail = PublicEditorialSummary & {
  draft: EditorialDraft;
  source: { reports: OriginalReport[]; claims: OriginalClaim[] };
};
