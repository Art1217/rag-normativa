"""Modelos de datos de la ingesta."""

from __future__ import annotations

import hashlib

from pydantic import BaseModel, Field


class Source(BaseModel):
    id: str
    titulo: str
    tipo: str
    materia: str
    url: str


class Line(BaseModel):
    """Una línea de texto limpia con la página de donde salió (1-indexada)."""

    text: str
    page: int


class Article(BaseModel):
    """Unidad estructural de una norma: un artículo o una disposición.

    Es el *parent* en la estrategia small-to-big: se recupera por sus chunks
    pequeños y se entrega completo al LLM.
    """

    doc_id: str
    doc_title: str
    norma: str  # sub-norma dentro del PDF (p. ej. "Ley N° 31572" vs. su reglamento)
    segment: int  # índice de la sub-norma dentro del PDF (0, 1, ...)
    path: list[str] = Field(default_factory=list)  # ["TÍTULO I ...", "CAPÍTULO II ..."]
    label: str  # "Artículo 3", "Primera Disposición Complementaria Final"
    number: str  # "3", "3-A", "DCF-1"
    title: str = ""
    text: str
    page_start: int
    page_end: int
    estado: str = "vigente"  # ver curation.py
    nota_vigencia: str = ""

    @property
    def article_id(self) -> str:
        return f"{self.doc_id}:{self.segment}:{self.number}"


class Chunk(BaseModel):
    """Fragmento indexable (child). Apunta a su artículo padre."""

    chunk_id: str
    parent_id: str
    doc_id: str
    doc_title: str
    norma: str
    materia: str
    path: list[str]
    label: str
    title: str
    text: str  # texto del fragmento
    context: str = ""  # contexto generado por LLM (Contextual Retrieval)
    page_start: int
    page_end: int
    chunk_index: int
    n_chunks: int
    estado: str = "vigente"  # ver curation.py
    nota_vigencia: str = ""

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:16]

    def header(self) -> str:
        """Encabezado legible que antecede al texto al indexar y citar."""
        parts = [
            self.norma or self.doc_title,
            *self.path,
            f"{self.label}. {self.title}".strip(". "),
        ]
        return " > ".join(p for p in parts if p)
