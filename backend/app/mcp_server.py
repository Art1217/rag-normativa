"""Servidor MCP: el RAG como herramienta para otros asistentes.

Corre en local por stdio y es compatible con cualquier cliente MCP. Reutiliza el mismo pipeline que
la web, así que respeta la vigencia de las normas y las guardas de entrada.

    uv run --group mcp python -m app.mcp_server
"""

from __future__ import annotations

from typing import Literal

from mcp.server.fastmcp import FastMCP

from app.agent import tools
from app.core.config import PRESETS
from app.guardrails.checks import mask_pii
from app.pipeline.rag import answer, source_view
from app.pipeline.retrieve import retrieve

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
    hit = tools.articulo(norma, numero)
    if hit is None:
        return {"error": f"No existe el artículo {numero} en esa norma (o fue derogado)."}
    p = hit.payload
    return {
        "norma": p["norma"],
        "estado": p["estado"],
        "articulo": p["label"],
        "titulo": p["title"],
        "texto": p["text"],
        "pagina": p["page_start"],
    }


@mcp.tool()
def calcular_uit(anio: int, uits: float | None = None, soles: float | None = None) -> dict:
    """Valor oficial de la UIT de un año, y conversión de UIT a soles o de soles a UIT."""
    return tools.calcular_uit(anio, uits, soles)


@mcp.tool()
def sumar_dias_habiles(desde: str, dias: int) -> dict:
    """Vencimiento de un plazo en días hábiles (Perú), contando desde el día siguiente a la fecha
    dada (AAAA-MM-DD). Descuenta fines de semana y feriados nacionales."""
    return tools.sumar_dias_habiles(desde, dias)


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
