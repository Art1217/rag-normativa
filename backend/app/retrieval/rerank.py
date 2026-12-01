"""Reranking con Vertex AI Ranking API (cross-encoder gestionado por Google).

Retrieval vs. reranking:
  - El retrieval (embeddings/BM25) compara vectores calculados POR SEPARADO para la pregunta y
    para cada chunk: rápido, sirve para filtrar miles de chunks, pero es "aproximado".
  - El reranker lee la pregunta y cada candidato JUNTOS (cross-encoder) y puntúa su relevancia:
    más lento y caro, por eso solo se aplica a los ~30 candidatos del retrieval.
"""

from __future__ import annotations

import threading

from google.api_core import exceptions as gexc
from google.cloud import discoveryengine_v1 as de
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import get_settings
from app.ingestion.models import Chunk
from app.llm.vertex import tracker
from app.retrieval.hybrid import Hit

MAX_RECORDS = 100  # límite de la API por consulta


_client_obj: de.RankServiceClient | None = None
_lock = threading.Lock()


def _client() -> de.RankServiceClient:
    global _client_obj
    with _lock:
        if _client_obj is None:
            _client_obj = de.RankServiceClient()
        return _client_obj


@retry(
    retry=retry_if_exception_type(
        (gexc.ServiceUnavailable, gexc.ResourceExhausted, gexc.InternalServerError)
    ),
    wait=wait_exponential(multiplier=1, min=1, max=30),
    stop=stop_after_attempt(6),
    reraise=True,
)
def _rank(request: de.RankRequest) -> de.RankResponse:
    return _client().rank(request=request)


def rerank(query: str, hits: list[Hit], with_context: bool = False) -> list[Hit]:
    """Reordena TODOS los hits por relevancia (el recorte a top_k lo hace quien llama)."""
    if not hits:
        return hits
    s = get_settings()
    records = []
    for h in hits[:MAX_RECORDS]:
        c = Chunk.model_validate(h.payload)
        content = f"{c.context}\n{c.text}" if with_context and c.context else c.text
        records.append(de.RankingRecord(id=h.chunk_id, title=c.header(), content=content))
    cfg = _client().ranking_config_path(
        project=s.gcp_project, location="global", ranking_config="default_ranking_config"
    )
    resp = _rank(
        de.RankRequest(
            ranking_config=cfg,
            model=s.ranking_model,
            query=query,
            top_n=len(records),
            records=records,
        )
    )
    tracker.add(s.ranking_model, 1)  # se cobra por consulta
    by_id = {h.chunk_id: h for h in hits}
    return [Hit(chunk_id=r.id, score=r.score, payload=by_id[r.id].payload) for r in resp.records]
