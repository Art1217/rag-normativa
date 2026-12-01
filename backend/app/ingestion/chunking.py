"""Chunking estructural para normativa (parent = artículo, child = fragmento).

En vez de cortar cada N caracteres, se sigue la estructura de la norma:
TÍTULO → CAPÍTULO → Artículo. Cada artículo es una unidad de sentido completa;
solo los artículos largos se parten en fragmentos más pequeños (children).
"""

from __future__ import annotations

import re

from app.ingestion.models import Article, Chunk, Line, Source

# "Artículo 1.- ", "Artículo 1º.- ", "Artículo 16-A.- ", "Artículo 2 bis.", "Artículo 3. Título"
# Exige puntuación tras el número para no confundir con referencias ("el Artículo 29º de este Código").
# Prefijos tolerados: comilla de artículo modificado (“Artículo 7.-) y marcador de nota ((10) Artículo 11°.-).
ARTICLE_RE = re.compile(
    r"^[“\"']?\s*(?:\(\d+\)\s*)?Art[íi]culo\s+(?P<num>\d+)\s*[°º]?\s*(?P<suf>-?\s?[A-Z]\b|bis\b|ter\b)?\s*[°º]?\s*"
    r"(?:\.\s*-|\.-|\.|–|—|-)\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
HEADING_RE = re.compile(
    r"^(?P<kind>LIBRO|T[ÍI]TULO|CAP[ÍI]TULO|SUB\s?CAP[ÍI]TULO|SECCI[ÓO]N)\s+"
    r"(?P<id>[IVXLCDM]+|[ÚU]NICO|PRELIMINAR|PRIMERO|SEGUNDO|TERCERO|CUARTO|QUINTO|\d+)\b\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
# Normas del Título Preliminar del Código Tributario: "NORMA I: CONTENIDO"
NORMA_TP_RE = re.compile(
    r"^[“\"']?\s*(?:\(\d+\)\s*)?NORMA\s+(?P<num>[IVXL]+)\s*[:.\-]+\s*(?P<rest>.*)$"
)
DISPOSICIONES_RE = re.compile(r"^DISPOSICI[ÓO]N(ES)?\s+COMPLEMENTARIA", re.IGNORECASE)
ORDINALES = [
    "PRIMERA",
    "SEGUNDA",
    "TERCERA",
    "CUARTA",
    "QUINTA",
    "SEXTA",
    "SÉPTIMA",
    "OCTAVA",
    "NOVENA",
    "DÉCIMA",
    "UNDÉCIMA",
    "DUODÉCIMA",
    "DECIMOTERCERA",
    "DECIMOCUARTA",
    "DECIMOQUINTA",
    "DECIMOSEXTA",
    "DECIMOSÉPTIMA",
    "DECIMOOCTAVA",
    "DECIMONOVENA",
    "VIGÉSIMA",
]
DISPOSICION_ITEM_RE = re.compile(
    r"^(?P<ord>" + "|".join(ORDINALES) + r"|ÚNICA)\.?\s*(?:\.-|\.|-|–)\s*(?P<rest>.*)$",
)
NORMA_HINT_RE = re.compile(
    r"^(REGLAMENTO DE LA|LEY N|DECRETO SUPREMO|DECRETO LEGISLATIVO|TEXTO [ÚU]NICO ORDENADO|"
    r"CONSTITUCI[ÓO]N POL[ÍI]TICA)",
    re.IGNORECASE,
)
LEVEL = {"LIBRO": 0, "TITULO": 1, "CAPITULO": 2, "SUBCAPITULO": 3, "SECCION": 3}

# Tamaño objetivo de cada child (en caracteres; ~4 caracteres por token en español).
CHILD_MAX_CHARS = 1600
CHILD_OVERLAP_CHARS = 200
# Artículos con menos texto que esto son entradas del índice (tabla de contenido), no contenido.
MIN_ARTICLE_CHARS = 40


def _kind_key(kind: str) -> str:
    k = kind.upper().replace(" ", "")
    return k.translate(str.maketrans("ÍÓ", "IO"))


def join_lines(lines: list[str]) -> str:
    """Une líneas cortadas por el ancho de columna del PDF, preservando párrafos e incisos."""
    out = ""
    for ln in lines:
        if not out:
            out = ln
        elif out.endswith("-") and not out.endswith(" -"):  # palabra partida con guion
            out = out[:-1] + ln
        elif re.match(r"^(\d+(\.\d+)*\.?|[a-zñ]\)|[ivx]+\.|\(\d+\)|[-•])\s", ln) or out.endswith(
            (".", ":", ";")
        ):
            out += "\n" + ln  # nuevo inciso o nuevo párrafo
        else:
            out += " " + ln
    return out.strip()


_CONNECTORS = {
    "de",
    "del",
    "la",
    "el",
    "los",
    "las",
    "y",
    "o",
    "a",
    "en",
    "su",
    "sus",
    "que",
    "con",
    "por",
    "para",
    "al",
    "se",
    "un",
    "una",
    "lo",
    "como",
    "e",
    "u",
}
TITLE_MAX_WORDS = 14


def split_title(rest: str, body: list[str]) -> tuple[str, list[str]]:
    """Separa el título del artículo de su cuerpo.

    "Artículo 6. Teletrabajo dentro del territorio / nacional o fuera de este / 6.1. ..." → título
    de 2 líneas. "Artículo 7.- Todos tienen derecho a la / protección de su salud..." (Constitución,
    sin título) → todo es cuerpo. Regla: un título es corto, no termina en conector ni en punto,
    y lo que sigue empieza en mayúscula o número.
    """
    rest = rest.strip(" .-")
    if not rest:
        # Título en mayúsculas en la línea siguiente ("Artículo 14°.-" / "PRESUNCION DE ...").
        if body and body[0].isupper() and len(body[0].split()) <= TITLE_MAX_WORDS:
            return body[0].strip(" .-"), body[1:]
        return "", body
    cand, i = [rest], 0
    while i < len(body) and body[i][:1].islower() and len(cand) < 3:
        cand.append(body[i])
        i += 1
    title = " ".join(cand)
    words = title.split()
    next_ok = i == len(body) or not body[i][:1].islower()
    is_title = (
        next_ok
        and len(words) <= TITLE_MAX_WORDS
        and words[-1].lower() not in _CONNECTORS
        and not title.endswith((",", ";", ":"))
        and not (title.endswith(".") and len(words) > 6)  # oración completa, no título
    )
    if is_title:
        return title.strip(" .-"), body[i:]
    return "", [rest, *body]


class _Builder:
    def __init__(self, source: Source) -> None:
        self.source = source
        self.articles: list[Article] = []
        self.path: dict[int, str] = {}
        self.segment = 0
        self.norma = source.titulo
        self.recent: list[str] = []  # líneas recientes para inferir el nombre de la sub-norma
        self.in_dispositions = ""
        self.cur: dict | None = None
        self.last_num: int | None = None
        self.pending_heading: int | None = None
        self.headings_since_article = False
        self.seen: dict[tuple[int, str], int] = {}

    def _flush(self) -> None:
        if not self.cur:
            return
        title, body = split_title(self.cur["title"], self.cur["lines"])
        self.cur["title"] = title
        text = join_lines(body)
        if len(text) >= MIN_ARTICLE_CHARS:
            # Mismo número repetido en la sub-norma (p. ej. el Código Tributario de SUNAT trae el
            # texto anterior y el modificado): se conservan ambos con sufijo "~2", "~3"...
            key = (self.cur["segment"], self.cur["number"])
            self.seen[key] = self.seen.get(key, 0) + 1
            if self.seen[key] > 1:
                self.cur["number"] = f"{self.cur['number']}~{self.seen[key]}"
            self.articles.append(
                Article(
                    doc_id=self.source.id,
                    doc_title=self.source.titulo,
                    norma=self.cur["norma"],
                    segment=self.cur["segment"],
                    path=self.cur["path"],
                    label=self.cur["label"],
                    number=self.cur["number"],
                    title=self.cur["title"],
                    text=text,
                    page_start=self.cur["page_start"],
                    page_end=self.cur["page_end"],
                )
            )
        self.cur = None

    def _guess_norma(self) -> str:
        """Nombre de la sub-norma: la última línea tipo "REGLAMENTO DE LA..." + su continuación
        en mayúsculas (los títulos largos vienen partidos en varias líneas)."""
        for i in range(len(self.recent) - 1, -1, -1):
            ln = self.recent[i]
            if NORMA_HINT_RE.match(ln) and ln.isupper():
                parts = [ln]
                for nxt in self.recent[i + 1 : i + 4]:
                    if not nxt.isupper() or NORMA_HINT_RE.match(nxt) or HEADING_RE.match(nxt):
                        break
                    parts.append(nxt)
                return " ".join(parts).rstrip(" ,").title()
        return self.norma

    def _start(self, label: str, number: str, title: str, page: int) -> None:
        self._flush()
        self.cur = {
            "norma": self.norma,
            "segment": self.segment,
            "path": [self.path[k] for k in sorted(self.path)],
            "label": label,
            "number": number,
            "title": title.strip(" .-"),
            "lines": [],
            "page_start": page,
            "page_end": page,
        }

    def feed(self, line: Line) -> None:
        text = line.text

        # "Artículo 23-" al final de línea es "Artículo 23-A" partido en dos líneas (una referencia
        # dentro de una modificatoria), no el inicio de un artículo.
        if (m := ARTICLE_RE.match(text)) and not (text.rstrip().endswith("-") and not m["rest"]):
            num = int(m["num"])
            suffix = (m["suf"] or "").replace(" ", "").upper()
            # Reinicio de numeración (Artículo 1 después de artículos mayores) → nueva sub-norma.
            if num == 1 and not suffix and self.last_num is not None and self.last_num > 1:
                self.segment += 1
                self.norma = self._guess_norma()
                if (
                    not self.headings_since_article
                ):  # conservar "CAPÍTULO I" si ya abrió la nueva norma
                    self.path = {}
                self.in_dispositions = ""
            self.headings_since_article = False
            self.last_num = num
            number = f"{num}{suffix}"
            label = f"Artículo {num}{('-' + suffix.lstrip('-')) if suffix else ''}"
            self.in_dispositions = ""
            self._start(label, number, m["rest"], line.page)
            self.pending_heading = None
            return

        if m := NORMA_TP_RE.match(text):
            self.in_dispositions = ""
            self._start(f"Norma {m['num']}", f"TP-{m['num']}", m["rest"], line.page)
            self.pending_heading = None
            return

        # Los encabezados reales van en mayúsculas ("LIBRO TERCERO"); "Libro Tercero del presente
        # Código..." dentro de un artículo es una referencia, no un encabezado.
        if (m := HEADING_RE.match(text)) and m["kind"].isupper():
            level = LEVEL.get(_kind_key(m["kind"]), 3)
            self.path = {k: v for k, v in self.path.items() if k < level}
            self.path[level] = f"{m['kind'].upper()} {m['id'].upper()} {m['rest']}".strip()
            self.pending_heading = level if not m["rest"] else None
            self.headings_since_article = True
            self._flush()
            self.recent.append(text)
            return

        if DISPOSICIONES_RE.match(text):
            self._flush()
            self.in_dispositions = text.title()
            self.path = {}
            self.pending_heading = None
            self.recent.append(text)
            return

        if self.in_dispositions and (m := DISPOSICION_ITEM_RE.match(text)):
            idx = ORDINALES.index(m["ord"]) + 1 if m["ord"] in ORDINALES else 1
            abbr = "".join(w[0] for w in self.in_dispositions.split() if w[0].isupper())
            self._start(
                f"{m['ord'].title()} {self.in_dispositions}", f"{abbr}-{idx}", m["rest"], line.page
            )
            return

        # Nombre del encabezado en la línea siguiente ("CAPÍTULO I" / "DISPOSICIONES GENERALES").
        if self.pending_heading is not None and text.isupper() and not ARTICLE_RE.match(text):
            self.path[self.pending_heading] += f" {text}"
            if len(self.path[self.pending_heading]) > 120:  # nombres largos ocupan 2-3 líneas
                self.pending_heading = None
            self.recent.append(text)
            return
        self.pending_heading = None

        self.recent = (self.recent + [text])[-40:]
        if self.cur is not None:
            self.cur["lines"].append(text)
            self.cur["page_end"] = line.page

    def finish(self) -> list[Article]:
        self._flush()
        return self.articles


def split_articles(lines: list[Line], source: Source) -> list[Article]:
    builder = _Builder(source)
    for ln in lines:
        builder.feed(ln)
    return builder.finish()


def _split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    """Parte un texto largo respetando párrafos/incisos; cae a oraciones si un párrafo es enorme."""
    if len(text) <= max_chars:
        return [text]
    units: list[str] = []
    for para in text.split("\n"):
        if len(para) <= max_chars:
            units.append(para)
        else:
            units.extend(re.split(r"(?<=[.;])\s+", para))
    pieces: list[str] = []
    cur = ""
    for u in units:
        if cur and len(cur) + len(u) + 1 > max_chars:
            pieces.append(cur)
            tail = cur[-overlap:]
            cur = tail[tail.find(" ") + 1 :] + "\n" + u if overlap else u
        else:
            cur = f"{cur}\n{u}" if cur else u
    if cur:
        pieces.append(cur)
    return pieces


def chunk_articles(
    articles: list[Article],
    source: Source,
    max_chars: int = CHILD_MAX_CHARS,
    overlap: int = CHILD_OVERLAP_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for art in articles:
        pieces = _split_text(art.text, max_chars, overlap)
        for i, piece in enumerate(pieces):
            chunks.append(
                Chunk(
                    chunk_id=f"{art.article_id}:{i}",
                    parent_id=art.article_id,
                    doc_id=art.doc_id,
                    doc_title=art.doc_title,
                    norma=art.norma,
                    materia=source.materia,
                    path=art.path,
                    label=art.label,
                    title=art.title,
                    text=piece,
                    page_start=art.page_start,
                    page_end=art.page_end,
                    chunk_index=i,
                    n_chunks=len(pieces),
                )
            )
    return chunks
