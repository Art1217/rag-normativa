"""Etapa de retrieval completa: (transformación de query) → búsqueda → (rerank).

La usan tanto el pipeline de respuesta como la evaluación de solo-retrieval, así ambas miden
exactamente lo mismo.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from app.core.config import PipelineFlags, get_settings
from app.retrieval.hybrid import Hit, search, search_dense_vector, weighted_rrf


def retrieve(
    question: str,
    flags: PipelineFlags,
    timings: dict[str, float] | None = None,
    trace: dict | None = None,
) -> list[Hit]:
    s = get_settings()
    t = timings if timings is not None else {}
    tr = trace if trace is not None else {}

    t0 = time.perf_counter()
    if flags.query_rewrite:
        from app.llm.vertex import embed_documents
        from app.retrieval.query_transform import rewrite_query

        rw = rewrite_query(question)
        t["query_rewrite"] = time.perf_counter() - t0
        tr["rewritten_queries"] = rw.queries
        tr["hyde_passage"] = rw.hypothetical_passage
        t0 = time.perf_counter()
        queries = [question, *rw.queries]
        with ThreadPoolExecutor(len(queries) + 1) as pool:
            rankings = list(pool.map(lambda q: search(q, flags, top_k=s.top_k_retrieve), queries))
            hyde_vec = embed_documents([rw.hypothetical_passage])[0]
            rankings.append(search_dense_vector(hyde_vec, flags, top_k=s.top_k_retrieve))
        # La pregunta original pesa el doble: las reformulaciones ayudan, pero pueden desviarse.
        weights = [2.0] + [1.0] * (len(rankings) - 1)
        hits = weighted_rrf(list(zip(rankings, weights, strict=True)), k=s.rrf_k)
        hits = hits[: s.top_k_retrieve]
    else:
        hits = search(question, flags, top_k=s.top_k_retrieve)
    t["retrieval"] = time.perf_counter() - t0

    if flags.rerank:
        from app.retrieval.rerank import rerank

        t0 = time.perf_counter()
        hits = rerank(question, hits, with_context=flags.contextual_chunks)
        t["rerank"] = time.perf_counter() - t0
    return hits
