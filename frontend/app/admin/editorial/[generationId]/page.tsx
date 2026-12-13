import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { hasAdminSession } from "@/lib/admin-auth";
import { getEditorialGeneration } from "@/lib/admin-api";
import { citationIndex } from "@/lib/editorial-citations";
import { formatDate, safeExternalUrl } from "@/lib/format";
import type { CitedText, ReviewCheck } from "@/lib/editorial-types";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Interner Analyseentwurf", robots: { index: false, follow: false } };

type Props = { params: Promise<{ generationId: string }> };
const checkLabels = {
  same_event: "Sachlicher Zusammenhang", genuine_debate: "Relevante Debatte",
  distinct_perspectives: "Unterschiedliche Positionen", fair_representation: "Faire Darstellung",
  uncertainty: "Unsicherheiten", german_fidelity: "Deutsche Wiedergabe",
  cross_source_comparison: "Quellenvergleich",
} as const;
const verdictLabels = { pass: "Bestanden", fail: "Beanstandet", uncertain: "Unklar" };

export default async function EditorialDetailPage({ params }: Props) {
  if (!(await hasAdminSession())) redirect("/admin/login");
  const { generationId } = await params;
  if (!/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(generationId)) notFound();
  const item = await getEditorialGeneration(generationId);
  if (!item) notFound();
  const { draft, source, review } = item;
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
  function check(name: string, value: ReviewCheck) {
    return <div key={name} className="editorial-check">
      <div><strong>{name}</strong><span className={`editorial-verdict ${value.verdict}`}>{verdictLabels[value.verdict]}</span></div>
      <p>{value.reason}</p>
    </div>;
  }
  return (
    <>
      <nav className="article-breadcrumb"><Link href="/admin/editorial">Interne Analysen</Link><span>/</span><span>Entwurf</span></nav>
      <div className="editorial-warning"><strong>Nicht veröffentlicht.</strong> {item.current ? "Quellenstand aktuell." : "Quellenstand nicht mehr aktuell – erneute Analyse erforderlich."}
        {" "} {review?.passed ? "KI-Prüfung bestanden, keine Veröffentlichungsfreigabe." : review ? "KI-Prüfung beanstandet." : "Noch nicht geprüft."}</div>
      <header className="analysis-hero">
        <p className="eyebrow">Redaktionelle Vorschau · {formatDate(item.created_at)}</p>
        <h1>{draft.title}</h1>
        <div className="reading-meta">
          <span><strong>{item.independent_media}</strong> unabhängige Medien</span>
          <span><strong>{item.original_reports}</strong> Originalberichte</span>
          <span><strong>{item.perspectives}</strong> mögliche Perspektiven</span>
        </div>
      </header>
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
        <aside className="analysis-sidebar">
          <div className="reading-aside-card">
            <p className="eyebrow">Auswahl und Qualität</p>
            <h2>Warum diese Debatte?</h2>
            <p>{draft.selection_reason}</p>
            <p>Formale Prüfkriterien: {item.decision.reasons.length ? item.decision.reasons.join(", ") : "Keine Beanstandungen"}</p>
            {review && <><h2>KI-Prüfung</h2>{(Object.keys(checkLabels) as (keyof typeof checkLabels)[]).map((key) =>
              check(checkLabels[key], review.report[key])
            )}<details><summary>Prüfung der einzelnen Textblöcke</summary>
              {review.report.blocks.map((block) => check(block.block_id, block))}
            </details></>}
          </div>
        </aside>
      </div>
    </>
  );
}
