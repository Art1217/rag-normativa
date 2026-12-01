"""Etapa de retrieval completa: (transformación de query) → búsqueda → (rerank).

Está escrita como generador de eventos (`retrieve_steps`) para que la API pueda mostrar el
progreso en vivo; `retrieve()` la consume entera y es lo que usa la evaluación, así ambas
miden exactamente lo mismo.
"""

from __future__ import annotations

import time
from collections.abc import Generator

from app.core.config import PipelineFlags, get_settings
from app.llm.vertex import map_in_threads
from app.retrieval.hybrid import Hit, search, search_dense_vector, weighted_rrf

Event = dict


def stage(name: str, status: str, **data: object) -> Event:
    return {"type": "stage", "stage": name, "status": status, **data}


def retrieve_steps(question: str, flags: PipelineFlags) -> Generator[Event, None, list[Hit]]:
    s = get_settings()

    if flags.query_rewrite:
        from app.llm.vertex import embed_documents
        from app.retrieval.query_transform import rewrite_query

        yield stage("query_rewrite", "start")
        t0 = time.perf_counter()
        rw = rewrite_query(question)
        yield stage(
            "query_rewrite",
            "done",
            ms=int((time.perf_counter() - t0) * 1000),
            queries=rw.queries,
            hyde=rw.hypothetical_passage,
        )

        yield stage("retrieval", "start")
        t0 = time.perf_counter()
        queries = [question, *rw.queries]
        rankings = map_in_threads(
            lambda q: search(q, flags, top_k=s.top_k_retrieve), queries, workers=len(queries)
        )
        hyde_vec = embed_documents([rw.hypothetical_passage])[0]
        rankings.append(search_dense_vector(hyde_vec, flags, top_k=s.top_k_retrieve))
        # La pregunta original pesa el doble: las reformulaciones ayudan, pero pueden desviarse.
        weights = [2.0] + [1.0] * (len(rankings) - 1)
        hits = weighted_rrf(list(zip(rankings, weights, strict=True)), k=s.rrf_k)
        hits = hits[: s.top_k_retrieve]
    else:
        yield stage("retrieval", "start")
        t0 = time.perf_counter()
        hits = search(question, flags, top_k=s.top_k_retrieve)
    mode = "híbrida" if flags.hybrid_search else "densa"
    yield stage(
        "retrieval",
        "done",
        ms=int((time.perf_counter() - t0) * 1000),
        n=len(hits),
        mode=mode + (" + contexto" if flags.contextual_chunks else ""),
    )

    if flags.rerank:
        from app.retrieval.rerank import rerank

        yield stage("rerank", "start")
        t0 = time.perf_counter()
        hits = rerank(question, hits, with_context=flags.contextual_chunks)
        yield stage("rerank", "done", ms=int((time.perf_counter() - t0) * 1000))
    return hits


def retrieve(
    question: str,
    flags: PipelineFlags,
    timings: dict[str, float] | None = None,
    trace: dict | None = None,
) -> list[Hit]:
    """Versión no-streaming (evaluación). Rellena timings/trace a partir de los eventos."""
    t = timings if timings is not None else {}
    tr = trace if trace is not None else {}
    gen = retrieve_steps(question, flags)
    while True:
        try:
            ev = next(gen)
        except StopIteration as stop:
            return stop.value
        if ev["status"] == "done":
            t[ev["stage"]] = ev.get("ms", 0) / 1000
            if ev["stage"] == "query_rewrite":
                tr["rewritten_queries"] = ev["queries"]
                tr["hyde_passage"] = ev["hyde"]
