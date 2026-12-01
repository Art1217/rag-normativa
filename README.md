# rag-normativa

Asistente RAG sobre normativa peruana laboral y tributaria para pymes, construido para medir
—con evaluación y ablation— cuánto aporta cada técnica avanzada de RAG.

> 🚧 En construcción. Este README se completará con arquitectura, resultados del ablation y costos.

## Stack

- **LLM y embeddings:** Gemini en Vertex AI (`gemini-2.5-flash`, `gemini-embedding-001`) + Vertex AI Ranking API
- **Vector DB:** Qdrant Cloud (búsqueda híbrida densa + BM25)
- **Backend:** FastAPI + LangGraph en Cloud Run
- **Frontend:** Next.js + TypeScript
- **Evaluación:** golden set + métricas de retrieval + RAGAS

## Técnicas (cada una activable por flag)

| Técnica | Flag |
|---|---|
| Búsqueda híbrida (dense + BM25, RRF) | `hybrid_search` |
| Contextual retrieval (contexto generado por chunk) | `contextual_chunks` |
| Reranking | `rerank` |
| Multi-query + HyDE | `query_rewrite` |
| Corrective RAG (grader de relevancia) | `crag` |
| Verificación de fidelidad | `verifier` |
| Small-to-big (chunk → artículo padre) | `small_to_big` |

## Estructura

```
backend/   API, ingesta, retrieval y generación (Python 3.12, uv)
frontend/  UI en Next.js + TypeScript
eval/      golden set, scripts de evaluación y reportes
data/      definición de fuentes (los documentos viven en GCS)
infra/     setup de GCP
```
