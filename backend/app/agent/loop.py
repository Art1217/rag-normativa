"""Agente: el modelo decide qué herramienta usar, en qué orden y cuándo parar.

Es un bucle sobre el function calling de Gemini, sin framework: pide herramientas, se ejecutan, se
le devuelve el resultado y se repite hasta que responde o llega a MAX_PASOS. Las citas [n] apuntan
a una lista de fuentes que crece con cada búsqueda.
"""

from __future__ import annotations

import re
import time
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

from google.genai import types

from app.agent import tools
from app.core.config import get_settings
from app.generation.prompts import NOT_FOUND
from app.llm.vertex import chat_with_tools
from app.retrieval.hybrid import Hit

MAX_PASOS = 5
MAX_LLAMADAS = 10  # en total: el modelo puede pedir varias herramientas en un mismo paso

SYSTEM = """Eres un asistente de normativa peruana para pequeñas y medianas empresas. Hoy es {hoy}.

Reglas:
1. Para cualquier regla, plazo, porcentaje o monto legal usa las herramientas de normas; no \
respondas de memoria.
2. Para cualquier cuenta usa las calculadoras; no calcules tú.
3. Si la pregunta combina una regla y una cuenta, primero busca la regla y luego calcula con lo \
que dice el artículo.
4. Cita lo que venga de una norma con el número de su fuente, p. ej. [1]. Los resultados de las \
calculadoras no llevan cita.
5. Explica la cuenta en una línea, con los datos que usaste, para que se pueda comprobar.
6. Si falta un dato del usuario (un sueldo, una fecha), dilo y explica la regla con lo que tienes. \
No inventes datos.
7. Si después de buscar las normas no contienen la respuesta, responde exactamente: "{no}"
8. Si una fuente trae aviso de vigencia, explica que ese texto no rige hoy.
9. Responde en español sencillo y breve. No des asesoría legal personalizada."""

_S, _N, _I = {"type": "string"}, {"type": "number"}, {"type": "integer"}


def _decl(nombre: str, desc: str, props: dict, req: list[str]) -> types.FunctionDeclaration:
    esquema = {"type": "object", "properties": props, "required": req}
    return types.FunctionDeclaration(name=nombre, description=desc, parameters_json_schema=esquema)


DECLARACIONES = [
    _decl(
        "buscar_normativa",
        "Busca artículos vigentes por tema. Úsala cuando no sepas qué artículo aplica.",
        {"consulta": {**_S, "description": "Tema en términos legales, sin datos personales"}},
        ["consulta"],
    ),
    _decl(
        "obtener_articulo",
        "Trae un artículo completo cuando ya conoces la norma y el número.",
        {"norma": {**_S, "enum": list(tools.NORMAS)}, "numero": {**_S, "description": "p. ej. 43"}},
        ["norma", "numero"],
    ),
    _decl(
        "calcular_uit",
        "Valor oficial de la UIT de un año, y conversión de UIT a soles o de soles a UIT.",
        {"anio": _I, "uits": _N, "soles": _N},
        ["anio"],
    ),
    _decl(
        "sumar_dias_habiles",
        "Fecha en que vence un plazo en días hábiles. Descuenta fines de semana y feriados "
        "nacionales, y cuenta desde el día siguiente a la fecha dada.",
        {"desde": {**_S, "description": "Fecha del hecho o notificación, AAAA-MM-DD"}, "dias": _I},
        ["desde", "dias"],
    ),
    _decl(
        "calcular",
        "Aritmética exacta: suma, resta, multiplicación, división y paréntesis.",
        {"expresion": {**_S, "description": "p. ej. (1500 / 30) * 10 * 5"}},
        ["expresion"],
    ),
]


class _Fuentes:
    def __init__(self) -> None:
        self.hits: list[Hit] = []

    def add(self, hit: Hit) -> dict:
        n = next((i for i, h in enumerate(self.hits, 1) if h.chunk_id == hit.chunk_id), None)
        if n is None:
            self.hits.append(hit)
            n = len(self.hits)
        p = hit.payload
        out = {"fuente": n, "norma": p["norma"], "articulo": p["label"], "texto": p["text"]}
        if p.get("nota_vigencia"):
            out["aviso_vigencia"] = p["nota_vigencia"]
        return out


def _ejecutar(nombre: str, args: dict, fuentes: _Fuentes) -> tuple[dict, str]:
    """Devuelve el resultado para el modelo y un resumen corto para la boleta."""
    if nombre == "buscar_normativa":
        hits = tools.buscar(str(args["consulta"])[:300])
        return {"resultados": [fuentes.add(h) for h in hits]}, f"Busqué: {args['consulta']}"
    if nombre == "obtener_articulo":
        hit = tools.articulo(str(args["norma"]), str(args["numero"]))
        if hit is None:
            return {"error": "No existe ese artículo o fue derogado."}, "Ese artículo no existe"
        return fuentes.add(hit), f"Leí el {hit.payload['label'].lower()} completo"
    fn = {
        "calcular_uit": tools.calcular_uit,
        "sumar_dias_habiles": tools.sumar_dias_habiles,
        "calcular": tools.calcular,
    }[nombre]
    r = fn(**args)
    valor = r.get("valor_uit", "")
    return r, r.get("resultado") or r.get("error") or f"UIT {args.get('anio')}: {valor}"


def run_agent(question: str) -> Generator[dict, None, tuple[str, _Fuentes, list[str]]]:
    """Emite un evento por herramienta. Devuelve (respuesta, fuentes, resultados de cálculos)."""
    hoy = (datetime.now(UTC) - timedelta(hours=5)).date()  # hora de Lima
    system = SYSTEM.format(hoy=f"{tools.fecha_larga(hoy)} ({hoy.isoformat()})", no=NOT_FOUND)
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=question)])]
    fuentes, calculos, pasos = _Fuentes(), [], []
    llamadas = 0
    model = get_settings().llm_model

    for paso in range(MAX_PASOS + 1):
        # En la última vuelta no se ofrecen herramientas: tiene que responder con lo que hay.
        ultima = paso == MAX_PASOS or llamadas >= MAX_LLAMADAS
        resp = chat_with_tools(contents, system, None if ultima else DECLARACIONES, model=model)
        pedidos = [] if ultima else (resp.function_calls or [])
        if not pedidos:
            return (resp.text or NOT_FOUND).strip(), fuentes, calculos
        contents.append(resp.candidates[0].content)
        partes = []
        for fc in pedidos:
            llamadas += 1
            t0 = time.perf_counter()
            if llamadas > MAX_LLAMADAS:
                r, resumen = {"error": "Límite de herramientas alcanzado."}, "Límite alcanzado"
            else:
                try:
                    r, resumen = _ejecutar(fc.name, dict(fc.args or {}), fuentes)
                except (KeyError, TypeError, ValueError) as e:  # argumentos mal formados
                    r, resumen = {"error": f"Argumentos inválidos: {e}"}, "Pedido mal formado"
            if "resultado" in r or "valor_uit" in r:
                calculos.append("; ".join(f"{k}: {v}" for k, v in r.items() if v))
            pasos.append(
                {
                    "tool": fc.name,
                    "resumen": re.sub(r"\s+", " ", resumen)[:160],
                    "ms": int((time.perf_counter() - t0) * 1000),
                }
            )
            partes.append(types.Part.from_function_response(name=fc.name, response=r))
            yield {"type": "stage", "stage": "agent", "status": "start", "pasos": list(pasos)}
        contents.append(types.Content(role="user", parts=partes))
    raise AssertionError("inalcanzable")
