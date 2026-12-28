"""Retrieval en Qdrant: denso (baseline) o híbrido (denso + BM25 fusionados con RRF)."""

from __future__ import annotations

from dataclasses import dataclass

from qdrant_client import models

from app.core.config import PipelineFlags, get_settings
from app.ingestion.curation import NO_VIGENTES
from app.ingestion.indexer import qdrant, sparse_embed_query
from app.llm.vertex import embed_query


@dataclass
class Hit:
    chunk_id: str
    score: float
    payload: dict

    @property
    def parent_id(self) -> str:
        return self.payload["parent_id"]


def _filter(doc_ids: list[str] | None, solo_vigente: bool = True) -> models.Filter:
    """Por defecto deja fuera los textos que no rigen hoy (ver ingestion/curation.py)."""
    excluir = NO_VIGENTES if solo_vigente else ["indice"]
    return models.Filter(
        must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids))]
        if doc_ids
        else None,
        must_not=[models.FieldCondition(key="estado", match=models.MatchAny(any=excluir))],
    )


def search(
    query: str,
    flags: PipelineFlags,
    top_k: int | None = None,
    doc_ids: list[str] | None = None,
    solo_vigente: bool = True,
) -> list[Hit]:
    s = get_settings()
    top_k = top_k or s.top_k_retrieve
    suffix = "_ctx" if flags.contextual_chunks else ""
    dense_vec = embed_query(query)
    flt = _filter(doc_ids, solo_vigente)

    def _query(vec: list[float] | models.SparseVector, using: str, limit: int) -> list[Hit]:
        resp = qdrant().query_points(
            s.qdrant_collection,
            query=vec,
            using=using,
            query_filter=flt,
            limit=limit,
            with_payload=True,
        )
        return [
            Hit(chunk_id=p.payload["chunk_id"], score=p.score, payload=p.payload)
            for p in resp.points
        ]

    if not flags.hybrid_search:
        return _query(dense_vec, f"dense{suffix}", top_k)

    dense_hits = _query(dense_vec, f"dense{suffix}", top_k * 2)
    sparse_hits = _query(sparse_embed_query(query), f"bm25{suffix}", top_k * 2)
    return weighted_rrf(
        [(dense_hits, 1.0), (sparse_hits, flags.sparse_weight)],
        k=s.rrf_k,
    )[:top_k]


def weighted_rrf(rankings: list[tuple[list[Hit], float]], k: int = 60) -> list[Hit]:
    """Reciprocal Rank Fusion con pesos: score(d) = Σ peso_i / (k + posición_i(d)).

    Se hace en el cliente (y no con la fusión nativa de Qdrant) para poder dar distinto peso a
    cada buscador: en este corpus BM25 aporta en preguntas con términos exactos pero mete ruido
    en preguntas parafraseadas.
    """
    scores: dict[str, float] = {}
    first_seen: dict[str, Hit] = {}
    for hits, weight in rankings:
        for rank, h in enumerate(hits, start=1):
            scores[h.chunk_id] = scores.get(h.chunk_id, 0.0) + weight / (k + rank)
            first_seen.setdefault(h.chunk_id, h)
    ordered = sorted(scores, key=scores.__getitem__, reverse=True)
    return [Hit(chunk_id=c, score=scores[c], payload=first_seen[c].payload) for c in ordered]


def search_dense_vector(
    vector: list[float], flags: PipelineFlags, top_k: int, solo_vigente: bool = True
) -> list[Hit]:
    """Búsqueda densa con un vector ya calculado (p. ej. el embedding del pasaje HyDE)."""
    s = get_settings()
    suffix = "_ctx" if flags.contextual_chunks else ""
    resp = qdrant().query_points(
        s.qdrant_collection,
        query=vector,
        using=f"dense{suffix}",
        query_filter=_filter(None, solo_vigente),
        limit=top_k,
        with_payload=True,
    )
    return [
        Hit(chunk_id=p.payload["chunk_id"], score=p.score, payload=p.payload) for p in resp.points
    ]


def fetch_chunks(article_ids: list[str], limit: int = 40) -> list[Hit]:
    """Chunks de artículos concretos (los que aporta el grafo de referencias)."""
    if not article_ids:
        return []
    points, _ = qdrant().scroll(
        get_settings().qdrant_collection,
        scroll_filter=models.Filter(
            must=[models.FieldCondition(key="parent_id", match=models.MatchAny(any=article_ids))]
        ),
        limit=limit,
        with_payload=True,
    )
    return [Hit(chunk_id=p.payload["chunk_id"], score=0.0, payload=p.payload) for p in points]


def fetch_articles(article_ids: list[str]) -> dict[str, dict]:
    """Artículos completos (parents) por ID, para small-to-big."""
    from app.ingestion.indexer import articles_collection

    if not article_ids:
        return {}
    points, _ = qdrant().scroll(
        articles_collection(),
        scroll_filter=models.Filter(
            must=[models.FieldCondition(key="article_id", match=models.MatchAny(any=article_ids))]
        ),
        limit=len(article_ids),
        with_payload=True,
    )
    return {p.payload["article_id"]: p.payload for p in points}
