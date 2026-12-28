"""Servidor MCP: el RAG como herramienta para otros asistentes.

Corre en local por stdio y es compatible con cualquier cliente MCP. Reutiliza el mismo pipeline que
la web, así que respeta la vigencia de las normas y las guardas de entrada.

    uv run --group mcp python -m app.mcp_server
"""

from __future__ import annotations

from typing import Literal

from mcp.server.fastmcp import FastMCP

from app.core.config import PRESETS
from app.guardrails.checks import mask_pii
from app.ingestion.curation import curar
from app.pipeline.rag import answer, source_view
from app.pipeline.retrieve import retrieve
from app.retrieval.hybrid import fetch_articles

mcp = FastMCP("normativa-pyme")

Norma = Literal[
    "codigo_tributario",
    "constitucion",
    "ley_mype",
    "ley_sst",
    "reglamento_sst",
    "ley_teletrabajo",
    "reglamento_teletrabajo",
    "ley_inspeccion",
    "reglamento_inspeccion",
    "ley_hostigamiento",
    "reglamento_hostigamiento",
    "ley_datos_personales",
    "reglamento_datos_personales",
]
_PREFIJOS: dict[str, str] = {
    "codigo_tributario": "codigo_tributario:1",
    "constitucion": "constitucion:0",
    "ley_mype": "tuo_mype:2",
    "ley_sst": "ley_29783_sst:0",
    "reglamento_sst": "ley_29783_sst:1",
    "ley_teletrabajo": "teletrabajo:0",
    "reglamento_teletrabajo": "teletrabajo:2",
    "ley_inspeccion": "inspeccion_trabajo:0",
    "reglamento_inspeccion": "inspeccion_trabajo:2",
    "ley_hostigamiento": "hostigamiento_sexual:0",
    "reglamento_hostigamiento": "hostigamiento_sexual:2",
    "ley_datos_personales": "datos_personales:0",
    "reglamento_datos_personales": "datos_personales:1",
}


@mcp.tool()
def buscar_normativa(consulta: str, cantidad: int = 5) -> list[dict]:
    """Busca artículos vigentes de normativa peruana (laboral, tributaria, MYPE, datos personales).
    Devuelve los fragmentos más relevantes con su norma, artículo y página."""
    hits = retrieve(mask_pii(consulta)[0], PRESETS["rapido"])[: max(1, min(cantidad, 10))]
    campos = ("norma", "label", "title", "page_start", "estado", "nota_vigencia", "text")
    return [
        {k: v for k, v in source_view(i, h, h.payload["text"]).items() if k in campos}
        for i, h in enumerate(hits, start=1)
    ]


@mcp.tool()
def obtener_articulo(norma: Norma, numero: str) -> dict:
    """Texto completo de un artículo por su número exacto, p. ej. norma="codigo_tributario",
    numero="43"."""
    limpio = numero.strip().upper().removeprefix("ARTÍCULO").strip(" .°º")
    article_id = f"{_PREFIJOS[norma]}:{limpio}"
    art = fetch_articles([article_id]).get(article_id)
    if art is None:
        return {"error": f"No existe el artículo {limpio} en esa norma (o fue derogado)."}
    return {
        **curar(article_id, art["norma"]),
        "articulo": art["label"],
        "titulo": art["title"],
        "texto": art["text"],
        "pagina": art["page_start"],
    }


@mcp.tool()
def consultar(pregunta: str) -> dict:
    """Responde una pregunta con citas verificadas. Si la respuesta no está en las normas, lo dice."""
    r = answer(pregunta, PRESETS["seguro"])
    fuentes = [
        f"[{i}] {h.payload['norma']}, {h.payload['label']}" for i, h in enumerate(r.context_hits, 1)
    ]
    return {"respuesta": r.answer, "fuentes": fuentes, "respaldo": r.confidence}


def _precargar() -> None:
    """Carga antes lo que el pipeline importa al vuelo. En Windows, cargar una DLL (gRPC) mientras
    otro hilo espera en stdin bloquea el proceso, y el transporte stdio hace justo eso."""
    import app.generation.grader
    import app.generation.verifier
    import app.retrieval.query_transform  # noqa: F401
    from app.ingestion.indexer import qdrant
    from app.llm.vertex import embed_query, generate
    from app.retrieval.rerank import _client as reranker

    qdrant()
    reranker()
    embed_query("precarga")
    generate("Responde: ok", max_output_tokens=5)


if __name__ == "__main__":
    _precargar()
    mcp.run()
