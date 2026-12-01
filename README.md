# rag-normativa

Asistente RAG sobre normativa peruana laboral y tributaria para pymes, construido para medir
—con evaluación y ablation— cuánto aporta cada técnica avanzada de RAG.

**Demo en vivo:** https://rag-normativa-255557754065.us-central1.run.app

![CI](https://github.com/Art1217/rag-normativa/actions/workflows/ci.yml/badge.svg)
![Deploy](https://github.com/Art1217/rag-normativa/actions/workflows/deploy.yml/badge.svg)

## Resultados del ablation

91 preguntas: 47 factuales, 16 multi-hop, 12 léxicas y 16 sin respuesta en el corpus. Cada
columna **agrega una técnica** a la anterior. Metodología y limitaciones en
[eval/README.md](eval/README.md).

| métrica | baseline | +ctx | +rerank | +query_rewrite | +crag | +small_to_big | full |
|---|---|---|---|---|---|---|---|
| hit@1 | **0.867** | 0.827 | **0.867** | 0.853 | 0.853 | 0.853 | **0.867** |
| hit@5 | 0.947 | 0.973 | 0.973 | 0.987 | 0.987 | 0.987 | **1.000** |
| recall@5 | 0.907 | 0.900 | 0.940 | 0.940 | 0.940 | 0.940 | **0.967** |
| MRR | 0.906 | 0.892 | 0.913 | 0.910 | 0.911 | 0.910 | **0.923** |
| correctness (1-5) | 4.72 | 4.81 | 4.86 | **4.92** | 4.78 | 4.77 | 4.83 |
| faithfulness | 0.992 | 0.989 | **0.997** | 0.991 | 0.989 | 0.996 | 0.995 |
| abstención indebida | 0.053 | 0.040 | 0.013 | 0.013 | 0.013 | 0.013 | **0.000** |
| abstención correcta (sin respuesta) | 0.875 | 0.875 | 0.875 | 0.875 | **1.000** | 0.938 | 0.938 |
| latencia p50 (s) | **2.26** | 2.53 | 3.33 | 6.37 | 8.50 | 7.17 | 10.86 |
| costo / consulta (USD) | **0.0016** | 0.0016 | 0.0026 | 0.0029 | 0.0034 | 0.0035 | 0.0049 |

**Hallazgos**
- **El baseline denso ya es fuerte** (hit@5 0.95): el chunking estructural antepone
  `norma > capítulo > artículo` a cada chunk, y eso solo ya resuelve buena parte del problema.
- **Búsqueda híbrida (BM25 + RRF) empeoró el retrieval** en este corpus: hit@1 baja de 0.87 a
  0.73 incluso con BM25 al 30%. BM25 solo acierta 48% en top-1 frente a 87% del denso. Las
  preguntas con términos exactos ("artículo 43", siglas) ya las resuelve el denso porque el
  encabezado del chunk incluye esos términos.
- **Reranking + multi-query/HyDE** llevan hit@5 a ~0.99 y reducen las abstenciones indebidas de
  5.3% a 1.3%: el artículo correcto llega más seguido al contexto del LLM.
- **Contextual retrieval** mejora hit@5 y correctness, pero baja hit@1. El contexto generado se
  parece entre chunks del mismo artículo y "aplana" el primer puesto; el reranker lo compensa.
- **CRAG (grader de relevancia)** lleva la abstención correcta al 100% en preguntas sin
  respuesta, a costa de ~0.1 de correctness: el grader a veces descarta fragmentos útiles.
- **El verificador (citas textuales por afirmación)** no revisó ninguna respuesta del set, porque
  el pipeline previo ya produce respuestas fieles. En pruebas con errores inyectados (régimen
  especial presentado como regla general, SUNAT vs. SUNAFIL) sí los detecta y corrige: funciona
  como red de seguridad por +2 s y +$0.0008 por consulta.
- **Small-to-big no aporta**: los artículos promedian ~1.5 chunks, así que el padre ≈ el hijo.
- **Ruido:** con query rewrite (temperatura 0.3) hay variación de ~0.03 entre corridas, así que
  diferencias menores no son concluyentes.

**Presets** (`app/core/config.py`):
- `rapido`: ctx + rerank. ~3 s y $0.0026 por consulta.
- `seguro` (por defecto): ctx + rerank + query rewrite + CRAG + verificador. ~10 s y $0.005 por consulta.

Costo total de construir el proyecto hasta aquí (ingesta, contextualización y todas las
evaluaciones): **≈ $5 USD**.

## Stack

- **LLMs:** Gemini en Vertex AI. `gemini-3.5-flash-lite` genera, juzga y verifica; `gemini-3.1-flash-lite` hace las tareas auxiliares (contexto por chunk, grader, query rewrite).
- **Embeddings y reranking:** `gemini-embedding-001` (768 dims, MRL) + Vertex AI Ranking API
- **Vector DB:** Qdrant Cloud, plan gratis. Named vectors `dense`, `bm25`, `dense_ctx` y `bm25_ctx`, más una colección de artículos completos.
- **Backend:** Python 3.12 (uv). El pipeline es Python explícito con feature flags; no hace falta framework de orquestación para un flujo lineal con un reintento.
- **Frontend:** Next.js 16 + TypeScript + Tailwind, exportado estático y servido por la misma API
- **Infra:** un solo servicio en Cloud Run (escala a cero), Secret Manager, Artifact Registry y deploy desde GitHub Actions con Workload Identity Federation (sin llaves JSON). Setup reproducible en `infra/setup.sh`
- **Evaluación:** golden set propio + métricas de retrieval + LLM-as-judge (correctness, faithfulness, abstención)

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
