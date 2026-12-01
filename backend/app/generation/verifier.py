"""Verificador de fidelidad (estilo Self-RAG): revisa la respuesta DESPUÉS de generarla.

1. Extrae las afirmaciones de la respuesta y comprueba cada una contra los fragmentos citados.
2. Si hay afirmaciones sin respaldo, pide una revisión que las elimine o las matice.
3. Devuelve un puntaje de confianza (afirmaciones respaldadas / total) que la UI puede mostrar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel

from app.core.config import get_settings
from app.llm.vertex import generate


class _Claim(BaseModel):
    claim: str
    supported: bool


class _Verification(BaseModel):
    claims: list[_Claim]


@dataclass
class VerifyResult:
    answer: str
    confidence: float
    unsupported: list[str] = field(default_factory=list)
    revised: bool = False


VERIFY_PROMPT = """Verifica una respuesta contra sus fuentes.

Divide la RESPUESTA en afirmaciones fácticas (ignora las citas [n] y las frases de cortesía). \
Para cada una, supported=true solo si está explícitamente respaldada por los FRAGMENTOS. \
Si la respuesta presenta como general algo que en los fragmentos solo aplica a un régimen o caso \
particular, esa afirmación NO está respaldada.

RESPUESTA:
{answer}

FRAGMENTOS:
{context}"""

REVISE_PROMPT = """Corrige la respuesta eliminando o matizando estas afirmaciones que NO están \
respaldadas por los fragmentos:
{unsupported}

Mantén las citas [n] de lo que sí está respaldado. Si al quitar lo no respaldado ya no queda una \
respuesta útil, responde exactamente: "{not_found}"

PREGUNTA: {question}

RESPUESTA ORIGINAL:
{answer}

FRAGMENTOS:
{context}

RESPUESTA CORREGIDA:"""


def verify(question: str, answer: str, context: str, not_found: str) -> VerifyResult:
    s = get_settings()
    raw = generate(
        VERIFY_PROMPT.format(answer=answer, context=context),
        model=s.llm_light_model,
        response_schema=_Verification,
        max_output_tokens=800,
    )
    claims = _Verification.model_validate_json(raw).claims
    if not claims:
        return VerifyResult(answer=answer, confidence=1.0)
    unsupported = [c.claim for c in claims if not c.supported]
    confidence = 1 - len(unsupported) / len(claims)
    if not unsupported:
        return VerifyResult(answer=answer, confidence=confidence)
    revised = generate(
        REVISE_PROMPT.format(
            unsupported="\n".join(f"- {u}" for u in unsupported),
            not_found=not_found,
            question=question,
            answer=answer,
            context=context,
        ),
        model=s.llm_model,
        max_output_tokens=1024,
    ).strip()
    return VerifyResult(
        answer=revised, confidence=confidence, unsupported=unsupported, revised=True
    )
