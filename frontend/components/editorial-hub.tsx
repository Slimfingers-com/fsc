import Link from "next/link";
import { listPublicEditorialGenerations } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { PublicEditorialList, PublicEditorialSummary } from "@/lib/editorial-types";

function Metrics({ item }: { item: PublicEditorialSummary }) {
  return <div className="editorial-card-metrics">
    <span><strong>{item.independent_media}</strong> unabhängige Medien</span>
    <span><strong>{item.original_reports}</strong> Originalberichte</span>
    <span><strong>{item.perspectives}</strong> Perspektiven</span>
    {item.countries.length > 0 && <span>Quellen aus {item.countries.length} {item.countries.length === 1 ? "Land" : "Ländern"}</span>}
  </div>;
}

function DebateCard({ item, featured }: { item: PublicEditorialSummary; featured?: boolean }) {
  return (
    <Link href={`/analysen/${item.generation_id}`} className={featured ? "editorial-feature" : "editorial-card"}>
      <p className="eyebrow">{featured ? "IM FOKUS · " : "DEBATTENANALYSE · "}{formatDate(item.authorized_at)}</p>
      <h2>{item.title}</h2>
      <p>{item.excerpt}</p>
      <Metrics item={item} />
      <span className="text-link">Analyse und Originalquellen ansehen <span aria-hidden="true">→</span></span>
    </Link>
  );
}

export async function EditorialHub({ home = false }: { home?: boolean }) {
  let result: PublicEditorialList | null = null;
  try {
    result = await listPublicEditorialGenerations();
  } catch {
    // Fail closed. Never fill gaps with legacy events or raw news.
  }
  const items = result?.items ?? [];
  return <>
    <section className="editorial-hub-hero" id={home ? "editorial-public-home" : "editorial-public-intro"}>
      <p className="eyebrow">FSC · INTERNATIONALE QUELLEN · DEUTSCHE ANALYSEN</p>
      <h1 id={home ? "home-title" : "debates-title"}>{home ? <>Eine Debatte.<br /><em>Mehrere Perspektiven.</em></> : "Debatten im Vergleich"}</h1>
      <p className="lead">Verstehe, worüber gestritten wird, welche Positionen belegt sind und welche Fragen offenbleiben. FSC vergleicht internationale Originalberichte und fasst sie auf Deutsch zusammen.</p>
    </section>
    <section className="section" id="editorial-index">
      <div className="section-heading">
        <div><p className="eyebrow">REDAKTIONELLE ANALYSEN</p><h2>Aktuelle Debatten</h2></div>
        {home && <Link href="/analysen" className="text-link">Alle Analysen →</Link>}
      </div>
      {(result === null || result.incomplete) && <div className="empty" id="editorial-unavailable" role="status">Die aktuelle Prüfung aller Analysen ist vorübergehend nicht vollständig verfügbar. Es werden keine ungeprüften Meldungen ergänzt.</div>}
      {items.length > 0 && <>
        <DebateCard item={items[0]} featured />
        <div className="editorial-card-grid">{items.slice(1).map(item => <DebateCard item={item} key={item.generation_id} />)}</div>
      </>}
      {result && !result.incomplete && items.length === 0 && <div className="empty">Aktuell erfüllt noch keine freigegebene Debatte alle Veröffentlichungskriterien. Neue Analysen erscheinen erst nach vollständiger Prüfung.</div>}
      <div className="editorial-method">
        <p className="eyebrow">WIE FSC AUSWÄHLT</p>
        <h2>Quellenvielfalt statt Nachrichtenmenge</h2>
        <p>Jede veröffentlichte Analyse stützt sich auf mindestens fünf unabhängige Medien, acht relevante Originalberichte und zwei tatsächlich unterschiedliche Perspektiven. Mehrere Kopien einer Agenturmeldung werden nicht als unabhängige Medien gewertet. Reine Sachmeldungen bleiben außerhalb dieser Auswahl.</p>
        <p>Die Zusammenfassungen werden mit KI-Unterstützung erstellt und anhand der verwendeten Quellen geprüft. FSC bewertet nicht die politische Haltung oder Glaubwürdigkeit einzelner Medien und erfindet keine Gegenpositionen.</p>
      </div>
    </section>
  </>;
}
