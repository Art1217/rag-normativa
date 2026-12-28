"""API HTTP del asistente.

Endpoints:
  GET  /api/health
  GET  /api/presets                 presets de técnicas (rapido / seguro / agente / baseline)
  POST /api/chat                    respuesta en streaming (Server-Sent Events)
  POST /api/feedback                voto 👍/👎 sobre una respuesta
  GET  /api/articles/{article_id}   artículo completo (al hacer clic en una cita)
  GET  /api/eval/reports            resultados del ablation (página de evaluación)
  GET  /*                           el frontend estático (un solo servicio en Cloud Run)

Protecciones para una demo pública: rate limit por IP y tope de gasto diario.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.core.config import PRESETS, PipelineFlags, get_settings
from app.llm.vertex import track_request
from app.observability import RequestTrace, enabled, send_vote
from app.pipeline.rag import answer_events
from app.retrieval.hybrid import fetch_articles

log = logging.getLogger("rag")
ROOT = Path(__file__).resolve().parents[3]  # raíz del repo (en el contenedor: /app)
REPORTS_DIR = ROOT / "eval" / "reports"
STATIC_DIR = ROOT / "frontend" / "out"  # build estático de Next.js

app = FastAPI(title="rag-normativa", version="0.1.0")
_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# --- Protecciones de costo -------------------------------------------------------------------
class _Guard:
    """Rate limit por IP (ventana deslizante) + presupuesto diario en USD (en memoria)."""

    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.day = ""
        self.spent = 0.0
        self.lock = threading.Lock()

    def check(self, ip: str) -> None:
        s = get_settings()
        now = time.time()
        with self.lock:
            today = datetime.now(UTC).strftime("%Y-%m-%d")
            if today != self.day:
                self.day, self.spent = today, 0.0
            if self.spent >= s.daily_budget_usd:
                raise HTTPException(429, "Se alcanzó el presupuesto diario de la demo.")
            q = self.hits[ip]
            while q and now - q[0] > s.rate_limit_window_s:
                q.popleft()
            if len(q) >= s.rate_limit_requests:
                raise HTTPException(429, "Demasiadas consultas; espera unos minutos.")
            q.append(now)

    def add_cost(self, usd: float) -> None:
        with self.lock:
            self.spent += usd


guard = _Guard()
vote_guard = _Guard()  # límite aparte: votar no gasta el cupo de preguntas


def client_ip(request: Request) -> str:
    """Cloud Run agrega la IP real AL FINAL de X-Forwarded-For. Lo anterior lo escribe el cliente:
    usar el primer valor permitiría evadir el límite inventando una IP distinta cada vez."""
    if xff := request.headers.get("x-forwarded-for"):
        return xff.split(",")[-1].strip()
    return request.client.host if request.client else "?"


# --- Modelos ---------------------------------------------------------------------------------
class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    preset: Literal["baseline", "rapido", "seguro", "agente"] | None = "seguro"
    flags: PipelineFlags | None = None  # si viene, tiene prioridad sobre el preset
    history: list[Message] = Field(default_factory=list, max_length=10)


# --- Endpoints -------------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/presets")
def presets() -> dict:
    return {name: flags.model_dump() for name, flags in PRESETS.items()}


@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request) -> StreamingResponse:
    guard.check(client_ip(request))
    flags = req.flags or PRESETS[req.preset or "seguro"]
    history = [m.model_dump() for m in req.history]

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict | None] = asyncio.Queue()

    def put(ev: dict | None) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ev)

    def worker() -> None:
        # Todo el pipeline corre en UN hilo: así el tracker de costo del request (ContextVar)
        # sigue vigente de principio a fin.
        t0 = time.perf_counter()
        cost = None
        traza = RequestTrace(req.question, "a_medida" if req.flags else req.preset or "seguro")
        fallo = False
        try:
            with track_request() as cost:
                for ev in answer_events(req.question, flags, history=history, stream=True):
                    traza.observe(ev, cost.cost())
                    put(ev)
                usd = cost.cost()
            put(
                {
                    "type": "done",
                    "cost_usd": round(usd, 5),
                    "total_ms": int((time.perf_counter() - t0) * 1000),
                    "flags": flags.model_dump(),
                    "trace_id": traza.id if enabled() else None,
                }
            )
        except Exception:  # el cliente recibe un aviso genérico; el detalle queda en los logs
            fallo = True
            log.exception("Falló la consulta")
            put({"type": "error", "message": "no pude completar la consulta. Intenta de nuevo."})
        finally:
            # También si falló a medias: lo gastado cuenta para el tope diario.
            guard.add_cost(cost.cost() if cost else 0.0)
            # Antes de cerrar la conexión: Cloud Run quita la CPU cuando el request termina.
            traza.finish(error=fallo)
            put(None)

    threading.Thread(target=worker, daemon=True).start()

    async def sse():
        while (ev := await queue.get()) is not None:
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class Feedback(BaseModel):
    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    util: bool


@app.post("/api/feedback")
def feedback(req: Feedback, request: Request) -> dict:
    vote_guard.check(client_ip(request))
    if not send_vote(req.trace_id, req.util):
        raise HTTPException(503, "No se pudo guardar el voto.")
    return {"status": "ok"}


@app.get("/api/articles/{article_id:path}")
def article(article_id: str) -> dict:
    found = fetch_articles([article_id])
    if article_id not in found:
        raise HTTPException(404, "Artículo no encontrado")
    return found[article_id]


@app.get("/api/eval/reports")
def eval_reports() -> dict:
    order = ["baseline", "+ctx", "+rerank", "+query_rewrite", "+crag", "+small_to_big", "full"]
    order.append("seguro")  # lo que usa la web
    out: dict[str, dict] = {}
    for name in order + ["hybrid", "hybrid_w03"]:
        f = REPORTS_DIR / f"{name}.json"
        if f.exists():
            out[name] = json.loads(f.read_text(encoding="utf-8"))
    return {"order": [n for n in order if n in out], "reports": out}


# El frontend (Next.js exportado) se sirve desde el mismo servicio: misma URL, sin CORS.
# Se monta al final para que las rutas /api/* tengan prioridad.
if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
