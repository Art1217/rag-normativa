"""Verificador de fidelidad (estilo Self-RAG): revisa la respuesta DESPUÉS de generarla.

1. Extrae las afirmaciones de la respuesta y comprueba cada una contra los fragmentos citados.
2. Si hay afirmaciones sin respaldo, pide una revisión que las elimine o las matice.
3. Devuelve un puntaje de confianza (afirmaciones respaldadas / total) que la UI puede mostrar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel

from app.core.config import get_settings
from app.llm.vertex import generate, generate_json


class _Claim(BaseModel):
    claim: str
    evidence: str  # cita TEXTUAL de los fragmentos que la respalda ("" si no hay)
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
Para cada afirmación:
- evidence: copia TEXTUALMENTE la frase de los FRAGMENTOS que la respalda. Si ninguna la respalda, \
deja evidence vacío.
- supported: true solo si evidence respalda la afirmación completa y con el mismo alcance. Es false \
si la afirmación presenta como general algo que solo aplica a un régimen o caso particular; si \
cambia una condición, plazo, monto o excepción; o si confunde entidades (p. ej. SUNAT y SUNAFIL).

Las líneas RESULTADO DE CALCULADORA y DATOS QUE DIO EL USUARIO, si las hay, también son \
evidencia válida: una fecha o un monto que coincide con ellas está respaldado.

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
    try:
        claims = generate_json(
            VERIFY_PROMPT.format(answer=answer, context=context),
            _Verification,
            model=s.llm_model,  # el modelo ligero aprobaba todo: verificar exige más capacidad
            max_output_tokens=2500,
        ).claims
    except ValueError:
        # Degradación elegante: si no se pudo verificar, se entrega la respuesta sin cambios.
        return VerifyResult(answer=answer, confidence=float("nan"))
    if not claims:
        return VerifyResult(answer=answer, confidence=1.0)
    unsupported = [c.claim for c in claims if not c.supported or not c.evidence.strip()]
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
