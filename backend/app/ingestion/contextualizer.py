"""Contextual Retrieval: un LLM escribe 1-2 frases que sitúan cada chunk dentro de su norma.

Problema: un chunk suelto como "El plazo se computa desde el día siguiente de la notificación"
no dice DE QUÉ plazo ni DE QUÉ norma habla, así que ni los embeddings ni BM25 lo encuentran
para "¿cuánto tiempo tengo para reclamar una multa de SUNAT?".

Solución (técnica publicada como *Contextual Retrieval*): antes de indexar, se le muestra al LLM
el chunk junto con su entorno y se le pide un contexto breve que se antepone al chunk.

Control de costo: en vez de enviar el documento completo (el Código Tributario son ~220k tokens
por llamada), se envía un resumen del documento + el artículo completo + los artículos vecinos.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.core.config import get_settings
from app.ingestion.models import Article, Chunk
from app.llm.vertex import generate

NEIGHBOR_CHARS = 1200
ARTICLE_CHARS = 6000
WORKERS = 8

DOC_SUMMARY_PROMPT = """Resume en 3 frases qué regula este documento normativo peruano, a quién \
aplica y qué normas contiene (ley, reglamento, etc.). Usa la lista de artículos como guía.
Responde SOLO con el resumen, sin introducciones.

Documento: {title}
Normas incluidas: {normas}

Títulos de artículos (muestra):
{titles}"""

CHUNK_CONTEXT_PROMPT = """<documento>
{doc_title}
{doc_summary}
</documento>

<ubicacion>
Norma: {norma}
Estructura: {path}
</ubicacion>

<articulo_anterior>
{prev}
</articulo_anterior>

<articulo_completo>
{label}. {title}
{article}
</articulo_completo>

<articulo_siguiente>
{next}
</articulo_siguiente>

Este es el fragmento que queremos situar dentro del documento:
<fragmento>
{chunk}
</fragmento>

Escribe un contexto breve (1-2 frases, máximo 60 palabras) que sitúe el fragmento dentro de la \
norma para mejorar su búsqueda: de qué norma y tema trata, qué regula, y a qué se refieren las \
expresiones ambiguas ("el presente artículo", "dicho plazo", "la Autoridad"). Incluye términos \
que una persona usaría al preguntar por este tema. Responde SOLO con el contexto."""


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + " […]"


def summarize_document(doc_title: str, articles: list[Article]) -> str:
    normas = sorted({a.norma for a in articles})
    titles = "\n".join(f"- {a.label}: {a.title}" for a in articles if a.title)[:6000]
    return generate(
        DOC_SUMMARY_PROMPT.format(title=doc_title, normas="; ".join(normas), titles=titles),
        model=get_settings().llm_light_model,
        max_output_tokens=300,
    ).strip()


def contextualize(
    chunks: list[Chunk], articles: list[Article], doc_summary: str, force: bool = False
) -> list[Chunk]:
    """Rellena chunk.context. Reanudable: salta los chunks que ya tienen contexto."""
    by_id = {a.article_id: a for a in articles}
    order = [a.article_id for a in articles]
    pos = {aid: i for i, aid in enumerate(order)}
    model = get_settings().llm_light_model

    def one(chunk: Chunk) -> Chunk:
        if chunk.context and not force:
            return chunk
        art = by_id[chunk.parent_id]
        i = pos[chunk.parent_id]
        prev = by_id[order[i - 1]] if i > 0 else None
        nxt = by_id[order[i + 1]] if i + 1 < len(order) else None
        prompt = CHUNK_CONTEXT_PROMPT.format(
            doc_title=chunk.doc_title,
            doc_summary=doc_summary,
            norma=chunk.norma,
            path=" > ".join(chunk.path) or "-",
            prev=_clip(f"{prev.label}. {prev.title}\n{prev.text}", NEIGHBOR_CHARS) if prev else "-",
            label=art.label,
            title=art.title,
            article=_clip(art.text, ARTICLE_CHARS),
            next=_clip(f"{nxt.label}. {nxt.title}\n{nxt.text}", NEIGHBOR_CHARS) if nxt else "-",
            chunk=chunk.text,
        )
        ctx = generate(prompt, model=model, max_output_tokens=200).strip()
        return chunk.model_copy(update={"context": ctx})

    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, chunks))
