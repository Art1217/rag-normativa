"""Métricas de evaluación.

Retrieval (deterministas, sin LLM) — se calculan a nivel de ARTÍCULO (parent), no de chunk:
  - hit@k     : ¿apareció al menos un artículo correcto entre los k primeros?
  - recall@k  : fracción de artículos correctos encontrados en los k primeros (importa en multi-hop)
  - mrr       : 1 / posición del primer artículo correcto (premia que salga arriba)
  - ndcg@10   : calidad del orden completo

Generación (LLM como juez):
  - correctness  : 1-5, ¿la respuesta coincide con la referencia?
  - faithfulness : fracción de afirmaciones respaldadas por los fragmentos entregados
                   (una respuesta "correcta" pero inventada es un fallo de RAG)
  - abstención   : en preguntas sin respuesta, ¿dijo "no encontré"? En las que sí tienen,
                   ¿se abstuvo sin necesidad?
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field

from app.generation.prompts import NOT_FOUND
from app.llm.vertex import generate


def base_id(parent_id: str) -> str:
    """'codigo_tributario:1:6~2' → 'codigo_tributario:1:6' (versiones del mismo artículo)."""
    return parent_id.split("~")[0]


def ranked_parents(parent_ids: list[str]) -> list[str]:
    """Parents únicos en orden de aparición (varios chunks pueden ser del mismo artículo)."""
    seen: list[str] = []
    for p in map(base_id, parent_ids):
        if p not in seen:
            seen.append(p)
    return seen


def retrieval_metrics(
    retrieved_parent_ids: list[str], gold: list[str], alt: list[str] | None = None
) -> dict[str, float]:
    """hit/MRR/nDCG aceptan gold ∪ alternativos válidos; recall se mide solo contra el gold
    (en multi-hop importa encontrar LOS DOS artículos específicos)."""
    ranked = ranked_parents(retrieved_parent_ids)
    gold_set = {base_id(g) for g in gold}
    relevant = gold_set | {base_id(a) for a in (alt or [])}
    out: dict[str, float] = {}
    for k in (1, 3, 5, 10):
        top = set(ranked[:k])
        out[f"hit@{k}"] = float(bool(relevant & top))
        out[f"recall@{k}"] = len(gold_set & top) / len(gold_set)
    first = next((i for i, p in enumerate(ranked, start=1) if p in relevant), None)
    out["mrr"] = 1 / first if first else 0.0
    dcg = sum(1 / math.log2(i + 1) for i, p in enumerate(ranked[:10], start=1) if p in relevant)
    idcg = sum(1 / math.log2(i + 1) for i in range(1, min(len(relevant), 10) + 1))
    out["ndcg@10"] = dcg / idcg
    return out


def is_abstention(answer: str) -> bool:
    a = answer.lower()
    return NOT_FOUND.lower()[:30] in a or "no encontré" in a


class _Judgement(BaseModel):
    claims_total: int = Field(description="Número de afirmaciones fácticas en la respuesta")
    claims_supported: int = Field(description="Cuántas están respaldadas por los fragmentos")
    correctness: int = Field(
        description="1-5: qué tan bien coincide con la respuesta de referencia"
    )
    reasoning: str


JUDGE_PROMPT = """Evalúa la respuesta de un asistente RAG sobre normativa peruana.

1. Divide la RESPUESTA en afirmaciones fácticas. Cuenta cuántas hay (claims_total) y cuántas \
están explícitamente respaldadas por los FRAGMENTOS (claims_supported). Las citas [n] no cuentan \
como afirmaciones.
2. correctness (1-5) comparando con la REFERENCIA:
   5 = equivalente y completa; 4 = correcta con omisiones menores; 3 = parcialmente correcta;
   2 = mayormente incorrecta o incompleta; 1 = incorrecta o no responde.

PREGUNTA: {question}

REFERENCIA: {reference}

RESPUESTA: {answer}

FRAGMENTOS:
{fragments}

Explica brevemente en reasoning (1-2 frases)."""


def judge(question: str, reference: str, answer: str, contexts: list[str]) -> dict[str, float]:
    from app.core.config import get_settings

    frags = "\n\n".join(f"[{i}] {c}" for i, c in enumerate(contexts, start=1))
    raw = generate(
        JUDGE_PROMPT.format(question=question, reference=reference, answer=answer, fragments=frags),
        model=get_settings().llm_model,
        response_schema=_Judgement,
        max_output_tokens=512,
    )
    j = _Judgement.model_validate_json(raw)
    faith = j.claims_supported / j.claims_total if j.claims_total else 1.0
    return {
        "correctness": float(j.correctness),
        "faithfulness": min(faith, 1.0),
        "judge_reasoning": j.reasoning,  # type: ignore[dict-item]
    }
