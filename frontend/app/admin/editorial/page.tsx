import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AdminSignOutButton } from "@/components/admin-auth-buttons";
import { hasAdminSession } from "@/lib/admin-auth";
import { listEditorialGenerations } from "@/lib/admin-api";
import { formatDate } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Redaktionelle Vorschau", robots: { index: false, follow: false } };

const statuses = { not_reviewed: "Noch nicht geprüft", passed: "KI-Prüfung bestanden", failed: "KI-Prüfung nicht bestanden" };

export default async function EditorialAdminPage() {
  if (!(await hasAdminSession())) redirect("/admin/login");
  const items = await listEditorialGenerations();
  return (
    <section className="section top-space">
      <div className="section-heading">
        <div>
          <p className="eyebrow">FSC · Interner Redaktionsbereich</p>
          <h1>Analysen in Vorbereitung</h1>
          <p className="lead compact">Entwürfe, Originalquellen und dokumentierte Qualitätsprüfungen. Keine Veröffentlichung.</p>
        </div>
        <div className="card-actions"><Link href="/admin/provenance">Quellenprüfung</Link><AdminSignOutButton /></div>
      </div>
      <div className="stack">
        {items.map((item) => (
          <article className="card provenance-card" key={item.id}>
            <p className="eyebrow">{statuses[item.review_status]} · {formatDate(item.created_at)}</p>
            <h2><Link href={`/admin/editorial/${item.id}`}>{item.title}</Link></h2>
            <div className="meta-row">
              <span>{item.independent_media} unabhängige Medien</span>
              <span>{item.original_reports} zitierte Berichte</span>
              <span>{item.perspectives} mögliche Perspektiven</span>
            </div>
            <div className="card-actions"><Link className="button secondary" href={`/admin/editorial/${item.id}`}>Entwurf und Prüfung ansehen</Link></div>
          </article>
        ))}
        {items.length === 0 && <div className="empty">Noch keine gespeicherten Entwürfe.</div>}
      </div>
    </section>
  );
}
