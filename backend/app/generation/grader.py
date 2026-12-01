"""Grader de relevancia (Corrective RAG / CRAG).

Un modelo ligero revisa cada fragmento recuperado ANTES de generar:
  - descarta los irrelevantes (menos ruido para el generador),
  - si ninguno sirve, se reformula la búsqueda y se reintenta una vez,
  - si aún no hay nada relevante, se responde "no encontré" sin llamar al generador.

Ataca el caso más peligroso visto en la evaluación: preguntar por la AFP en general y recibir
una respuesta sobre el sistema de pensiones de microempresas, como si fuera la regla general.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.llm.vertex import generate


class _Grade(BaseModel):
    index: int
    relevant: bool


class _Grades(BaseModel):
    grades: list[_Grade]


class _Reformulation(BaseModel):
    query: str = Field(description="nueva consulta de búsqueda")


GRADE_PROMPT = """Evalúa si cada fragmento de norma sirve para responder la pregunta.

relevant=true solo si el fragmento contiene información que responde la pregunta TAL COMO ESTÁ \
FORMULADA: mismo tema y mismo ámbito. Si la pregunta es general y el fragmento solo trata un \
régimen especial (p. ej. solo microempresas) o un caso particular distinto, marca \
relevant=false. Fragmentos que solo mencionan el tema de pasada: false.

Pregunta: {question}

Fragmentos:
{fragments}

Devuelve un grade por fragmento, con su índice."""

REFORMULATE_PROMPT = """La búsqueda en normativa peruana para esta pregunta no encontró \
fragmentos relevantes. Escribe una consulta alternativa (otras palabras, términos jurídicos, \
entidad o norma probable) para volver a buscar.

Pregunta original: {question}
Consulta anterior: {previous}"""


def grade(question: str, blocks: list[tuple[str, str]]) -> list[bool]:
    """blocks: (encabezado, texto). Devuelve relevante sí/no por bloque, en el mismo orden."""
    if not blocks:
        return []
    frags = "\n\n".join(f"[{i}] {h}\n{t[:1500]}" for i, (h, t) in enumerate(blocks))
    raw = generate(
        GRADE_PROMPT.format(question=question, fragments=frags),
        model=get_settings().llm_light_model,
        response_schema=_Grades,
        max_output_tokens=400,
    )
    by_idx = {g.index: g.relevant for g in _Grades.model_validate_json(raw).grades}
    return [by_idx.get(i, False) for i in range(len(blocks))]


def reformulate(question: str, previous: str) -> str:
    raw = generate(
        REFORMULATE_PROMPT.format(question=question, previous=previous),
        model=get_settings().llm_light_model,
        response_schema=_Reformulation,
        max_output_tokens=150,
        temperature=0.3,
    )
    return _Reformulation.model_validate_json(raw).query
