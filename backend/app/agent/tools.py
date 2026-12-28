"""Herramientas del agente. Las cuentas las hace el código: un LLM puede equivocarse al multiplicar
o al saltarse un feriado, y en un plazo legal eso cuesta caro.

Datos oficiales a mano, con su fuente. Hay que actualizarlos cada año.
"""

from __future__ import annotations

import ast
import operator
from datetime import date, timedelta
from decimal import Decimal

from app.core.config import PRESETS
from app.ingestion.curation import curar
from app.pipeline.retrieve import retrieve
from app.retrieval.hybrid import Hit, fetch_articles, fetch_chunks

# https://www.sunat.gob.pe/indicestasas/uit.html (consultado el 28/12/2026). La UIT 2027 aún no se
# había publicado; al agregarla, basta con sumar una línea.
UIT = {
    2015: 3850, 2016: 3950, 2017: 4050, 2018: 4150, 2019: 4200, 2020: 4300,
    2021: 4400, 2022: 4600, 2023: 4950, 2024: 5150, 2025: 5350, 2026: 5500,
}  # fmt: skip

# Feriados nacionales de fecha fija (D. Leg. 713 y modificatorias). El 7/6 y el 23/7 existen desde
# 2024, así que el cálculo no admite años anteriores.
_FIJOS = {
    (1, 1): "Año Nuevo",
    (5, 1): "Día del Trabajo",
    (6, 7): "Batalla de Arica",
    (6, 29): "San Pedro y San Pablo",
    (7, 23): "Día de la Fuerza Aérea",
    (7, 28): "Fiestas Patrias",
    (7, 29): "Fiestas Patrias",
    (8, 6): "Batalla de Junín",
    (8, 30): "Santa Rosa de Lima",
    (10, 8): "Combate de Angamos",
    (11, 1): "Todos los Santos",
    (12, 8): "Inmaculada Concepción",
    (12, 9): "Batalla de Ayacucho",
    (12, 25): "Navidad",
}
PRIMER_ANIO, ULTIMO_ANIO = 2024, 2027
_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_MESES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "setiembre",
    "octubre",
    "noviembre",
    "diciembre",
]

NORMAS: dict[str, str] = {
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


def _soles(x: Decimal) -> str:
    return f"S/ {x:,.2f}".removesuffix(".00")


def calcular_uit(anio: int, uits: float | None = None, soles: float | None = None) -> dict:
    """Convierte UIT a soles o soles a UIT con el valor oficial del año."""
    if anio not in UIT:
        motivo = (
            "todavía no tengo un valor oficial publicado"
            if anio > max(UIT)
            else f"solo tengo valores desde {min(UIT)}"
        )
        return {"error": f"No hay UIT {anio}: {motivo}. No la estimes."}
    valor = Decimal(UIT[anio])
    out = {"anio": anio, "valor_uit": _soles(valor)}
    if uits is not None:
        out["resultado"] = f"{uits:g} UIT de {anio} = {_soles(valor * Decimal(str(uits)))}"
    if soles is not None:
        n = Decimal(str(soles)) / valor
        out["resultado"] = f"{_soles(Decimal(str(soles)))} = {n:.4f}".rstrip("0").rstrip(".") + (
            f" UIT de {anio}"
        )
    return out


def _pascua(anio: int) -> date:
    """Domingo de Resurrección (algoritmo de Meeus)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mes, dia = divmod(h + m - 7 * n + 114, 31)
    return date(anio, mes, dia + 1)


def feriado(d: date) -> str | None:
    pascua = _pascua(d.year)
    if d in (pascua - timedelta(3), pascua - timedelta(2)):
        return "Semana Santa"
    return _FIJOS.get((d.month, d.day))


def fecha_larga(d: date) -> str:
    return f"{_DIAS[d.weekday()]} {d.day} de {_MESES[d.month - 1]} de {d.year}"


def sumar_dias_habiles(desde: str, dias: int) -> dict:
    """Vencimiento de un plazo en días hábiles, contando desde el día siguiente a `desde`."""
    try:
        d = date.fromisoformat(desde)
    except ValueError:
        return {"error": "La fecha debe tener el formato AAAA-MM-DD."}
    if not 1 <= dias <= 365:
        return {"error": "Los días deben estar entre 1 y 365."}
    saltados: list[str] = []
    faltan = dias
    while faltan:
        d += timedelta(1)
        if not PRIMER_ANIO <= d.year <= ULTIMO_ANIO:
            return {"error": f"Solo tengo los feriados de {PRIMER_ANIO} a {ULTIMO_ANIO}."}
        if d.weekday() >= 5:
            continue
        if nombre := feriado(d):
            saltados.append(f"{d.day} de {_MESES[d.month - 1]} ({nombre})")
            continue
        faltan -= 1
    out = {
        "resultado": f"{dias} días hábiles contados desde el día siguiente al "
        f"{fecha_larga(date.fromisoformat(desde))} vencen el {fecha_larga(d)}",
        "feriados_descontados": saltados,
        "aviso": "No considera días no laborables decretados ni feriados regionales.",
    }
    if d.year > max(UIT):
        out["aviso"] += f" El calendario oficial de {d.year} podría cambiar."
    return out


_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def calcular(expresion: str) -> dict:
    """Aritmética exacta: + - * / y paréntesis. No ejecuta código."""

    def ev(n: ast.AST) -> Decimal:
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return Decimal(str(n.value))
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        raise ValueError

    try:
        if len(expresion) > 120:
            raise ValueError
        r = ev(ast.parse(expresion, mode="eval").body)
    except (ValueError, SyntaxError, ArithmeticError, RecursionError):
        return {"error": "Expresión inválida: usa solo números, + - * / y paréntesis."}
    return {"resultado": f"{expresion} = {r:,.2f}".removesuffix(".00")}


def buscar(consulta: str, cantidad: int = 5) -> list[Hit]:
    return retrieve(consulta, PRESETS["rapido"])[:cantidad]


def articulo(norma: str, numero: str) -> Hit | None:
    """Artículo completo por número exacto, con la forma de un resultado de búsqueda."""
    limpio = numero.strip().upper().removeprefix("ARTÍCULO").strip(" .°º")
    article_id = f"{NORMAS.get(norma, '?')}:{limpio}"
    art = fetch_articles([article_id]).get(article_id)
    chunks = fetch_chunks([article_id], limit=1) if art else []
    if not art or not chunks:
        return None
    payload = {**chunks[0].payload, "text": art["text"][:6000]}
    payload |= curar(article_id, art["norma"])
    return Hit(chunk_id=f"{article_id}:completo", score=1.0, payload=payload)
