"""Extracción y limpieza de texto de PDFs de normativa.

Estrategia:
1. Extraer texto por página con PyMuPDF (los PDFs del corpus son digitales, no escaneados).
2. Quitar el "ruido" repetido en cada página (encabezados, pies, números de página)
   detectándolo por frecuencia en vez de con reglas por documento.
3. Devolver líneas con su número de página para poder citar después.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path

import pymupdf

from app.ingestion.models import Line

PAGE_NUMBER_RE = re.compile(r"^\s*(p[aá]g\.?\s*)?\d{1,4}\s*$", re.IGNORECASE)
# Una línea que se repite en más de esta fracción de páginas se considera encabezado/pie.
BOILERPLATE_PAGE_RATIO = 0.3


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace(" ", " ").replace("­", "")  # nbsp y guion suave
    return re.sub(r"[ \t]+", " ", text).strip()


def extract_pages(pdf_path: Path) -> list[list[str]]:
    with pymupdf.open(pdf_path) as doc:
        return [[normalize(ln) for ln in page.get_text().splitlines()] for page in doc]


def find_boilerplate(pages: list[list[str]]) -> set[str]:
    """Líneas que aparecen en muchas páginas distintas (encabezados y pies)."""
    counts: Counter[str] = Counter()
    for lines in pages:
        counts.update({ln for ln in lines if ln})
    min_pages = max(3, int(len(pages) * BOILERPLATE_PAGE_RATIO))
    return {ln for ln, c in counts.items() if c >= min_pages}


def parse_pdf(pdf_path: Path) -> list[Line]:
    pages = extract_pages(pdf_path)
    boilerplate = find_boilerplate(pages)
    out: list[Line] = []
    for page_no, lines in enumerate(pages, start=1):
        for ln in lines:
            if not ln or ln in boilerplate or PAGE_NUMBER_RE.match(ln):
                continue
            out.append(Line(text=ln, page=page_no))
    return out
