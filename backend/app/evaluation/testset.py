"""Generación del golden set (preguntas + respuestas de referencia + artículos correctos).

Tipos de pregunta:
  - factual      : se responde con UN artículo.
  - multi_hop    : necesita DOS artículos (p. ej. ley + reglamento).
  - unanswerable : el tema NO está en el corpus; lo correcto es decir "no encontré".

Las preguntas las redacta un LLM *a partir del artículo*, imitando cómo pregunta un dueño de
pyme (sin copiar la redacción legal), y luego se validan automáticamente. Ver eval/README.md.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from pydantic import BaseModel

from app.core.config import PipelineFlags, get_settings
from app.ingestion.models import Article
from app.llm.vertex import generate
from app.retrieval.hybrid import search

# Preguntas por documento (factual). Proporcional al tamaño, mínimo 4.
FACTUAL_PER_DOC = {
    "codigo_tributario": 12,
    "ley_29783_sst": 7,
    "tuo_mype": 6,
    "datos_personales": 6,
    "constitucion": 5,
    "inspeccion_trabajo": 5,
    "hostigamiento_sexual": 4,
    "teletrabajo": 4,
}
MULTI_HOP_PER_DOC = {
    "ley_29783_sst": 3,
    "datos_personales": 3,
    "teletrabajo": 2,
    "hostigamiento_sexual": 2,
    "inspeccion_trabajo": 2,
    "codigo_tributario": 2,
    "tuo_mype": 2,
}
# Temas laborales/tributarios frecuentes que NO están en el corpus (otras normas los regulan).
UNANSWERABLE_CANDIDATES = [
    "¿Cuál es la tasa actual del IGV que debo cobrar en mis facturas?",
    "¿Cuáles son los tramos y tasas del impuesto a la renta de quinta categoría?",
    "¿Cuántos días de licencia por paternidad le corresponden a un trabajador?",
    "¿Cuánto es el monto de la asignación familiar y quién tiene derecho?",
    "¿Con qué sobretasa se pagan las horas extras en el régimen general?",
    "¿Qué porcentaje del sueldo se aporta a la AFP?",
    "¿Qué porcentaje de detracción se aplica a los servicios de construcción?",
    "¿En qué plazo debo pagar la liquidación de beneficios sociales tras un cese?",
    "¿Cuántos días de descanso por maternidad tiene una trabajadora?",
    "¿Cuáles son los feriados nacionales obligatorios del año?",
    "¿Cuál es el monto de la remuneración mínima vital vigente?",
    "¿Cómo se calcula la indemnización por despido arbitrario en el régimen general?",
    "¿Qué requisitos necesito para emitir facturas electrónicas?",
    "¿Cuánto tiempo dura el periodo de prueba de un trabajador de confianza?",
    "¿Cuál es la tasa de aporte a EsSalud que paga el empleador?",
    "¿Qué beneficios tiene la Ley de Promoción Agraria para los trabajadores del agro?",
]
SEED = 42


class GoldItem(BaseModel):
    id: str
    type: str
    question: str
    reference_answer: str
    gold_parent_ids: list[str]  # artículos que contienen la respuesta (vacío si unanswerable)
    doc_ids: list[str]


class _GenQ(BaseModel):
    question: str
    answer: str
    self_contained: bool  # ¿se entiende la pregunta sin ver el artículo?


class _GenMH(BaseModel):
    question: str
    answer: str
    needs_both: bool  # ¿hacen falta realmente ambos artículos?


class _Answerable(BaseModel):
    answerable: bool
    reason: str


FACTUAL_PROMPT = """Eres un dueño o encargado de RR.HH. de una pequeña empresa peruana. Lee el \
artículo de una norma y escribe UNA pregunta realista que harías y que este artículo responde.

Reglas:
- Usa lenguaje cotidiano; NO copies frases del artículo ni menciones su número.
- La pregunta debe entenderse sola (sin "este artículo", "dicha norma").
- La respuesta de referencia debe ser breve (1-3 frases) y basarse solo en el artículo.

Norma: {norma}
{label}. {title}
{text}"""

MULTI_HOP_PROMPT = """Eres un dueño o encargado de RR.HH. de una pequeña empresa peruana. Te doy \
DOS artículos relacionados. Escribe UNA pregunta realista cuya respuesta completa REQUIERA \
información de AMBOS artículos.

Reglas:
- Lenguaje cotidiano; no copies frases ni menciones números de artículo.
- La pregunta debe entenderse sola.
- Respuesta de referencia breve (2-4 frases) que combine ambos artículos.
- needs_both = false si en realidad un solo artículo basta.

ARTÍCULO A — {norma_a} — {label_a}. {title_a}
{text_a}

ARTÍCULO B — {norma_b} — {label_b}. {title_b}
{text_b}"""

ANSWERABLE_PROMPT = """¿Los siguientes fragmentos de normas contienen la información necesaria para \
responder la pregunta de forma completa y precisa? Responde answerable=true solo si la respuesta \
está explícitamente en los fragmentos.

Pregunta: {question}

