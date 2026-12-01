"""Transformación de la consulta antes de buscar.

- Multi-query: el usuario pregunta "¿me pueden cobrar impuestos de hace 5 años?" pero la norma
  dice "prescripción de la acción para determinar la obligación tributaria". Se generan varias
  reformulaciones (incluida una en lenguaje jurídico) y se buscan todas.
- HyDE (Hypothetical Document Embeddings): el LLM escribe un "artículo hipotético" que
  respondería la pregunta. Ese texto se parece más a los chunks reales que la pregunta misma,
  así que su embedding cae más cerca de ellos.

Ambas se piden en UNA sola llamada al LLM ligero para ahorrar latencia y costo.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.llm.vertex import generate


class QueryRewrite(BaseModel):
    queries: list[str] = Field(description="3 reformulaciones distintas de la pregunta")
    hypothetical_passage: str = Field(
        description="Texto breve con estilo de artículo de norma peruana que respondería la pregunta"
    )


REWRITE_PROMPT = """Ayudas a buscar en normativa peruana (laboral, tributaria, MYPE, datos \
personales, seguridad y salud en el trabajo, Constitución).

Pregunta del usuario: {question}

1. queries: escribe 3 reformulaciones para buscar en las normas:
   - una en lenguaje jurídico/técnico (como lo diría la ley),
   - una con sinónimos o términos relacionados,
   - una más específica (qué entidad, qué régimen, qué procedimiento).
2. hypothetical_passage: escribe un párrafo de 2-4 frases con el estilo de un artículo de ley \
peruana que respondería la pregunta. No importa si los datos exactos no son correctos; importa \
el vocabulario y la forma."""


def rewrite_query(question: str) -> QueryRewrite:
    raw = generate(
        REWRITE_PROMPT.format(question=question),
        model=get_settings().llm_light_model,
        response_schema=QueryRewrite,
        max_output_tokens=600,
        temperature=0.3,
    )
    rw = QueryRewrite.model_validate_json(raw)
    rw.queries = [q for q in rw.queries if q.strip()][:3]
    return rw
