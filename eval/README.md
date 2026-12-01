# Evaluación

La pregunta central del proyecto: **¿cuánto aporta cada técnica avanzada de RAG?** Para
responderla, cada técnica se activa con un flag y se mide sobre el mismo golden set.

## Golden set (`golden_set.jsonl`)

91 preguntas generadas con Gemini a partir de artículos reales y revisadas a mano:

| Tipo | n | Qué mide |
|---|---|---|
| `factual` | 47 | Pregunta en lenguaje cotidiano que se responde con un artículo |
| `multi_hop` | 16 | Requiere dos artículos (típicamente ley + reglamento) |
| `lexical` | 12 | Usa términos exactos: número de artículo, nombre de la ley, siglas |
| `unanswerable` | 16 | Tema que no está en el corpus (IGV, AFP, CTS…); lo correcto es abstenerse |

Cada pregunta trae:
- **`gold_parent_ids`:** el/los artículo(s) de origen.
- **`alt_parent_ids`:** otros artículos que un juez LLM consideró que también responden la pregunta. Así no se castiga al retrieval por traer un artículo distinto pero igual de válido.

Para que el set sea creíble:
- **Preguntas sin respuesta validadas:** solo entraron si un juez confirmó que los 8 fragmentos más cercanos no las responden.
- **Revisión manual:** se descartaron preguntas "meta" (p. ej. "¿de cuántos artículos consta el reglamento?") y se corrigieron errores de codificación.
- **Generación reproducible:** usa una semilla fija (`SEED = 42`).

## Métricas

**Retrieval** (deterministas, a nivel de artículo, no de chunk):
- `hit@k`: ¿hay un artículo relevante entre los primeros k?
- `recall@k`: fracción de los artículos *gold* recuperados (clave en multi-hop).
- `mrr`, `ndcg@10`: calidad del orden.

**Generación** (LLM-as-judge):
- `correctness` (1–5): compara la respuesta con la referencia.
- `faithfulness`: fracción de afirmaciones respaldadas por los fragmentos entregados al LLM.
- `false_abstention_rate`: se abstuvo teniendo la información.
- `abstention_accuracy_unanswerable`: se abstuvo cuando correspondía.

**Operación:** latencia p50 y costo por consulta (tokens × precio de Vertex AI).

## Cómo correr

```bash
cd backend
uv run python -m app.evaluation.runner run baseline rerank --retrieval-only   # rápido, ~$0.001
uv run python -m app.evaluation.runner run baseline full                      # completo
```

Los reportes agregados quedan en `eval/reports/*.json`; el detalle por pregunta en `eval/runs/`
(no versionado).

## Limitaciones conocidas

- **Juez de la misma familia que el generador.** Juez y generador son Gemini, así que hay riesgo de sesgo de auto-preferencia. Las diferencias *entre* configuraciones son más confiables que los valores absolutos.
- **Preguntas escritas por un LLM.** Son parafraseadas a propósito, lo que favorece a la búsqueda densa. Las preguntas `lexical` compensan en parte.
- **Tamaño del set.** Con 75 preguntas con respuesta, una diferencia de ~0.03 en `hit@k` es 2–3 preguntas y puede ser ruido.
- **Variación entre corridas.** La transformación de query usa temperatura 0.3, así que configuraciones con el mismo retrieval varían ~0.03 entre corridas.
