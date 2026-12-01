"""Retrieval en Qdrant: denso (baseline) o híbrido (denso + BM25 fusionados con RRF)."""

from __future__ import annotations

from dataclasses import dataclass

from qdrant_client import models

from app.core.config import PipelineFlags, get_settings
from app.ingestion.indexer import qdrant, sparse_embed
from app.llm.vertex import embed_query


@dataclass
class Hit:
    chunk_id: str
    score: float
    payload: dict

    @property
    def parent_id(self) -> str:
        return self.payload["parent_id"]


def _filter(doc_ids: list[str] | None) -> models.Filter | None:
    if not doc_ids:
        return None
    return models.Filter(
        must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids))]
    )


def search(
    query: str,
    flags: PipelineFlags,
    top_k: int | None = None,
    doc_ids: list[str] | None = None,
) -> list[Hit]:
    s = get_settings()
    top_k = top_k or s.top_k_retrieve
    suffix = "_ctx" if flags.contextual_chunks else ""
    dense_vec = embed_query(query)
    flt = _filter(doc_ids)

    if flags.hybrid_search:
        sparse_vec = sparse_embed([query])[0]
        resp = qdrant().query_points(
            s.qdrant_collection,
            prefetch=[
                models.Prefetch(
                    query=dense_vec, using=f"dense{suffix}", limit=top_k * 2, filter=flt
                ),
                models.Prefetch(
                    query=sparse_vec, using=f"bm25{suffix}", limit=top_k * 2, filter=flt
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=top_k,
            with_payload=True,
        )
    else:
        resp = qdrant().query_points(
            s.qdrant_collection,
            query=dense_vec,
            using=f"dense{suffix}",
            query_filter=flt,
            limit=top_k,
            with_payload=True,
        )
    return [
        Hit(chunk_id=p.payload["chunk_id"], score=p.score, payload=p.payload) for p in resp.points
    ]
