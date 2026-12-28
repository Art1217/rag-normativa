"""Cliente de Vertex AI: embeddings y LLM con reintentos y contabilidad de costo.

Toda llamada a un modelo pasa por aquí, así se puede medir cuánto cuesta cada técnica
(una columna clave de la tabla de ablation).
"""

from __future__ import annotations

import contextvars
import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.core.config import get_settings

# USD por 1M tokens (entrada, salida). Verificar en cloud.google.com/vertex-ai/generative-ai/pricing
PRICES: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-embedding-001": (0.15, 0.0),
    # Ranking API: $1 por 1,000 consultas → se registra 1 "token" por consulta = $0.001
    "semantic-ranker-default@latest": (1000.0, 0.0),
}

EMBED_BATCH = 100


@dataclass
class CostTracker:
    """Acumula tokens y costo por modelo (thread-safe)."""

    tokens: dict[str, list[int]] = field(default_factory=dict)  # modelo → [entrada, salida]
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, model: str, tokens_in: int, tokens_out: int = 0) -> None:
        with self._lock:
            t = self.tokens.setdefault(model, [0, 0])
            t[0] += tokens_in
            t[1] += tokens_out

    def cost(self) -> float:
        total = 0.0
        for model, (tin, tout) in self.tokens.items():
            pin, pout = PRICES.get(model, (0.0, 0.0))
            total += tin / 1e6 * pin + tout / 1e6 * pout
        return total

    def report(self) -> str:
        lines = [f"  {m}: in={i:,} out={o:,}" for m, (i, o) in self.tokens.items()]
        return "\n".join([*lines, f"  costo estimado: ${self.cost():.4f}"])


_request_tracker: contextvars.ContextVar[CostTracker | None] = contextvars.ContextVar(
    "request_tracker", default=None
)


@dataclass
class _GlobalTracker(CostTracker):
    """Tracker global del proceso; además reenvía cada gasto al tracker del request en curso."""

    def add(self, model: str, tokens_in: int, tokens_out: int = 0) -> None:
        super().add(model, tokens_in, tokens_out)
        if (rt := _request_tracker.get()) is not None:
            rt.add(model, tokens_in, tokens_out)


tracker = _GlobalTracker()


@contextmanager
def track_request() -> Iterator[CostTracker]:
    """Mide el costo de UN request aunque haya otros en paralelo (vía ContextVar)."""
    t = CostTracker()
    token = _request_tracker.set(t)
    try:
        yield t
    finally:
        _request_tracker.reset(token)


def map_in_threads[T, R](fn: Callable[[T], R], items: Iterable[T], workers: int) -> list[R]:
    """ThreadPoolExecutor.map que propaga el contexto (tracker del request) a cada hilo."""
    items = list(items)
    contexts = [contextvars.copy_context() for _ in items]
    with ThreadPoolExecutor(max(1, min(workers, len(items) or 1))) as pool:
        return list(
            pool.map(lambda pair: pair[0].run(fn, pair[1]), zip(contexts, items, strict=True))
        )


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, errors.APIError) and exc.code in (429, 500, 502, 503, 504)


_retry = retry(
    retry=retry_if_exception(_is_retryable),
    wait=wait_exponential(multiplier=2, min=2, max=60),
    stop=stop_after_attempt(6),
    reraise=True,
)


_clients: dict[str, genai.Client] = {}
_clients_lock = threading.Lock()


def _client(location: str) -> genai.Client:
    """Un cliente por región, creado una sola vez aunque lo pidan varios hilos a la vez.

    (Con @lru_cache dos hilos podían crear clientes distintos; el que quedaba fuera del caché
    era recolectado por Python y cerraba su conexión HTTP en medio de una petición.)
    """
    with _clients_lock:
        if location not in _clients:
            _clients[location] = genai.Client(
                vertexai=True, project=get_settings().gcp_project, location=location
            )
        return _clients[location]


