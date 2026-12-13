import type { ReactNode } from "react";
import { citationIndex } from "@/lib/editorial-citations";
import { safeExternalUrl } from "@/lib/format";
import type { CitedText, EditorialDraft, OriginalClaim, OriginalReport } from "@/lib/editorial-types";

type Props = {
  draft: EditorialDraft;
  source: { reports: OriginalReport[]; claims: OriginalClaim[] };
  sidebar: ReactNode;
  internal?: boolean;
};

export function EditorialContent({ draft, source, sidebar, internal = false }: Props) {
  const citations = citationIndex(draft, source.reports, source.claims);
  function refs(ids: string[]) {
    return <span className="editorial-citations">{citations.references(ids).map((number) =>
      <a key={number} href={`#original-${number}`} aria-label={`Quelle ${number}`}>[{number}]</a>
    )}</span>;
  }
  function section(id: string, title: string, blocks: CitedText[]) {
    if (!blocks.length) return null;
    return <section className="analysis-section" id={id}>
      <h2>{title}</h2>
      <div className="editorial-prose">{blocks.map((block, index) =>
        <p key={index}>{block.text} {refs(block.claim_ids)}</p>
      )}</div>
    </section>;
  }
  if (!internal && citations.missingCount > 0) {
    throw new Error("Unresolved citation in authorized editorial analysis");
  }
  return (
      <div className="analysis-layout">
        <div className="analysis-main">
          {section("summary", "Das Wichtigste", draft.summary)}
          {section("common-ground", "Was mehrere Quellen berichten", draft.common_ground)}
          {draft.perspectives.length > 0 && <section className="analysis-section" id="perspectives">
            <h2>Positionen und Perspektiven</h2>
            <div className="editorial-perspectives">{draft.perspectives.map((perspective, index) =>
              <article className="statement-card" key={index}>
                <p className="eyebrow">Perspektive {index + 1}</p>
                <h3>{perspective.actor}</h3>
                <p>{perspective.position} {refs(perspective.claim_ids)}</p>
              </article>
            )}</div>
          </section>}
          {section("differences", "Unterschiede in der Darstellung", draft.differences)}
          {section("international", "Internationaler Vergleich", draft.international_comparison)}
          {section("questions", "Offene Fragen", draft.open_questions)}
          <section className="analysis-section" id="originals">
            <h2>Originalquellen und Belege</h2>
            <p className="section-description">Die Nummern im Text führen zu den tatsächlich verwendeten Originalberichten. Aussagen bleiben in ihrer Originalsprache.</p>
            {citations.missingCount > 0 && <p className="editorial-warning">{citations.missingCount} nicht auflösbare Quellenreferenzen – nicht veröffentlichbar.</p>}
            <div className="statement-stack">{citations.entries.map(({ number, report, claims }) => {
              const url = safeExternalUrl(report.url);
              return <article className="statement-card" id={`original-${number}`} key={number}>
                <p className="eyebrow">[{number}] · {report.source_name} · {report.country ?? "Land unbekannt"} · {report.language ?? "Sprache unbekannt"}</p>
                <h3>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{report.title}</a> : report.title}</h3>
                {internal && !!report.dependency_warnings?.length && <p className="editorial-warning">
                  Quellenabhängigkeit ungeklärt: {report.dependency_warnings.join(", ")}
                </p>}
                <details className="statement-details"><summary>Originalaussagen ({claims.length})</summary>
                  <div className="statement-source-list">{claims.map((claim) =>
                    <div className="statement-source" key={claim.claim_id}>
                      <p>{claim.text}</p>
                      {claim.attributed_holders.length > 0 && <small>Zugeschrieben: {claim.attributed_holders.join(", ")}</small>}
                      {claim.evidence.map((evidence, index) => <blockquote key={index}>{evidence}</blockquote>)}
                    </div>
                  )}</div>
                </details>
              </article>;
            })}</div>
          </section>
        </div>
        <aside className="analysis-sidebar">{sidebar}</aside>
      </div>
  );
}
