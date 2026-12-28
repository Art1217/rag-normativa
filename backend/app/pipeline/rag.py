"""Pipeline RAG completo. Cada técnica se activa con su feature flag:

  [historial]     condensa un follow-up ("¿y para MYPES?") en una pregunta autónoma
  retrieve        (query_rewrite → densa/híbrida → rerank)
    → top-k
    → [crag]         grader filtra fragmentos; si no queda ninguno, reformula y reintenta 1 vez
    → [small_to_big] cambia cada fragmento por su artículo completo
    → generación con citas (streaming)
    → [verifier]     revisa afirmaciones vs. fuentes y corrige lo no respaldado

`answer_events()` emite eventos para la API (progreso en vivo + tokens); `answer()` los consume
y devuelve un RAGResult (lo usa la evaluación). Un solo camino de código para ambos.
"""

from __future__ import annotations

import re
import time
from collections.abc import Generator
from dataclasses import dataclass, field

from app.core.config import PipelineFlags, get_settings
from app.generation.prompts import ANSWER_SYSTEM, NOT_FOUND, answer_prompt, format_context
from app.ingestion.models import Chunk
from app.llm.vertex import generate, generate_stream
from app.pipeline.retrieve import Event, retrieve_steps, stage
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
    trace: dict = field(default_factory=dict)  # qué hizo cada técnica (UI y debugging)
    confidence: float | None = None

    @property
    def contexts(self) -> list[str]:
        return self.context_texts or [h.payload["text"] for h in self.context_hits]


def _chunk_block(hit: Hit) -> tuple[str, str]:
    chunk = Chunk.model_validate(hit.payload)
    aviso = f"[AVISO DE VIGENCIA: {chunk.nota_vigencia}]\n" if chunk.nota_vigencia else ""
    return aviso + chunk.header(), chunk.text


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


def source_view(n: int, hit: Hit, text: str) -> dict:
    """Lo que la UI necesita de cada fuente citada."""
    p = hit.payload
    return {
        "n": n,
        "chunk_id": hit.chunk_id,
        "parent_id": p["parent_id"],
        "doc_id": p["doc_id"],
        "doc_title": p["doc_title"],
        "norma": p["norma"],
        "label": p["label"],
        "title": p["title"],
        "path": p["path"],
        "page_start": p["page_start"],
        "page_end": p["page_end"],
        "context": p.get("context", ""),
        "text": text,
        "score": round(hit.score, 4),
        "estado": p.get("estado", "vigente"),
        "nota_vigencia": p.get("nota_vigencia", ""),
    }


CONDENSE_PROMPT = """Reescribe la última pregunta del usuario como una pregunta autónoma y \
completa, usando el historial solo para resolver referencias ("¿y para MYPES?", "¿ese plazo?"). \
Si ya es autónoma, devuélvela igual. Responde SOLO con la pregunta.

Historial:
{history}

Última pregunta: {question}"""


def _condense(question: str, history: list[dict]) -> str:
    hist = "\n".join(f"{m['role']}: {m['content'][:600]}" for m in history[-6:])
    return generate(
        CONDENSE_PROMPT.format(history=hist, question=question),
        model=get_settings().llm_light_model,
        max_output_tokens=200,
    ).strip()


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _agent_events(
    original: str, question: str, flags: PipelineFlags, trace: dict
) -> Generator[Event, None, RAGResult]:
    from app.agent.loop import run_agent

    yield stage("agent", "start")
    t0 = time.perf_counter()
    pasos: list[dict] = []
    gen = run_agent(question)
    while True:
        try:
            ev = next(gen)
            pasos = ev["pasos"]
            yield ev
        except StopIteration as fin:
            text, fuentes, calculos = fin.value
            break
    trace["agent"] = pasos
    yield stage("agent", "done", ms=_ms(t0), pasos=pasos)

    # Solo las fuentes que la respuesta cita, con su número original.
    citadas = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
    usadas = [(n, h) for n, h in enumerate(fuentes.hits, start=1) if n in citadas]
    yield {"type": "sources", "sources": [source_view(n, h, h.payload["text"]) for n, h in usadas]}

    confidence, revised = None, False
    if flags.verifier and usadas and NOT_FOUND.lower()[:20] not in text.lower():
        from app.generation.verifier import verify

        yield stage("verifier", "start")
        t0 = time.perf_counter()
        partes = [f"[{n}] {_chunk_block(h)[0]}\n{h.payload['text']}" for n, h in usadas]
        partes += [f"RESULTADO DE CALCULADORA: {c}" for c in calculos]
        partes.append(f"DATOS QUE DIO EL USUARIO: {question}")
        v = verify(question, text, "\n\n".join(partes), NOT_FOUND)
        trace["verifier"] = {
            "confidence": v.confidence,
            "unsupported": v.unsupported,
            "revised": v.revised,
        }
        yield stage("verifier", "done", ms=_ms(t0), **trace["verifier"])
        text, confidence, revised = v.answer, v.confidence, v.revised
    yield {"type": "answer", "answer": text, "revised": revised, "confidence": confidence}
    hits = [h for _, h in usadas]
    return RAGResult(
        question=original,
        answer=text,
        hits=fuentes.hits,
        context_hits=hits,
        context_texts=[h.payload["text"] for h in hits] + calculos,
        trace=trace,
        confidence=confidence,
    )


