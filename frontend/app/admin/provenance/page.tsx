import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AdminSignOutButton } from "@/components/admin-auth-buttons";
import { hasAdminSession } from "@/lib/admin-auth";
import { listProvenanceReviewQueue } from "@/lib/admin-api";
import { safeExternalUrl } from "@/lib/format";
import type { ProvenanceReviewStatus } from "@/lib/types";
import { reviewProvenance } from "../actions";

export const metadata: Metadata = { title: "Provenance Review" };
export const dynamic = "force-dynamic";

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };
const statuses: ProvenanceReviewStatus[] = ["pending", "verified", "rejected"];

function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function ProvenanceReviewPage({ searchParams }: Props) {
  if (!(await hasAdminSession())) redirect("/admin/login");
  const raw = await searchParams;
  const rawStatus = one(raw.status);
  const status: ProvenanceReviewStatus = statuses.includes(rawStatus as ProvenanceReviewStatus)
    ? rawStatus as ProvenanceReviewStatus : "pending";
  const page = Math.max(1, Number.parseInt(one(raw.page) ?? "1", 10) || 1);
  const limit = 25;
  const scope = one(raw.scope) === "all" ? "all" : "editorial";
  const result = await listProvenanceReviewQueue(status, (page - 1) * limit, limit, scope === "editorial");
  const pages = Math.max(1, Math.ceil(result.total / limit));

  return (
    <section className="section top-space">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Administration</p>
          <h1>Quellenabhängigkeiten prüfen</h1>
          <p className="lead compact">{result.total} Einträge mit Status {status}.</p>
          <p>Aktuelle Debatten zuerst: Agenturhinweise prüfen, ohne ihre Unabhängigkeit automatisch zu bestätigen.</p>
        </div>
        <div className="card-actions">
          <Link className="button secondary" href="/admin/editorial">Analyse-Vorschau</Link>
          <AdminSignOutButton />
        </div>
      </div>
      <nav className="admin-tabs" aria-label="Review-Status">
        {statuses.map((item) => (
          <Link key={item} className={item === status ? "active" : ""} href={`/admin/provenance?status=${item}&scope=${scope}`}>
            {item}
          </Link>
        ))}
      </nav>
      <nav className="admin-tabs" aria-label="Prüfbereich">
        <Link className={scope === "editorial" ? "active" : ""} href={`/admin/provenance?status=${status}&scope=editorial`}>Aktuelle Analysekandidaten</Link>
        <Link className={scope === "all" ? "active" : ""} href={`/admin/provenance?status=${status}&scope=all`}>Alle Artikel</Link>
      </nav>
      <div className="stack">
        {result.items.map((item) => {
          const articleUrl = safeExternalUrl(item.article_url);
          return (
          <article className="card provenance-card" key={item.provenance_id}>
            <div className="provenance-heading">
              <div>
                <p className="eyebrow">{item.upstream_source_name} → {item.publisher_source_name}</p>
                <h3>{item.article_title ?? "Artikel ohne Titel"}</h3>
              </div>
              <strong className="confidence">{Math.round(item.confidence * 100)} %</strong>
            </div>
            <div className="meta-row">
              <span>{item.relation_kind}</span><span>{item.detection_method}</span>
              <span>{item.article_author ?? "Autor unbekannt"}</span>
              <span>{item.article_published_at ? new Date(item.article_published_at).toLocaleString("de-DE") : "Datum unbekannt"}</span>
            </div>
            {item.notes ? <p>{item.notes}</p> : null}
            {item.article_lead && <details><summary>Gespeicherter Artikelanfang zur Prüfung</summary><p>{item.article_lead}</p></details>}
            <div className="card-actions">
              {articleUrl ? <a className="button secondary" href={articleUrl} target="_blank" rel="noreferrer">Original öffnen</a> : null}
              {statuses.filter((target) => target !== item.review_status).map((target) => (
                <form action={reviewProvenance} key={target}>
                  <input type="hidden" name="article_id" value={item.article_id} />
                  <input type="hidden" name="provenance_id" value={item.provenance_id} />
                  <input type="hidden" name="review_status" value={target} />
                  <button className={target === "verified" ? "" : "button secondary"} type="submit">{target}</button>
                </form>
              ))}
            </div>
          </article>
          );
        })}
        {result.items.length === 0 ? <div className="empty">Keine Einträge.</div> : null}
      </div>
      <div className="pagination">
        {page > 1 ? <Link className="button secondary" href={`/admin/provenance?status=${status}&scope=${scope}&page=${page - 1}`}>Zurück</Link> : <span />}
        <span>Seite {page} von {pages}</span>
        {page < pages ? <Link className="button secondary" href={`/admin/provenance?status=${status}&scope=${scope}&page=${page + 1}`}>Weiter</Link> : <span />}
      </div>
    </section>
  );
}
