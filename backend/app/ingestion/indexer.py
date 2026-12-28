"""Indexación en Qdrant.

Una sola colección con varios *named vectors* por punto:
  - dense      : embedding de Gemini del texto (encabezado + chunk)
  - bm25       : vector disperso BM25 (palabras clave), con IDF calculado por Qdrant
  - dense_ctx  : igual que dense pero con el contexto generado por LLM antepuesto
  - bm25_ctx   : igual que bm25 con el contexto
Así el ablation solo cambia qué vector se consulta, sin duplicar colecciones.

Los artículos completos (parents) van en una segunda colección sin vectores, para small-to-big.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from functools import lru_cache

from fastembed import SparseTextEmbedding
from qdrant_client import QdrantClient, models

from app.core.config import get_settings
from app.ingestion.models import Article, Chunk
from app.llm.vertex import embed_documents

BM25_MODEL = "Qdrant/bm25"
UPSERT_BATCH = 64
NAMESPACE = uuid.UUID("6f1c1b8e-2a49-4c47-9d2f-6a0f3f0e8b11")


def point_id(key: str) -> str:
    """UUID determinista: reindexar el mismo chunk sobrescribe en vez de duplicar."""
    return str(uuid.uuid5(NAMESPACE, key))


@lru_cache
def qdrant() -> QdrantClient:
    s = get_settings()
    return QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key, timeout=60)


@lru_cache
def bm25() -> SparseTextEmbedding:
    return SparseTextEmbedding(BM25_MODEL, language="spanish")


def sparse_embed(texts: list[str]) -> list[models.SparseVector]:
    """BM25 de documentos: pesos con frecuencia del término y normalización por longitud."""
    return [
        models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())
        for e in bm25().embed(texts)
    ]


def sparse_embed_query(text: str) -> models.SparseVector:
    """BM25 de la consulta: cada término pesa 1 (el IDF lo aplica Qdrant al buscar)."""
    e = next(iter(bm25().query_embed(text)))
    return models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())


def articles_collection() -> str:
    return f"{get_settings().qdrant_collection}_articles"


def ensure_collections(recreate: bool = False) -> None:
    s = get_settings()
    client = qdrant()
    name = s.qdrant_collection
    if recreate:
        client.delete_collection(name)
        client.delete_collection(articles_collection())
    if not client.collection_exists(name):
        dense = models.VectorParams(size=s.embedding_dim, distance=models.Distance.COSINE)
        sparse = models.SparseVectorParams(modifier=models.Modifier.IDF)
        client.create_collection(
            name,
            vectors_config={"dense": dense, "dense_ctx": dense},
            sparse_vectors_config={"bm25": sparse, "bm25_ctx": sparse},
        )
        for fld in ("doc_id", "materia", "parent_id"):
            client.create_payload_index(name, fld, models.PayloadSchemaType.KEYWORD)
    if not client.collection_exists(articles_collection()):
        client.create_collection(articles_collection(), vectors_config={})
        client.create_payload_index(
            articles_collection(), "article_id", models.PayloadSchemaType.KEYWORD
        )


def chunk_text(chunk: Chunk, with_context: bool = False) -> str:
    """Texto que se vectoriza: encabezado estructural + (contexto LLM) + fragmento."""
    parts = [chunk.header()]
    if with_context and chunk.context:
        parts.append(chunk.context)
    parts.append(chunk.text)
    return "\n".join(parts)


def _batches(items: list, n: int) -> Iterable[list]:
    for i in range(0, len(items), n):
        yield items[i : i + n]


def index_chunks(chunks: list[Chunk], with_context: bool = False) -> int:
    """Sube chunks con vectores base; si with_context, también los vectores *_ctx."""
    client = qdrant()
    name = get_settings().qdrant_collection
    for batch in _batches(chunks, UPSERT_BATCH):
        texts = [chunk_text(c) for c in batch]
        vectors: dict[str, list] = {
            "dense": embed_documents(texts),
            "bm25": sparse_embed(texts),
        }
        if with_context:
            ctx_texts = [chunk_text(c, with_context=True) for c in batch]
            vectors["dense_ctx"] = embed_documents(ctx_texts)
            vectors["bm25_ctx"] = sparse_embed(ctx_texts)
        points = [
            models.PointStruct(
                id=point_id(c.chunk_id),
                vector={k: v[i] for k, v in vectors.items()},
                payload={**c.model_dump(), "content_hash": c.content_hash},
            )
            for i, c in enumerate(batch)
        ]
        client.upsert(name, points=points, wait=True)
    return len(chunks)


def index_articles(articles: list[Article]) -> int:
    client = qdrant()
    for batch in _batches(articles, 256):
        points = [
            models.PointStruct(
                id=point_id(a.article_id),
                vector={},
                payload={**a.model_dump(), "article_id": a.article_id},
            )
            for a in batch
        ]
        client.upsert(articles_collection(), points=points, wait=True)
    return len(articles)


def curate_payloads(article_ids: list[str], payload: dict[str, str]) -> None:
    """Cambia metadatos (norma, vigencia) de los artículos y de todos sus chunks."""
    client = qdrant()
    chunks = get_settings().qdrant_collection
    client.create_payload_index(chunks, "estado", models.PayloadSchemaType.KEYWORD)
    for coleccion, campo in ((chunks, "parent_id"), (articles_collection(), "article_id")):
        for ids in _batches(article_ids, 200):
            condicion = models.FieldCondition(key=campo, match=models.MatchAny(any=ids))
            client.set_payload(
                coleccion, payload=payload, points=models.Filter(must=[condicion]), wait=True
            )
