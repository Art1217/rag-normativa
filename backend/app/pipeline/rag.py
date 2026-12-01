"""Pipeline RAG.

Por ahora es el baseline: retrieval → top-k → generación con citas.
Cada técnica avanzada se irá enchufando aquí detrás de su feature flag.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.core.config import PipelineFlags, get_settings
from app.generation.prompts import ANSWER_SYSTEM, answer_prompt, format_context
from app.ingestion.models import Chunk
from app.llm.vertex import generate
from app.retrieval.hybrid import Hit, search


@dataclass
class RAGResult:
    question: str
    answer: str
    hits: list[Hit]  # recuperados (antes de recortar a top_k_final)
    context_hits: list[Hit]  # los que se pasaron al LLM, en orden de cita
    timings: dict[str, float] = field(default_factory=dict)

    @property
    def contexts(self) -> list[str]:
        return [h.payload["text"] for h in self.context_hits]


def _block(hit: Hit) -> tuple[str, str]:
    chunk = Chunk.model_validate(hit.payload)
    return chunk.header(), chunk.text


def answer(question: str, flags: PipelineFlags | None = None) -> RAGResult:
    s = get_settings()
    flags = flags or s.flags
    t: dict[str, float] = {}

    t0 = time.perf_counter()
    hits = search(question, flags, top_k=s.top_k_retrieve)
    t["retrieval"] = time.perf_counter() - t0

    context_hits = hits[: s.top_k_final]
    context = format_context([_block(h) for h in context_hits])

    t0 = time.perf_counter()
    text = generate(answer_prompt(question, context), system=ANSWER_SYSTEM, max_output_tokens=1024)
    t["generation"] = time.perf_counter() - t0

    return RAGResult(
        question=question,
        answer=text.strip(),
        hits=hits,
        context_hits=context_hits,
        timings=t,
    )