def answer_events(
    question: str,
    flags: PipelineFlags | None = None,
    history: list[dict] | None = None,
    stream: bool = True,
) -> Generator[Event, None, RAGResult]:
    s = get_settings()
    flags = flags or s.flags
    trace: dict = {"flags": flags.model_dump()}
    original_question = question

    # --- Guardas: ocultar datos personales y frenar inyecciones / temas ajenos ------------
    from app.guardrails.checks import check_input, mask_pii

    question, ocultos = mask_pii(question)
    history = [{**m, "content": mask_pii(m["content"])[0]} for m in history or []]
    if flags.guardrails:
        yield stage("guardrails", "start")
    t0 = time.perf_counter()
    guard = check_input(question, use_classifier=flags.guardrails)
    trace["guardrails"] = {"categoria": guard.categoria, "metodo": guard.metodo, "ocultos": ocultos}
    if flags.guardrails:
        yield stage("guardrails", "done", ms=_ms(t0), categoria=guard.categoria, ocultos=ocultos)
    if guard.mensaje:
        yield {"type": "sources", "sources": []}
        yield {"type": "answer", "answer": guard.mensaje, "revised": False, "blocked": True}
        return RAGResult(original_question, guard.mensaje, [], [], trace=trace)

    if history:
        yield stage("condense", "start")
        t0 = time.perf_counter()
        question = _condense(question, history)
        trace["condensed_question"] = question
        yield stage("condense", "done", ms=_ms(t0), question=question)

    if flags.agent:
        return (yield from _agent_events(original_question, question, flags, trace))

    hits = yield from retrieve_steps(question, flags)
    context_hits = hits[: s.top_k_final]

    # --- CRAG: filtrar con el grader; si nada sirve, reformular y reintentar una vez -------
    if flags.crag:
        from app.generation.grader import grade, reformulate

        yield stage("crag", "start")
        t0 = time.perf_counter()
        verdicts = grade(question, [_chunk_block(h) for h in context_hits])
        trace["grader"] = [
            {"chunk_id": h.chunk_id, "label": h.payload["label"], "relevant": v}
            for h, v in zip(context_hits, verdicts, strict=True)
        ]
        kept = [h for h, v in zip(context_hits, verdicts, strict=True) if v]
        if not kept:
            new_q = reformulate(question, question)
            trace["crag_retry_query"] = new_q
            retry_gen = retrieve_steps(new_q, flags)
            while True:  # se consume el reintento sin emitir sus eventos internos
                try:
                    next(retry_gen)
                except StopIteration as stop:
                    retry_hits = stop.value[: s.top_k_final]
                    break
            verdicts = grade(question, [_chunk_block(h) for h in retry_hits])
            kept = [h for h, v in zip(retry_hits, verdicts, strict=True) if v]
        yield stage(
            "crag",
            "done",
            ms=_ms(t0),
            grades=trace["grader"],
            kept=len(kept),
            retry_query=trace.get("crag_retry_query"),
        )
        if not kept:
            trace["crag_outcome"] = "sin fragmentos relevantes → no encontrado"
            yield {"type": "sources", "sources": []}
            yield {"type": "answer", "answer": NOT_FOUND, "revised": False}
            return RAGResult(original_question, NOT_FOUND, hits, [], trace=trace)
        context_hits = kept

    # --- Small-to-big: entregar artículos completos en vez de fragmentos ------------------
    if flags.small_to_big:
        context_hits, blocks = _parent_blocks(context_hits)
    else:
        blocks = [_chunk_block(h) for h in context_hits]
    yield {
        "type": "sources",
        "sources": [
            source_view(i, h, b[1])
            for i, (h, b) in enumerate(zip(context_hits, blocks, strict=True), start=1)
        ],
    }

    # --- Generación con citas -------------------------------------------------------------
    context = format_context(blocks)
    yield stage("generation", "start")
    t0 = time.perf_counter()
    prompt = answer_prompt(question, context)
    if stream:
        parts: list[str] = []
        for piece in generate_stream(prompt, system=ANSWER_SYSTEM, max_output_tokens=1024):
            parts.append(piece)
            yield {"type": "token", "text": piece}
        text = "".join(parts).strip()
    else:
        text = generate(prompt, system=ANSWER_SYSTEM, max_output_tokens=1024).strip()
    yield stage("generation", "done", ms=_ms(t0))

    # --- Verificador: comprobar afirmaciones y corregir lo no respaldado ------------------
    confidence = None
    revised = False
    if flags.verifier and NOT_FOUND.lower()[:20] not in text.lower():
        from app.generation.verifier import verify

        yield stage("verifier", "start")
        t0 = time.perf_counter()
        v = verify(question, text, context, NOT_FOUND)
        trace["verifier"] = {
            "confidence": v.confidence,
            "unsupported": v.unsupported,
            "revised": v.revised,
        }
        yield stage("verifier", "done", ms=_ms(t0), **trace["verifier"])
        text, confidence, revised = v.answer, v.confidence, v.revised

    yield {"type": "answer", "answer": text, "revised": revised, "confidence": confidence}
    return RAGResult(
        question=original_question,
        answer=text,
        hits=hits,
        context_hits=context_hits,
        context_texts=[b[1] for b in blocks],
        trace=trace,
        confidence=confidence,
    )


def answer(question: str, flags: PipelineFlags | None = None) -> RAGResult:
    """Versión no-streaming (evaluación): consume los eventos y devuelve el resultado."""
    gen = answer_events(question, flags, stream=False)
    timings: dict[str, float] = {}
    extra_trace: dict = {}
    while True:
        try:
            ev = next(gen)
        except StopIteration as stop:
            result: RAGResult = stop.value
            result.timings = timings
            result.trace.update(extra_trace)
            return result
        if ev["type"] == "stage" and ev["status"] == "done":
            timings[ev["stage"]] = ev.get("ms", 0) / 1000
            if ev["stage"] == "query_rewrite":
                extra_trace["rewritten_queries"] = ev["queries"]
                extra_trace["hyde_passage"] = ev["hyde"]
