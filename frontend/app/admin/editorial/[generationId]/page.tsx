import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { hasAdminSession } from "@/lib/admin-auth";
import { getEditorialGeneration } from "@/lib/admin-api";
import { EditorialContent } from "@/components/editorial-content";
import { formatDate } from "@/lib/format";
import type { ReviewCheck } from "@/lib/editorial-types";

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
  const live = item.current_decision;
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
        {" "} {review?.passed ? (item.current ? "KI-Prüfung bestanden, keine Veröffentlichungsfreigabe." : "Frühere KI-Prüfung bestanden – gilt nicht für den aktuellen Quellenstand.") : review ? "KI-Prüfung beanstandet." : "Noch nicht geprüft."}</div>
      <header className="analysis-hero">
        <p className="eyebrow">Redaktionelle Vorschau · {formatDate(item.created_at)}</p>
        <h1>{draft.title}</h1>
        <div className="reading-meta">
          <span><strong>{item.independent_media}</strong> unabhängige Medien</span>
          <span><strong>{item.original_reports}</strong> Originalberichte</span>
          <span><strong>{item.perspectives}</strong> mögliche Perspektiven</span>
        </div>
      </header>
      <EditorialContent draft={draft} source={source} internal sidebar={(
        <div className="reading-aside-card">
            <p className="eyebrow">Auswahl und Qualität</p>
            <h2>Warum diese Debatte?</h2>
            <p>{draft.selection_reason}</p>
            <p>Formale Prüfkriterien zum gespeicherten Stand: {item.decision.reasons.length ? item.decision.reasons.join(", ") : "Keine Beanstandungen"}</p>
            <h2>Aktuelle Quellenprüfung</h2>
            {live ? <>
              <p>{live.independent_media} unabhängige Medien · {live.original_reports} Originalberichte · {live.distinct_perspective_candidates} mögliche Perspektiven</p>
              <p>{live.reasons.length ? live.reasons.join(", ") : "Keine formalen Beanstandungen"}.</p>
              {(item.current_warned_reports ?? []).map(report => <div className="editorial-check" key={report.article_id}>
                <strong>{report.source_name}</strong><p>{report.title}</p><p>{report.dependency_warnings?.join(", ")}</p>
              </div>)}
              <Link href="/admin/provenance?scope=editorial" className="text-link">Quellenabhängigkeiten prüfen</Link>
            </> : <p>Kein aktueller integrierter Quellenstand verfügbar. Keine Freigabe möglich.</p>}
            <p>Die aktuelle Prüfung ist eine formale Diagnose, keine neue KI-Prüfung oder Freigabe.</p>
            {review && <><h2>Gespeicherte KI-Prüfung</h2>{(Object.keys(checkLabels) as (keyof typeof checkLabels)[]).map((key) =>
              check(checkLabels[key], review.report[key])
            )}<details><summary>Prüfung der einzelnen Textblöcke</summary>
              {review.report.blocks.map((block) => check(block.block_id, block))}
            </details></>}
          </div>
      )} />
    </>
  );
}
