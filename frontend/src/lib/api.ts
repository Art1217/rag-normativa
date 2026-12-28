// Cliente de la API del backend (FastAPI en Cloud Run).

// En producción el frontend lo sirve la misma API (mismo dominio) → rutas relativas.
// En desarrollo, `next dev` corre aparte y apunta a la API local.
export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8077" : "");

export type PresetName = "rapido" | "seguro" | "agente" | "baseline";

export type Flags = {
  hybrid_search: boolean;
  sparse_weight: number;
  contextual_chunks: boolean;
  rerank: boolean;
  query_rewrite: boolean;
  crag: boolean;
  verifier: boolean;
  small_to_big: boolean;
  ref_graph: boolean;
  guardrails: boolean;
  agent: boolean;
};

export type StageName =
  | "cache"
  | "guardrails"
  | "agent"
  | "condense"
  | "query_rewrite"
  | "retrieval"
  | "rerank"
  | "ref_graph"
  | "crag"
  | "generation"
  | "verifier";

export type Source = {
  n: number;
  chunk_id: string;
  parent_id: string;
  doc_id: string;
  doc_title: string;
  norma: string;
  label: string;
  title: string;
  path: string[];
  page_start: number;
  page_end: number;
  context: string;
  text: string;
  score: number;
  estado: "vigente" | "pendiente" | "reemplazado";
  nota_vigencia: string;
};

export type Grade = { chunk_id: string; label: string; relevant: boolean };

export type StageEvent = {
  type: "stage";
  stage: StageName;
  status: "start" | "done";
  ms?: number;
  // detalles opcionales según la etapa
  question?: string;
  queries?: string[];
  hyde?: string;
  n?: number;
  mode?: string;
  grades?: Grade[];
  kept?: number;
  retry_query?: string | null;
  confidence?: number;
  unsupported?: string[];
  revised?: boolean;
  categoria?: "ok" | "inyeccion" | "fuera_de_tema";
  ocultos?: string[];
  added?: string[];
  hit?: boolean;
  metodo?: "identica" | "equivalente" | "";
  pasos?: { tool: string; resumen: string; ms: number }[];
};

export type ChatEvent =
  | StageEvent
  | { type: "sources"; sources: Source[] }
  | { type: "token"; text: string }
  | { type: "answer"; answer: string; revised: boolean; confidence?: number | null; blocked?: boolean; cached?: boolean }
  | { type: "done"; cost_usd: number; total_ms: number; flags: Flags; trace_id?: string | null }
  | { type: "error"; message: string };

export type HistoryMessage = { role: "user" | "assistant"; content: string };

/** POST /api/chat y parseo de Server-Sent Events (EventSource no admite POST). */
export async function streamChat(
  body: { question: string; preset: PresetName; history: HistoryMessage[] },
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_URL}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    let detail = `Error ${res.status}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* respuesta sin JSON */
    }
    throw new Error(detail);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const line = raw.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)) as ChatEvent);
    }
  }
}

export async function sendVote(traceId: string, util: boolean): Promise<void> {
  const res = await fetch(`${API_URL}/api/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ trace_id: traceId, util }),
  });
  if (!res.ok) throw new Error("No se pudo guardar el voto");
}

export type Article = {
  article_id: string;
  doc_title: string;
  norma: string;
  label: string;
  title: string;
  path: string[];
  text: string;
  page_start: number;
  page_end: number;
};

export async function getArticle(id: string): Promise<Article> {
  const res = await fetch(`${API_URL}/api/articles/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error("No se pudo cargar el artículo");
  return res.json();
}

export type Report = Record<string, number | null | Record<string, unknown>>;

export async function getReports(): Promise<{ order: string[]; reports: Record<string, Report> }> {
  const res = await fetch(`${API_URL}/api/eval/reports`);
  if (!res.ok) throw new Error("No se pudieron cargar los reportes");
  return res.json();
}
