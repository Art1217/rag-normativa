"""Reindexación automática: revisa si las normas cambiaron y actualiza solo lo que cambió.

La ejecuta cada semana un Cloud Run Job. Por documento:
  1. Descarga el PDF y lo compara con la copia de Cloud Storage. Igual → no hay nada que hacer.
  2. Si cambió, lo parte en artículos y lo compara con lo que hay en Qdrant.
  3. Solo los fragmentos nuevos o modificados pagan contexto y embeddings.

Lo que NO hace es publicar a ciegas. La vigencia se cura a mano por número de artículo
(curation.py); si cambia la estructura del PDF, esa lista puede quedar apuntando a otro texto y el
sistema citaría como vigente algo que no rige. En esos casos el documento queda EN REVISIÓN: se sigue
sirviendo la versión anterior y el job termina con error para que se note.
"""

from __future__ import annotations

import base64
import hashlib
import re
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from google.cloud import storage
from qdrant_client import models

from app.core.config import get_settings
from app.ingestion.chunking import chunk_articles, split_articles
from app.ingestion.curation import SEGMENTOS, curar
from app.ingestion.indexer import (
    articles_collection,
    index_articles,
    index_chunks,
    point_id,
    qdrant,
)
from app.ingestion.models import Article, Chunk, Source
from app.ingestion.parsers import parse_pdf

MAX_PERDIDA = 0.05  # perder más artículos que esto suena a error de lectura, no a una derogación
MAX_CAMBIO = 0.20
_HABLA_DE_VIGENCIA = re.compile(r"entra\w*\s+en\s+(vigencia|vigor)", re.IGNORECASE)


@dataclass
class Diff:
    vectorizar: list[Chunk] = field(default_factory=list)  # texto o encabezado nuevo
    metadatos: list[Chunk] = field(default_factory=list)  # mismo texto; cambió la página, etc.
    borrar_chunks: list[str] = field(default_factory=list)
    articulos: list[Article] = field(default_factory=list)
    borrar_articulos: list[str] = field(default_factory=list)

    @property
    def vacio(self) -> bool:
        return not any(vars(self).values())

    def __str__(self) -> str:
        return (
            f"{len(self.vectorizar)} fragmentos por vectorizar, {len(self.metadatos)} solo metadatos, "
            f"{len(self.borrar_chunks)} por borrar; {len(self.articulos)} artículos cambian, "
            f"{len(self.borrar_articulos)} salen"
        )


def comparar(
    viejos_c: list[Chunk], viejos_a: list[Article], nuevos_c: list[Chunk], nuevos_a: list[Article]
) -> Diff:
    """Qué hay que tocar para pasar de lo indexado a lo nuevo. Conserva los contextos ya pagados."""
    d = Diff()
    antes = {c.chunk_id: c for c in viejos_c}
    for c in nuevos_c:
        v = antes.pop(c.chunk_id, None)
        if v and v.text == c.text:
            c = c.model_copy(update={"context": v.context})
        if v is None or v.text != c.text or v.header() != c.header():
            d.vectorizar.append(c)
        elif v != c:
            d.metadatos.append(c)
    d.borrar_chunks = list(antes)
    antes_a = {a.article_id: a for a in viejos_a}
    d.articulos = [a for a in nuevos_a if antes_a.pop(a.article_id, None) != a]
    d.borrar_articulos = list(antes_a)
    return d


def motivos_de_revision(doc_id: str, viejos: list[Article], nuevos: list[Article]) -> list[str]:
    """Razones para que una persona mire el cambio antes de publicarlo. Vacío = se puede publicar."""
    if not nuevos:
        return ["no se pudo leer ningún artículo"]
    motivos = []
    antes = {a.article_id: a for a in viejos}
    ahora = {a.article_id: a for a in nuevos}
    if any(d == doc_id and estado == "pendiente" for (d, _), (estado, _) in SEGMENTOS.items()):
        motivos.append("incluye una norma pendiente: ver si ya entró en vigencia")
    if {(a.segment, a.norma) for a in viejos} != {(a.segment, a.norma) for a in nuevos}:
        motivos.append("cambió la lista de normas dentro del PDF")
    versiones = {i for i in antes if "~" in i} ^ {i for i in ahora if "~" in i}
    if versiones:
        motivos.append(f"versiones repetidas nuevas o retiradas: {sorted(versiones)[:5]}")
    curados = [
        i for i, a in antes.items() if a.estado == "reemplazado" and a.text != ahora.get(i, a).text
    ]
    if curados:
        motivos.append(f"cambió un texto marcado como reemplazado: {curados[:5]}")
    if len(antes.keys() - ahora.keys()) > MAX_PERDIDA * len(antes):
        motivos.append("desaparecen demasiados artículos")
    cambiados = [a for i, a in ahora.items() if i not in antes or antes[i].text != a.text]
    if len(cambiados) > MAX_CAMBIO * len(ahora):
        motivos.append("cambia una parte demasiado grande del documento")
    if any(_HABLA_DE_VIGENCIA.search(a.text) for a in cambiados):
        motivos.append("un texto modificado habla de su entrada en vigencia")
    return motivos


