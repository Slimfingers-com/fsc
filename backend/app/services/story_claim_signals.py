"""Read bounded current claim vectors, never substitute them for article embeddings."""
from sqlalchemy import text
from app.clustering.provider import ClaimSignal


def load_claim_signals(db, article_ids):
    if not article_ids:
        return {}
    result = {}
    # Use indexed article IDs and bound returned vectors per article.
    for start in range(0, len(article_ids), 100):
        rows = db.execute(text("""
            SELECT a.article_id, q.claim_hash, q.semantic_model, q.semantic_embedding
            FROM unnest(CAST(:ids AS uuid[])) AS a(article_id)
            JOIN LATERAL (
                SELECT claim_hash, semantic_model, semantic_embedding
                FROM article_claims
                WHERE article_id=a.article_id AND deleted_at IS NULL
                    AND semantic_embedding IS NOT NULL AND cardinality(semantic_embedding)>0
                    AND semantic_model IS NOT NULL
                    AND semantic_input_hash=claim_hash AND confidence>=0.7
                ORDER BY confidence DESC, sentence_index, id LIMIT 4
            ) q ON TRUE
        """), {"ids": article_ids[start:start+100]}).all()
        for aid, digest, model, vector in rows:
            if vector:
                result.setdefault(aid, []).append(ClaimSignal(digest, model, tuple(vector)))
    return {aid: tuple(items) for aid, items in result.items()}
