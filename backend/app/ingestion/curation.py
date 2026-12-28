"""Curación manual del corpus: vigencia de cada artículo y nombre correcto de cada norma.

Un RAG legal puede citar un texto real y aun así equivocarse: basta con que ese texto ya no rija
(o todavía no). El verificador no lo detecta, porque compara la respuesta con el fragmento, no con
el calendario. Por eso la vigencia es un dato del corpus y se filtra antes de buscar.

Estados:
  vigente      rige hoy (valor por defecto)
  pendiente    publicado, pero todavía no entra en vigencia
  reemplazado  texto anterior de un artículo que ya fue modificado
  indice       línea del índice del PDF, no es contenido
"""

from __future__ import annotations

import re

NO_VIGENTES = ["pendiente", "reemplazado", "indice"]

# (documento, sub-norma) → nombre con el que se cita.
NORMAS: dict[tuple[str, int], str] = {
    ("datos_personales", 0): "Ley N° 29733, Ley de Protección de Datos Personales",
    ("datos_personales", 1): "Reglamento de la Ley de Protección de Datos Personales "
    "(D.S. N° 016-2024-JUS)",
    ("ley_29783_sst", 0): "Ley N° 29783, Ley de Seguridad y Salud en el Trabajo",
    ("ley_29783_sst", 1): "Reglamento de la Ley de Seguridad y Salud en el Trabajo "
    "(D.S. N° 005-2012-TR)",
    ("teletrabajo", 0): "Ley N° 31572, Ley del Teletrabajo",
    ("teletrabajo", 2): "Reglamento de la Ley del Teletrabajo (D.S. N° 002-2023-TR)",
    ("inspeccion_trabajo", 0): "Ley N° 28806, Ley General de Inspección del Trabajo",
    ("inspeccion_trabajo", 2): "Reglamento de la Ley General de Inspección del Trabajo "
    "(D.S. N° 019-2006-TR)",
    (
        "hostigamiento_sexual",
        0,
    ): "Ley N° 27942, Ley de Prevención y Sanción del Hostigamiento Sexual",
    (
        "hostigamiento_sexual",
        2,
    ): "Reglamento de la Ley de Prevención y Sanción del Hostigamiento Sexual",
    ("tuo_mype", 2): "TUO de la Ley MYPE (D.S. N° 013-2013-PRODUCE)",
    ("tuo_mype", 3): "Ley N° 32353, nueva Ley MYPE",
}
# Artículos de otras leyes que el PDF del Código Tributario transcribe en sus disposiciones finales.
_PENAL = "D. Leg. N° 813, Ley Penal Tributaria"
ARTICULOS_AJENOS = {f"codigo_tributario:2:{n}": _PENAL for n in range(1, 6)} | {
    "codigo_tributario:2:272": "Código Penal"
}

# La Ley 32353 (27/05/2025) rige desde el día siguiente a la publicación de su reglamento (Novena
# Disposición Complementaria). Revisado el 28/12/2026: no se encontró reglamento publicado.
# Cuando salga: borrar la entrada ("tuo_mype", 3) y marcar ("tuo_mype", 2) como "reemplazado".
SEGMENTOS: dict[tuple[str, int], tuple[str, str]] = {
    ("tuo_mype", 1): ("indice", ""),
    ("tuo_mype", 3): (
        "pendiente",
        "Aún no rige: la Ley N° 32353 entra en vigencia cuando se publique su reglamento. "
        "Mientras tanto se aplica el TUO de la Ley MYPE (D.S. N° 013-2013-PRODUCE).",
    ),
}

# SUNAT imprime primero el texto actual y debajo el anterior, así que el "~2" es el antiguo.
# Lista revisada una por una: hay "~2" que NO son versiones (continuaciones de tablas o citas).
_CT_ANTERIORES = [
    "6~2",
    "12~2",
    "23~2",
    "28~2",
    "31~2",
    "38~2",
    "39~2",
    "50~2",
    "80~2",
    "97~2",
    "100~2",
    "111~2",
    "112~3",
    "129~2",
    "150~2",
    "156~2",
    "165~2",
    "170~2",
    "180~2",
    "181~2",
]
NOTA_REEMPLAZADO = "Texto anterior: este artículo fue modificado y esta versión ya no se aplica."
REEMPLAZADOS = {f"codigo_tributario:1:{n}" for n in _CT_ANTERIORES}

# Preguntas que piden justamente un texto que no rige hoy: ahí no se filtra (pero se avisa).
_PIDE_NO_VIGENTE = re.compile(
    r"32353|nueva\s+ley\s+(de\s+(la\s+|las\s+)?)?mypes?|(texto|versi[oó]n|redacci[oó]n)\s+anterior"
    r"|derogad|qu[eé]\s+dec[ií]a|antes\s+de\s+(la\s+modificaci[oó]n|ser\s+modificad|20\d\d)",
    re.IGNORECASE,
)


def curar(article_id: str, norma: str) -> dict[str, str]:
    """Metadatos curados de un artículo: {norma, estado, nota_vigencia}."""
    doc, seg, _ = article_id.split(":", 2)
    clave = (doc, int(seg))
    nombre = ARTICULOS_AJENOS.get(article_id) or NORMAS.get(clave, norma)
    if article_id in REEMPLAZADOS:
        return {"norma": nombre, "estado": "reemplazado", "nota_vigencia": NOTA_REEMPLAZADO}
    estado, nota = SEGMENTOS.get(clave, ("vigente", ""))
    return {"norma": nombre, "estado": estado, "nota_vigencia": nota}


def pide_no_vigente(question: str) -> bool:
    return bool(_PIDE_NO_VIGENTE.search(question))
