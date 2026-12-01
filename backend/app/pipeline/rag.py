"""Pipeline RAG completo. Cada técnica se activa con su feature flag:

retrieve (query_rewrite → hybrid/dense → rerank)
  → top-k
  → [crag]         grader filtra fragmentos; si no queda ninguno, reformula y reintenta 1 vez
  → [small_to_big] cambia cada fragmento por su artículo completo
  → generación con citas
  → [verifier]     revisa afirmaciones vs. fuentes y corrige lo no respaldado
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.core.config import PipelineFlags, get_settings
from app.generation.prompts import (
    ANSWER_SYSTEM,
    NOT_FOUND,
    answer_prompt,
    format_context,
)
from app.ingestion.models import Chunk
from app.llm.vertex import generate
from app.pipeline.retrieve import retrieve
from app.retrieval.hybrid import Hit, fetch_articles

MAX_PARENT_CHARS = 6000


@dataclass
class RAGResult:
    question: str
    answer: str
    hits: list[Hit]  # ranking completo del retrieval (para métricas)
    context_hits: list[Hit]  # los que se pasaron al LLM, en orden de cita
    context_texts: list[str] = field(default_factory=list)  # texto exacto entregado al LLM
    timings: dict[str, float] = field(default_factory=dict)
    trace: dict = field(default_factory=dict)  # qué hizo cada técnica (para la UI y debugging)
    confidence: float | None = None

    @property
    def contexts(self) -> list[str]:
        return self.context_texts or [h.payload["text"] for h in self.context_hits]


def _chunk_block(hit: Hit) -> tuple[str, str]:
    chunk = Chunk.model_validate(hit.payload)
    return chunk.header(), chunk.text


def _parent_blocks(hits: list[Hit]) -> tuple[list[Hit], list[tuple[str, str]]]:
    """Small-to-big: un bloque por ARTÍCULO (sin repetir), con el texto completo del artículo."""
    order: list[str] = []
    first_hit: dict[str, Hit] = {}
    for h in hits:
        if h.parent_id not in first_hit:
            order.append(h.parent_id)
            first_hit[h.parent_id] = h
    parents = fetch_articles(order)
    out_hits, blocks = [], []
    for pid in order:
        h = first_hit[pid]
        header, chunk_text = _chunk_block(h)
        art = parents.get(pid)
        text = art["text"] if art else chunk_text
        if len(text) > MAX_PARENT_CHARS:
            text = text[:MAX_PARENT_CHARS] + " […]"
        out_hits.append(h)
        blocks.append((header, text))
    return out_hits, blocks


def answer(question: str, flags: PipelineFlags | None = None) -> RAGResult:
    s = get_settings()
    flags = flags or s.flags
    t: dict[str, float] = {}
    trace: dict = {"flags": flags.model_dump()}

    hits = retrieve(question, flags, t, trace)
    context_hits = hits[: s.top_k_final]

    # --- CRAG: filtrar con el grader; si nada sirve, reformular y reintentar una vez -------
    if flags.crag:
        from app.generation.grader import grade, reformulate

        t0 = time.perf_counter()
        verdicts = grade(question, [_chunk_block(h) for h in context_hits])
        trace["grader"] = [
            {"chunk_id": h.chunk_id, "relevant": v}
            for h, v in zip(context_hits, verdicts, strict=True)
        ]
        kept = [h for h, v in zip(context_hits, verdicts, strict=True) if v]
        if not kept:
            new_q = reformulate(question, question)
            trace["crag_retry_query"] = new_q
            retry_hits = retrieve(new_q, flags, {}, {})[: s.top_k_final]
            verdicts = grade(question, [_chunk_block(h) for h in retry_hits])
            kept = [h for h, v in zip(retry_hits, verdicts, strict=True) if v]
        t["crag"] = time.perf_counter() - t0
        if not kept:
            trace["crag_outcome"] = "sin fragmentos relevantes → no encontrado"
            return RAGResult(question, NOT_FOUND, hits, [], timings=t, trace=trace)
        context_hits = kept

    # --- Small-to-big: entregar artículos completos en vez de fragmentos ------------------
    if flags.small_to_big:
        t0 = time.perf_counter()
        context_hits, blocks = _parent_blocks(context_hits)
        t["small_to_big"] = time.perf_counter() - t0
    else:
        blocks = [_chunk_block(h) for h in context_hits]

    context = format_context(blocks)
    t0 = time.perf_counter()
    text = generate(answer_prompt(question, context), system=ANSWER_SYSTEM, max_output_tokens=1024)
    t["generation"] = time.perf_counter() - t0
    text = text.strip()

    # --- Verificador: comprobar afirmaciones y corregir lo no respaldado ------------------
    confidence = None
    if flags.verifier and NOT_FOUND.lower()[:20] not in text.lower():
        from app.generation.verifier import verify

        t0 = time.perf_counter()
        v = verify(question, text, context, NOT_FOUND)
        t["verifier"] = time.perf_counter() - t0
        trace["verifier"] = {
            "confidence": v.confidence,
            "unsupported": v.unsupported,
            "revised": v.revised,
        }
        text, confidence = v.answer, v.confidence

    return RAGResult(
        question=question,
        answer=text,
        hits=hits,
        context_hits=context_hits,
        context_texts=[b[1] for b in blocks],
        timings=t,
        trace=trace,
        confidence=confidence,
    )