@_retry
def _embed_batch(texts: list[str], task_type: str) -> list[list[float]]:
    s = get_settings()
    resp = _client(s.gcp_location).models.embed_content(
        model=s.embedding_model,
        contents=texts,
        config=types.EmbedContentConfig(output_dimensionality=s.embedding_dim, task_type=task_type),
    )
    # Aproximación: ~4 caracteres por token en español.
    tracker.add(s.embedding_model, sum(len(t) for t in texts) // 4)
    return [e.values for e in resp.embeddings]


def embed_documents(texts: list[str]) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH):
        out.extend(_embed_batch(texts[i : i + EMBED_BATCH], "RETRIEVAL_DOCUMENT"))
    return out


def embed_query(text: str) -> list[float]:
    return _embed_batch([text], "RETRIEVAL_QUERY")[0]


@_retry
def generate(
    prompt: str,
    *,
    model: str | None = None,
    system: str | None = None,
    temperature: float = 0.0,
    max_output_tokens: int = 1024,
    response_schema: type | None = None,
) -> str:
    s = get_settings()
    model = model or s.llm_model
    config = types.GenerateContentConfig(
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        system_instruction=system,
    )
    if response_schema is not None:
        config.response_mime_type = "application/json"
        config.response_schema = response_schema
    resp = _client(s.llm_location).models.generate_content(
        model=model, contents=prompt, config=config
    )
    um = resp.usage_metadata
    if um:
        out_tokens = (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)
        tracker.add(model, um.prompt_token_count or 0, out_tokens)
    return resp.text or ""


def generate_json[BaseModelT: BaseModel](
    prompt: str,
    schema: type[BaseModelT],
    *,
    model: str | None = None,
    max_output_tokens: int = 1024,
    temperature: float = 0.0,
) -> BaseModelT:
    """Salida estructurada validada con Pydantic. Si el JSON llega cortado (límite de tokens) o
    inválido, reintenta una vez con el doble de tokens."""
    last_err: Exception | None = None
    for budget in (max_output_tokens, max_output_tokens * 2):
        raw = generate(
            prompt,
            model=model,
            temperature=temperature,
            max_output_tokens=budget,
            response_schema=schema,
        )
        try:
            return schema.model_validate_json(raw)
        except ValidationError as e:
            last_err = e
    raise ValueError(f"JSON inválido tras reintento: {last_err}")


def generate_stream(
    prompt: str,
    *,
    model: str | None = None,
    system: str | None = None,
    temperature: float = 0.0,
    max_output_tokens: int = 1024,
) -> Iterator[str]:
    """Genera en streaming (para mostrar la respuesta mientras se escribe)."""
    s = get_settings()
    model = model or s.llm_model
    config = types.GenerateContentConfig(
        temperature=temperature, max_output_tokens=max_output_tokens, system_instruction=system
    )
    last_usage = None
    for chunk in _client(s.llm_location).models.generate_content_stream(
        model=model, contents=prompt, config=config
    ):
        if chunk.usage_metadata:
            last_usage = chunk.usage_metadata
        if chunk.text:
            yield chunk.text
    if last_usage:
        out_tokens = (last_usage.candidates_token_count or 0) + (
            last_usage.thoughts_token_count or 0
        )
        tracker.add(model, last_usage.prompt_token_count or 0, out_tokens)


@_retry
def chat_with_tools(
    contents: list[types.Content],
    system: str,
    declarations: list[types.FunctionDeclaration] | None,
    *,
    model: str,
) -> types.GenerateContentResponse:
    """Un turno de conversación en el que el modelo puede pedir herramientas."""
    resp = _client(get_settings().llm_location).models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=1500,
            system_instruction=system,
            tools=[types.Tool(function_declarations=declarations)] if declarations else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    if um := resp.usage_metadata:
        out_tokens = (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)
        tracker.add(model, um.prompt_token_count or 0, out_tokens)
    return resp
