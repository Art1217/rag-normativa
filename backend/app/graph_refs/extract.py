"""Grafo de referencias entre artículos (GraphRAG-lite).

Las normas se citan entre sí: "conforme al artículo 12", "según el artículo 8 de la Ley". Si la
búsqueda trae el artículo que cita, conviene mirar también el citado. Las aristas salen del texto
con reglas (sin LLM) y se guardan en un JSON de IDs: no hace falta una base de datos de grafos.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from app.ingestion.models import Article

GRAPH_PATH = Path(__file__).with_name("references.json")

# "artículo 12", "artículos 8, 9 y 10-A", "Artículo 33°"
_NUM = r"\d+(?:\s?[°º])?(?:-[A-Z]\b)?"
_REF = re.compile(rf"art[ií]culos?\s+({_NUM}(?:\s*(?:,|y|e|o|u)\s*{_NUM})*)", re.IGNORECASE)
# Notas de edición ("modificado por el artículo 3 del D. Leg. ..."): historial, no contenido.
_NOTA = re.compile(
    r"(modificad|incorporad|sustituid|derogad|rectificad|agregad|precisad)[oa]s?[^.]{0,60}$", re.I
)
_OTRA_NORMA = re.compile(
    r"\b(ley|decreto|reglamento|c[oó]digo|constituci[oó]n|texto [uú]nico|resoluci[oó]n|convenio)\b",
    re.I,
)
_PROPIA = re.compile(
    r"\b(presente|este|esta|dicho)\s+(ley|reglamento|c[oó]digo|norma|decreto|tuo)", re.I
)

# Norma citada → sub-norma del corpus.
_LEYES = {
    "29733": ("datos_personales", 0),
    "29783": ("ley_29783_sst", 0),
    "31572": ("teletrabajo", 0),
    "28806": ("inspeccion_trabajo", 0),
    "27942": ("hostigamiento_sexual", 0),
}
_REGLAMENTO_DE = {  # reglamento → su ley, para "artículo N de la Ley"
    ("datos_personales", 1): ("datos_personales", 0),
    ("ley_29783_sst", 1): ("ley_29783_sst", 0),
    ("teletrabajo", 2): ("teletrabajo", 0),
    ("inspeccion_trabajo", 2): ("inspeccion_trabajo", 0),
    ("hostigamiento_sexual", 2): ("hostigamiento_sexual", 0),
}


def _destino(cola: str, origen: tuple[str, int]) -> tuple[str, int] | None:
    """¿A qué norma pertenece el artículo citado? `cola` es el texto que sigue al número."""
    corte = re.split(r"[.;:\n]\s|\bart[ií]culo", cola, maxsplit=1)[0]
    if _PROPIA.search(corte):
        return origen
    if not (otra := _OTRA_NORMA.search(corte[:60])):
        return origen
    tramo = corte[otra.start() : otra.start() + 60].lower()
    if tramo.startswith("constituci"):
        return ("constitucion", 0)
    if tramo.startswith(("código tributario", "codigo tributario")):
        return ("codigo_tributario", 1)
    if tramo.startswith("ley"):
        if num := re.search(r"n[.°º\s]*\s*(\d{5})", tramo):
            return _LEYES.get(num[1])
        return _REGLAMENTO_DE.get(origen) if re.match(r"ley(\W|$)", tramo) else None
    return None  # norma fuera del corpus


def extract_refs(article: Article) -> list[str]:
    origen = (article.doc_id, article.segment)
    out: list[str] = []
    for m in _REF.finditer(article.text):
        if _NOTA.search(article.text[max(0, m.start() - 90) : m.start()]):
            continue
        if not (dest := _destino(article.text[m.end() : m.end() + 140], origen)):
            continue
        for num in re.findall(r"\d+(?:\s?[°º])?(?:-[A-Za-z]\b)?", m[1]):
            limpio = re.sub(r"[\s°º]", "", num).upper()
            ref = f"{dest[0]}:{dest[1]}:{limpio}"
            if ref != article.article_id.split("~")[0] and ref not in out:
                out.append(ref)
    return out


def build_graph(articles: list[Article]) -> dict[str, list[str]]:
    """Solo entre artículos vigentes que existen en el corpus."""
    vigentes = {a.article_id for a in articles if a.estado == "vigente"}
    graph: dict[str, list[str]] = {}
    for a in articles:
        if a.article_id in vigentes and (refs := [r for r in extract_refs(a) if r in vigentes]):
            graph[a.article_id] = refs
    return graph


def save_graph(graph: dict[str, list[str]]) -> None:
    lineas = [f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(graph.items())]
    GRAPH_PATH.write_text("{\n" + ",\n".join(lineas) + "\n}\n", encoding="utf-8", newline="\n")


@lru_cache
def load_graph() -> dict[str, list[str]]:
    return json.loads(GRAPH_PATH.read_text(encoding="utf-8")) if GRAPH_PATH.exists() else {}


def neighbors(article_ids: list[str], limit: int) -> list[str]:
    """Artículos citados por `article_ids` que no están ya en la lista (1 salto)."""
    vistos, out = set(article_ids), []
    for aid in article_ids:
        for ref in load_graph().get(aid, []):
            if ref not in vistos:
                vistos.add(ref)
                out.append(ref)
    return out[:limit]