Fragmentos:
{fragments}"""

MAX_ARTICLE_CHARS = 3500


def _eligible(a: Article) -> bool:
    # Excluye versiones duplicadas (~2), artículos muy cortos o enormes, y el decreto aprobatorio.
    return "~" not in a.number and 250 <= len(a.text) <= MAX_ARTICLE_CHARS and a.title != ""


def _gen(prompt: str, schema: type[BaseModel]) -> BaseModel:
    s = get_settings()
    raw = generate(prompt, model=s.llm_model, temperature=0.7, response_schema=schema)
    return schema.model_validate_json(raw)


def build_factual(articles: dict[str, list[Article]], rng: random.Random) -> list[GoldItem]:
    items: list[GoldItem] = []
    for doc_id, n in FACTUAL_PER_DOC.items():
        pool = [a for a in articles[doc_id] if _eligible(a)]
        for a in rng.sample(pool, min(len(pool), n * 2)):  # sobremuestreo por si se descartan
            if sum(i.doc_ids == [doc_id] for i in items) >= n:
                break
            g = _gen(
                FACTUAL_PROMPT.format(norma=a.norma, label=a.label, title=a.title, text=a.text),
                _GenQ,
            )
            if not g.self_contained:
                continue
            items.append(
                GoldItem(
                    id=f"f-{len(items) + 1:03d}",
                    type="factual",
                    question=g.question,
                    reference_answer=g.answer,
                    gold_parent_ids=[a.article_id],
                    doc_ids=[doc_id],
                )
            )
            print(f"  factual {doc_id}: {g.question}")
    return items


def build_multi_hop(articles: dict[str, list[Article]], rng: random.Random) -> list[GoldItem]:
    """Pares A-B: A de una sub-norma, B el artículo más parecido de OTRA sub-norma del mismo doc
    (típicamente ley ↔ reglamento)."""
    items: list[GoldItem] = []
    by_id = {a.article_id: a for arts in articles.values() for a in arts}
    for doc_id, n in MULTI_HOP_PER_DOC.items():
        pool = [a for a in articles[doc_id] if _eligible(a)]
        made = 0
        for a in rng.sample(pool, len(pool)):
            if made >= n:
                break
            hits = search(
                a.title + "\n" + a.text[:1500], PipelineFlags(), top_k=10, doc_ids=[doc_id]
            )
            partner = next(
                (
                    by_id[h.parent_id]
                    for h in hits
                    if h.parent_id in by_id
                    and by_id[h.parent_id].segment != a.segment
                    and _eligible(by_id[h.parent_id])
                ),
                None,
            )
            if partner is None:
                continue
            g = _gen(
                MULTI_HOP_PROMPT.format(
                    norma_a=a.norma,
                    label_a=a.label,
                    title_a=a.title,
                    text_a=a.text,
                    norma_b=partner.norma,
                    label_b=partner.label,
                    title_b=partner.title,
                    text_b=partner.text,
                ),
                _GenMH,
            )
            if not g.needs_both:
                continue
            made += 1
            items.append(
                GoldItem(
                    id=f"m-{len(items) + 1:03d}",
                    type="multi_hop",
                    question=g.question,
                    reference_answer=g.answer,
                    gold_parent_ids=[a.article_id, partner.article_id],
                    doc_ids=[doc_id],
                )
            )
            print(f"  multi_hop {doc_id}: {g.question}")
    return items


def build_unanswerable() -> list[GoldItem]:
    """Valida que cada candidato de verdad no se pueda responder con el corpus."""
    s = get_settings()
    items: list[GoldItem] = []
    for q in UNANSWERABLE_CANDIDATES:
        hits = search(q, PipelineFlags(hybrid_search=True), top_k=8)
        frags = "\n\n".join(f"- {h.payload['label']}: {h.payload['text'][:800]}" for h in hits)
        raw = generate(
            ANSWERABLE_PROMPT.format(question=q, fragments=frags),
            model=s.llm_model,
            response_schema=_Answerable,
        )
        verdict = _Answerable.model_validate_json(raw)
        status = "descartada (sí hay info)" if verdict.answerable else "ok"
        print(f"  unanswerable [{status}]: {q}")
        if verdict.answerable:
            continue
        items.append(
            GoldItem(
                id=f"u-{len(items) + 1:03d}",
                type="unanswerable",
                question=q,
                reference_answer="No encontré esta información en las normas disponibles.",
                gold_parent_ids=[],
                doc_ids=[],
            )
        )
    return items


def build_testset(parsed_dir: Path, out_path: Path) -> list[GoldItem]:
    rng = random.Random(SEED)
    articles: dict[str, list[Article]] = {}
    for f in sorted(parsed_dir.glob("*.articles.jsonl")):
        doc_id = f.name.split(".")[0]
        articles[doc_id] = [
            Article.model_validate_json(ln) for ln in f.read_text(encoding="utf-8").splitlines()
        ]
    items = build_factual(articles, rng) + build_multi_hop(articles, rng) + build_unanswerable()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(json.dumps(i.model_dump(), ensure_ascii=False) for i in items) + "\n",
        encoding="utf-8",
    )
    return items
