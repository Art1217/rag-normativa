"""Trazas en Langfuse: qué hizo cada etapa, cuánto tardó y cuánto costó, más los votos de la UI.

Las trazas viajan en OpenTelemetry (OTLP/JSON), un estándar abierto. El resto del código no sabe que
existe Langfuse: la API le pasa los mismos eventos que manda al navegador. Sin claves configuradas no hace nada, y
si Langfuse falla se registra en el log y la consulta sigue.

Privacidad: se guarda la pregunta con los datos personales ya ocultos. No se guarda la IP ni el
historial del chat.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx

from app.core.config import get_settings
from app.guardrails.checks import mask_pii

log = logging.getLogger("rag.observability")


def enabled() -> bool:
    s = get_settings()
    return bool(s.langfuse_public_key and s.langfuse_secret_key and s.langfuse_base_url)


def _entorno() -> str:
    return "produccion" if os.getenv("K_SERVICE") else "local"


def _post(path: str, body: dict) -> bool:
    s = get_settings()
    try:
        resp = httpx.post(
            f"{s.langfuse_base_url.rstrip('/')}{path}",
            json=body,
            auth=(s.langfuse_public_key, s.langfuse_secret_key),
            headers={"x-langfuse-ingestion-version": "4"},
            timeout=5,
        )
        resp.raise_for_status()
        return True
    except Exception as e:  # la observabilidad nunca debe tumbar una consulta
        log.warning("No se pudo enviar a Langfuse: %s", e)
        return False


def _attrs(valores: dict[str, object]) -> list[dict]:
    """Atributos en formato OTLP. Las listas de texto van como tales; lo demás, como JSON."""
    out = []
    for k, v in valores.items():
        if v is None:
            continue
        if isinstance(v, list) and k.endswith(".tags"):
            valor: dict = {"arrayValue": {"values": [{"stringValue": x} for x in v]}}
        else:
            valor = {"stringValue": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}
        out.append({"key": k, "value": valor})
    return out


class RequestTrace:
    """Arma la traza de una consulta a partir de los eventos del pipeline."""

    def __init__(self, question: str, preset: str) -> None:
        self.id = uuid.uuid4().hex
        self.t0 = time.time_ns()
        self.question = mask_pii(question)[0]
        self.answer: str | None = None
        self.tags = [preset]
        self.sources: list[str] = []
        self._cost_prev = 0.0
        self._etapas: list[dict] = []

    def observe(self, ev: dict, cost_so_far: float) -> None:
        if ev["type"] == "sources":
            self.sources = [f"{s['norma']}, {s['label']}" for s in ev["sources"]]
        elif ev["type"] == "answer":
            self.answer = mask_pii(ev["answer"])[0]
            if ev.get("blocked"):
                self.tags.append("bloqueada")
            elif ev.get("cached"):
                self.tags.append("cache")
            elif "no encontré" in self.answer.lower():
                self.tags.append("no_encontrado")
        elif ev["type"] == "stage" and ev["status"] == "done":
            costo, self._cost_prev = cost_so_far - self._cost_prev, cost_so_far
            datos = {k: v for k, v in ev.items() if k not in ("type", "stage", "status", "ms")}
            fin = time.time_ns()
            self._etapas.append(
                {
                    "name": ev["stage"],
                    "ini": fin - ev.get("ms", 0) * 1_000_000,
                    "fin": fin,
                    "attrs": {
                        # "generation" es el tipo de Langfuse que admite costo.
                        "langfuse.observation.type": "generation",
                        "langfuse.observation.output": datos or None,
                        "langfuse.observation.cost_details": {"total": round(costo, 7)},
                    },
                }
            )

    def finish(self, error: bool = False) -> bool:
        if not enabled():
            return False
        if error:
            self.tags.append("error")
        # Langfuse filtra por span, así que los datos de la traza se repiten en todos.
        comunes = {
            "langfuse.trace.name": "consulta",
            "langfuse.trace.tags": self.tags,
            "langfuse.environment": _entorno(),
        }
        raiz = uuid.uuid4().hex[:16]
        spans = [
            {
                "traceId": self.id,
                "spanId": raiz,
                "name": "consulta",
                "kind": 1,
                "startTimeUnixNano": str(self.t0),
                "endTimeUnixNano": str(time.time_ns()),
                "status": {"code": 2 if error else 1},
                "attributes": _attrs(
                    {
                        **comunes,
                        "langfuse.observation.type": "span",
                        "langfuse.observation.input": self.question,
                        "langfuse.observation.output": self.answer,
                        "langfuse.observation.metadata.fuentes": self.sources,
                    }
                ),
            }
        ]
        spans += [
            {
                "traceId": self.id,
                "spanId": uuid.uuid4().hex[:16],
                "parentSpanId": raiz,
                "name": e["name"],
                "kind": 1,
                "startTimeUnixNano": str(e["ini"]),
                "endTimeUnixNano": str(e["fin"]),
                "attributes": _attrs({**comunes, **e["attrs"]}),
            }
            for e in self._etapas
        ]
        recurso = {"attributes": _attrs({"service.name": "rag-normativa"})}
        scope = [{"scope": {"name": "rag-normativa"}, "spans": spans}]
        return _post(
            "/api/public/otel/v1/traces",
            {"resourceSpans": [{"resource": recurso, "scopeSpans": scope}]},
        )


def send_vote(trace_id: str, util: bool) -> bool:
    """👍/👎 de la UI. El ID fijo hace que cambiar de opinión reemplace el voto anterior."""
    voto = {
        "id": f"{trace_id}-voto",
        "traceId": trace_id,
        "name": "util",
        "value": 1 if util else 0,
        "dataType": "BOOLEAN",
        "environment": _entorno(),
    }
    return enabled() and _post("/api/public/scores", voto)


def bad_answers(dias: int = 30) -> list[dict]:
    """Consultas con 👎, para revisarlas a mano y sumarlas al examen."""
    s = get_settings()
    ahora = datetime.now(UTC)
    out = []
    with httpx.Client(
        base_url=s.langfuse_base_url.rstrip("/"),
        auth=(s.langfuse_public_key, s.langfuse_secret_key),
        timeout=20,
    ) as c:
        votos = c.get("/api/public/v3/scores", params={"name": "util", "limit": 100})
        votos.raise_for_status()
        for v in votos.json()["data"]:
            if v["value"]:
                continue
            trace_id = v["id"].removesuffix("-voto")
            obs = c.get(
                "/api/public/v2/observations",
                params={
                    "traceId": trace_id,
                    "fields": "core,basic,io",
                    "fromStartTime": (ahora - timedelta(days=dias)).isoformat(),
                    "toStartTime": (ahora + timedelta(minutes=5)).isoformat(),
                },
            )
            obs.raise_for_status()
            raiz = next((o for o in obs.json()["data"] if o["name"] == "consulta"), None)
            if raiz:
                out.append(
                    {"question": raiz["input"], "answer": raiz["output"], "trace_id": trace_id}
                )
    return out
