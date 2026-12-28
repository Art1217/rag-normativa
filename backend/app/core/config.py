"""Configuración central: credenciales, modelos y feature flags del pipeline.

Cada técnica avanzada se puede activar/desactivar con un flag. Esto permite
correr el ablation (baseline vs. +técnica) sin cambiar código.
"""

from functools import lru_cache

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class PipelineFlags(BaseModel):
    """Técnicas del pipeline RAG. El baseline es todo en False."""

    hybrid_search: bool = False  # dense + BM25 con fusión RRF
    sparse_weight: float = 1.0  # peso de BM25 en la fusión (el denso pesa 1.0)
    contextual_chunks: bool = False  # usar el texto con contexto generado por chunk
    rerank: bool = False  # Vertex AI Ranking API
    query_rewrite: bool = False  # multi-query + HyDE
    crag: bool = False  # grader de relevancia + reintento
    verifier: bool = False  # verificación de fidelidad (Self-RAG)
    small_to_big: bool = False  # expandir al artículo padre
    ref_graph: bool = False  # sumar artículos citados por los mejores resultados (1 salto)
    agent: bool = False  # el modelo elige herramientas (reemplaza al flujo fijo)
    guardrails: bool = False  # clasificador de inyección / fuera de tema


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # GCP
    gcp_project: str = "rag-normativa-2911"
    gcp_location: str = "us-central1"  # embeddings y ranking
    llm_location: str = "global"  # los Gemini 3.x solo se sirven en el endpoint global
    gcs_bucket: str = "rag-normativa-2911-docs"

    # Modelos (Vertex AI). Precios aprox. USD por 1M tokens (entrada / salida):
    #   gemini-3.5-flash-lite  0.30 / 2.50  → respuesta final
    #   gemini-3.1-flash-lite  0.25 / 1.50  → tareas auxiliares (contexto, grader, rewrite)
    #   gemini-3.5-flash       1.50 / 9.00  → opcional, para comparar calidad
    llm_model: str = "gemini-3.5-flash-lite"
    llm_light_model: str = "gemini-3.1-flash-lite"
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    ranking_model: str = "semantic-ranker-default@latest"

    # Qdrant
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    qdrant_collection: str = "normativa"

    # Langfuse (opcional): sin claves no se envía nada
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://us.cloud.langfuse.com"

    # Retrieval
    top_k_retrieve: int = 30
    top_k_final: int = 6
    rrf_k: int = 60  # constante de la fusión RRF
    ref_graph_max: int = 10  # máximo de artículos citados que se suman

    # API pública (demo): CORS y protecciones de costo
    cors_origins: list[str] = ["http://localhost:3000"]
    rate_limit_requests: int = 20  # consultas por IP...
    rate_limit_window_s: int = 600  # ...cada 10 minutos
    daily_budget_usd: float = 1.0  # tope diario; vale porque hay una sola instancia

    # Preset por defecto elegido con el ablation (ver README): máxima seguridad para un dominio
    # legal. small_to_big no aportó (los artículos ya caben en ~1.5 chunks) y se deja apagado.
    flags: PipelineFlags = PipelineFlags(
        contextual_chunks=True, rerank=True, query_rewrite=True, crag=True, verifier=True
    )


# Presets para la API/UI: "rapido" ≈ 3 s y $0.0026/consulta; "seguro" ≈ 10 s y $0.005/consulta.
PRESETS: dict[str, PipelineFlags] = {
    "baseline": PipelineFlags(),
    "rapido": PipelineFlags(contextual_chunks=True, rerank=True),
    "agente": PipelineFlags(agent=True, verifier=True, guardrails=True),
    "seguro": PipelineFlags(
        contextual_chunks=True,
        rerank=True,
        query_rewrite=True,
        crag=True,
        verifier=True,
        guardrails=True,
    ),
}


@lru_cache
def get_settings() -> Settings:
    return Settings()