# --- Lectura y escritura -----------------------------------------------------------------------
def _leer(coleccion: str, doc_id: str) -> list[dict]:
    filtro = models.Filter(
        must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))]
    )
    out: list[dict] = []
    offset = None
    while True:
        puntos, offset = qdrant().scroll(
            coleccion, scroll_filter=filtro, limit=500, offset=offset, with_payload=True
        )
        out += [p.payload for p in puntos]
        if offset is None:
            return out


def _leer_pdf(pdf: bytes, src: Source) -> tuple[list[Chunk], list[Article]]:
    with tempfile.TemporaryDirectory() as tmp:
        ruta = Path(tmp) / "norma.pdf"
        ruta.write_bytes(pdf)
        articulos = split_articles(parse_pdf(ruta), src)
    chunks = chunk_articles(articulos, src)
    return (
        [c.model_copy(update=curar(c.parent_id, c.norma)) for c in chunks],
        [a.model_copy(update=curar(a.article_id, a.norma)) for a in articulos],
    )


def _aplicar(d: Diff, src: Source, articulos: list[Article]) -> None:
    from app.ingestion.contextualizer import contextualize, summarize_document

    if any(not c.context for c in d.vectorizar):
        resumen = summarize_document(src.titulo, articulos)
        d.vectorizar = contextualize(d.vectorizar, articulos, resumen)
    coleccion = get_settings().qdrant_collection
    index_chunks(d.vectorizar, with_context=True)
    for c in d.metadatos:
        payload = {**c.model_dump(), "content_hash": c.content_hash}
        qdrant().overwrite_payload(coleccion, payload, points=[point_id(c.chunk_id)], wait=True)
    index_articles(d.articulos)
    # Se borra al final: si algo falla antes, lo anterior sigue respondiendo.
    for col, ids in (
        (coleccion, d.borrar_chunks),
        (articles_collection(), d.borrar_articulos),
    ):
        if ids:
            puntos = models.PointIdsList(points=[point_id(i) for i in ids])
            qdrant().delete(col, puntos, wait=True)


def _descargar(url: str) -> bytes:
    r = httpx.get(url, timeout=120, follow_redirects=True)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise ValueError("la fuente no devolvió un PDF")
    return r.content


def _md5(datos: bytes) -> str:
    return base64.b64encode(hashlib.md5(datos).digest()).decode()  # formato de Cloud Storage


def revisar(
    src: Source, bucket: storage.Bucket, *, forzar: bool, simular: bool, aprobar: bool
) -> str:
    """Procesa un documento. Devuelve: igual | sin_cambios | actualizado | simulado | revision."""
    pdf = _descargar(src.url)
    actual = bucket.get_blob(f"raw/{src.id}.pdf")
    igual = actual is not None and actual.md5_hash == _md5(pdf)
    if igual and not forzar:
        return "igual"

    chunks, articulos = _leer_pdf(pdf, src)
    viejos_c = [Chunk.model_validate(p) for p in _leer(get_settings().qdrant_collection, src.id)]
    viejos_a = [Article.model_validate(p) for p in _leer(articles_collection(), src.id)]
    d = comparar(viejos_c, viejos_a, chunks, articulos)
    print(f"    {d}")
    if not d.vacio:
        motivos = motivos_de_revision(src.id, viejos_a, articulos)
        for m in motivos:
            print(f"    revisar: {m}")
        if simular:
            return "simulado"
        if motivos and not aprobar:
            bucket.blob(f"revision/{src.id}.pdf").upload_from_string(pdf, "application/pdf")
            return "revision"
        _aplicar(d, src, articulos)
    if not igual and not simular:
        if actual is not None:  # copia de la versión anterior, por si hay que volver atrás
            fecha = datetime.now(UTC).strftime("%Y-%m-%d")
            bucket.copy_blob(actual, bucket, f"historial/{src.id}-{fecha}.pdf")
        # Va al final: si algo falló antes, la próxima corrida lo vuelve a intentar.
        bucket.blob(f"raw/{src.id}.pdf").upload_from_string(pdf, "application/pdf")
    return "sin_cambios" if d.vacio else "actualizado"


def reindexar(
    sources: list[Source], *, forzar: bool = False, simular: bool = False, aprobar: bool = False
) -> dict[str, str]:
    from app.cache import bump_corpus_version

    s = get_settings()
    bucket = storage.Client(project=s.gcp_project).bucket(s.gcs_bucket)
    qdrant().create_payload_index(
        articles_collection(), "doc_id", models.PayloadSchemaType.KEYWORD, wait=True
    )
    estados: dict[str, str] = {}
    for src in sources:
        try:
            estados[src.id] = revisar(src, bucket, forzar=forzar, simular=simular, aprobar=aprobar)
        except Exception as e:  # una fuente caída no debe frenar a las demás
            estados[src.id] = "error"
            print(f"    {type(e).__name__}: {e}")
        print(f"  {src.id:22} {estados[src.id]}", flush=True)
    # Un error pudo dejar cambios a medias: también invalida lo guardado.
    if not simular and {"actualizado", "error"} & set(estados.values()):
        bump_corpus_version()
    return estados
