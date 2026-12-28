# rag-normativa

Asistente que responde preguntas de pymes peruanas citando el artículo exacto de la norma, y que
dice «no encontré» cuando la respuesta no está. Construido para medir **cuánto aporta cada técnica
avanzada de RAG**, no solo para usarlas.

**Demo en vivo:** https://rag-normativa-255557754065.us-central1.run.app (la primera visita puede
tardar unos 10 s: el servicio se apaga cuando nadie lo usa)

![CI/CD](https://github.com/Art1217/rag-normativa/actions/workflows/ci.yml/badge.svg)

![Una consulta real: busca la regla, calcula el plazo, verifica la respuesta y muestra el artículo citado](docs/demo.gif)

## Cómo funciona

```mermaid
flowchart LR
  Q([Pregunta]) --> G[Guardas<br/>datos personales · inyección]
  G --> R[Reformular<br/>multi-query + HyDE]
  R --> B[(Qdrant<br/>solo textos vigentes)]
  B --> K[Reranker]
  K --> C{Grader<br/>¿sirven?}
  C -- no: 1 reintento --> R
  C -- nada sirve --> N([No encontré])
  C -- sí --> L[Respuesta con citas]
  L --> V[Verificador<br/>cita textual por afirmación]
  V --> A([Respuesta + fuentes])
```

Cada etapa se enciende con un flag, y la web muestra en vivo qué hizo cada una, cuánto tardó y
cuánto costó.

## Resultados

92 preguntas: 48 factuales, 14 que cruzan dos artículos, 11 con términos exactos, 3 sobre textos no
vigentes y 16 sin respuesta en el corpus. Cada columna **agrega una técnica** a la anterior; «web»
es la configuración que usa la demo. Método y limitaciones en [eval/README.md](eval/README.md).

| métrica | baseline | +ctx | +rerank | +query_rewrite | +crag | +small_to_big | full | **web** |
|---|---|---|---|---|---|---|---|---|
| hit@1 | 0.868 | 0.855 | **0.908** | **0.908** | 0.895 | **0.908** | 0.895 | 0.895 |
| hit@5 | 0.947 | 0.974 | 0.974 | **1.000** | 0.987 | **1.000** | 0.987 | **1.000** |
| recall@5 | 0.908 | 0.901 | 0.921 | **0.947** | 0.934 | **0.947** | **0.947** | **0.947** |
| recall@5 multi-hop | **0.929** | 0.893 | 0.857 | 0.857 | 0.857 | 0.857 | 0.857 | 0.857 |
| MRR | 0.908 | 0.909 | 0.938 | 0.947 | 0.936 | **0.949** | 0.936 | 0.942 |
| correctness (1-5) | 4.75 | 4.72 | 4.77 | **4.89** | 4.74 | 4.86 | 4.80 | 4.75 |
| faithfulness | 0.975 | 0.971 | 0.980 | **0.986** | 0.984 | 0.984 | 0.980 | 0.973 |
| abstención indebida | 0.040 | 0.026 | 0.013 | 0.013 | 0.040 | 0.026 | 0.026 | **0.000** |
| abstención correcta | 0.875 | 0.875 | 0.875 | 0.875 | **0.938** | **0.938** | **0.938** | **0.938** |
| latencia p50 (s) | 2.2 | **2.0** | 2.2 | 5.7 | 7.9 | 7.4 | 9.8 | 11.3 |
| costo / consulta (USD) | **0.0016** | **0.0016** | 0.0026 | 0.0030 | 0.0034 | 0.0036 | 0.0048 | 0.0047 |

**Hallazgos**
- **La búsqueda simple ya era fuerte** (hit@5 0.95): cortar por artículo y anteponer
  `norma > capítulo > artículo` a cada fragmento resuelve buena parte del problema.
- **Reranker + reformulación es lo que más aporta:** hit@5 llega a 1.00 y las abstenciones
  indebidas bajan de 4.0% a 1.3%.
- **En preguntas que cruzan dos artículos, las técnicas restan:** el recall@5 baja de 0.93 a
  0.86. Son 14 preguntas, así que equivale a dos artículos menos.
- **Grader y verificador compran seguridad, no nota:** suben la abstención correcta de 14 a 15 de 16 y
  corrigen afirmaciones sin sustento, a cambio de ~5 s y algo de correctness.
- **Lo que no funcionó, y quedó apagado:** la búsqueda híbrida con BM25 (hit@1 baja de 0.87 a
  0.74 aun con peso bajo), small-to-big (los artículos ya caben en ~1.5 fragmentos) y el grafo de
  referencias entre artículos (459 aristas, cero mejora en retrieval).
- **La columna «full» se midió con una versión anterior del verificador**, menos estricta que la que usa
  la web, así que ambas no son comparables entre sí.
- **Ruido:** dos corridas iguales varían ~0.03; diferencias menores no son concluyentes.

## Vigencia: el error que las métricas no veían

La fuente oficial de la Ley MYPE trae dos leyes: el TUO de 2013 y la Ley 32353, que **todavía no
rige** porque su reglamento no se ha publicado. El sistema citaba la segunda como si estuviera
vigente, con 100% de fidelidad: el verificador compara la respuesta con el texto, no con el
calendario. El propio examen daba esas respuestas por buenas.

Ahora la vigencia es un dato de cada artículo ([curation.py](backend/app/ingestion/curation.py)): 91
artículos pendientes y 20 versiones reemplazadas del Código Tributario quedan fuera de la búsqueda,
salvo que se pregunte por ellos, y entonces la respuesta avisa que no rigen. La lista se revisa a mano.

## Agente con herramientas

Hay preguntas que un RAG no puede responder solo con texto: «me notificaron el 1 de julio, ¿hasta
cuándo puedo reclamar?». En el modo **Con cuentas**, el modelo busca la regla y llama a calculadoras de
UIT, días hábiles y aritmética. Las cuentas las hace el código, con los valores oficiales de SUNAT y
los feriados nacionales; si un dato no está publicado (la UIT 2027), lo dice.

En 12 preguntas con resultado conocido acierta 12, contra 3 del flujo fijo, por $0.002 cada una. Es un
bucle de unas 100 líneas sobre el function calling de Gemini ([loop.py](backend/app/agent/loop.py)), con
tope de pasos y sin framework.

## Caché que no confunde preguntas

Reutilizar respuestas por similitud es peligroso en un tema legal: «¿prescribe si presenté la
declaración?» y «¿prescribe si **no** la presenté?» se parecen 0.978 y tienen plazos distintos. Ningún
umbral las separa de las paráfrasis reales. Por eso los embeddings solo proponen candidatas y un modelo
ligero confirma que piden lo mismo ([cache.py](backend/app/cache.py)): reconoce 16 de 16 paráfrasis y
confunde 0 de 20 pares trampa ([cache_set.jsonl](eval/cache_set.jsonl), un set propio y pequeño).

Solo se guardan respuestas verificadas, sin historial ni los datos personales que detectan las guardas.
Caducan al cambiar las normas o el código, y un 👎 las borra.

## Normas al día

Cada lunes un Cloud Run Job descarga las 8 fuentes y las compara con la copia anterior. Si algo cambió,
solo se recalculan los fragmentos afectados ([reindex.py](backend/app/ingestion/reindex.py)).

No publica a ciegas: si cambia la estructura del documento, desaparecen artículos o el texto nuevo habla
de su entrada en vigencia, el cambio queda en revisión, se sigue sirviendo la versión anterior y el job
termina con error. Publicarlo es una decisión humana: `reindex --only <norma> --aprobar`.

## Seguridad y costo

- **Guardas de entrada:** DNI, RUC, correos y celulares se ocultan antes de llegar a cualquier modelo.
  Un clasificador frena inyecciones y temas ajenos: 32 de 32 casos en
  [adversarial_set.jsonl](eval/adversarial_set.jsonl), un set pequeño y propio.
- **Trazas en Langfuse:** etapas, tiempos, costo y votos 👍/👎 por consulta, sin IP y con esos datos
  ya ocultos. Las respuestas con 👎 se descargan para revisarlas y sumarlas al examen.
- **Tope de gasto:** 20 consultas por IP cada 10 minutos y $1 al día, con una sola instancia.
- **Sin llaves en el repo:** secretos en Secret Manager y deploy con Workload Identity Federation.
- **Costo:** ~$0.005 por consulta. Construir y evaluar todo el proyecto costó ~$10.

## Decisiones

- **Sin LangChain ni LangGraph.** El flujo es lineal con un reintento y el agente es un bucle corto; en
  Python directo se leen y se prueban mejor. Convendría LangGraph con varios agentes, aprobaciones
  humanas o estado que sobreviva entre sesiones.
- **Un solo servicio en Cloud Run.** La API sirve también el frontend: una URL, sin CORS, escala a cero.
- **Evaluación propia.** Las métricas son pocas y conviene ver cómo se calculan; el juez es un LLM.
- **El deploy depende del CI**, y después de publicar corre 6 preguntas reales contra producción
  ([smoke.py](eval/smoke.py)).

## Stack

Python 3.12 (uv) · FastAPI · Gemini 3.5 y 3.1 Flash-Lite, `gemini-embedding-001` y Ranking API en
Vertex AI · Qdrant Cloud · Next.js 16, TypeScript y Tailwind · Cloud Run (servicio y job) · Cloud Scheduler · GitHub Actions

## Correrlo

```bash
cd backend && cp ../.env.example .env      # completar QDRANT_URL y QDRANT_API_KEY
uv sync
uv run python -m app.ingestion.cli parse   # PDFs en data/raw → artículos y fragmentos
uv run python -m app.ingestion.cli contextualize && uv run python -m app.ingestion.cli index
uv run python -m app.ingestion.cli curate  # vigencia y nombres (repetible, sin costo)
uv run python -m app.ingestion.cli reindex --simular  # ¿cambió alguna norma?
uv run uvicorn app.api.main:app --port 8077
```

**Como herramienta de otro asistente (MCP):** `uv run --group mcp python -m app.mcp_server` expone
`buscar_normativa`, `obtener_articulo`, `calcular_uit`, `sumar_dias_habiles` y `consultar` por stdio, para cualquier cliente MCP.

## Estructura

```
backend/   API, ingesta, retrieval, generación y servidor MCP
frontend/  interfaz web
eval/      preguntas de examen, reportes y smoke eval
data/      lista de fuentes (los PDFs viven en Cloud Storage)
infra/     setup de GCP
```

Información referencial: no reemplaza la asesoría legal.
