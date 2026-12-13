import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { EditorialContent } from "@/components/editorial-content";
import { getPublicEditorialGeneration } from "@/lib/api";
import { editorialPublicEnabled } from "@/lib/editorial-public-mode";
import { formatDate } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Debattenanalyse" };
type Props = { params: Promise<{ generationId: string }> };

export default async function PublicEditorialPage({ params }: Props) {
  if (!editorialPublicEnabled()) notFound();
  const { generationId } = await params;
  if (!/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(generationId)) notFound();
  const item = await getPublicEditorialGeneration(generationId);
  if (!item) notFound();
  return <>
    <nav className="article-breadcrumb" aria-label="Pfadnavigation"><Link href="/">Startseite</Link><span>/</span><Link href="/analysen">Debatten</Link><span>/</span><span>Analyse</span></nav>
    <header className="analysis-hero">
      <p className="eyebrow">DEBATTENANALYSE · {formatDate(item.authorized_at)}</p>
      <h1>{item.title}</h1>
      <div className="reading-meta">
        <span><strong>{item.independent_media}</strong> unabhängige Medien</span>
        <span><strong>{item.original_reports}</strong> Originalberichte</span>
        <span><strong>{item.perspectives}</strong> Perspektiven</span>
      </div>
      <nav className="analysis-anchor-nav" aria-label="Inhalt">
        <a href="#summary">Das Wichtigste</a><a href="#perspectives">Perspektiven</a><a href="#originals">Originalquellen</a>
      </nav>
    </header>
    <EditorialContent draft={item.draft} source={item.source} sidebar={
      <div className="reading-aside-card">
        <p className="eyebrow">Einordnung und Methode</p>
        <h2>Warum diese Debatte?</h2>
        <p>{item.draft.selection_reason}</p>
        <h3>Quellenbasis</h3>
        <p>Die Analyse ist auf Deutsch verfasst. Die verlinkten Originalberichte und zitierten Aussagen bleiben in ihrer Originalsprache.</p>
        {item.countries.length > 0 && <p>Herkunft der verwendeten Quellen: {item.countries.join(", ")}.</p>}
        <h3>Was die Prüfung bedeutet</h3>
        <p>Die Darstellung wurde anhand ihrer Quellen geprüft. Das ist kein Wahrheitsurteil über alle zugeschriebenen Aussagen und keine Aussage über die Glaubwürdigkeit der Medien.</p>
      </div>
    } />
  </>;
}
