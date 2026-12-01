"use client";

import { useEffect, useState } from "react";
import { getReports, type Report } from "@/lib/api";

type Metric = {
  key: string;
  label: string;
  better: "higher" | "lower";
  fmt: (v: number) => string;
  max?: number;
};

const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

const QUALITY: Metric[] = [
  { key: "hit@5", label: "Artículo correcto en top-5", better: "higher", fmt: pct, max: 1 },
  { key: "mrr", label: "MRR (posición del 1.º correcto)", better: "higher", fmt: (v) => v.toFixed(3), max: 1 },
  { key: "correctness", label: "Correctitud (juez 1–5)", better: "higher", fmt: (v) => v.toFixed(2), max: 5 },
  { key: "faithfulness", label: "Fidelidad a las fuentes", better: "higher", fmt: pct, max: 1 },
  { key: "abstention_accuracy_unanswerable", label: "Dice “no encontré” cuando corresponde", better: "higher", fmt: pct, max: 1 },
  { key: "false_abstention_rate", label: "Se abstiene sin necesidad", better: "lower", fmt: pct, max: 0.1 },
];
const OPS: Metric[] = [
  { key: "latency_p50_s", label: "Latencia p50", better: "lower", fmt: (v) => `${v.toFixed(1)} s` },
  { key: "cost_per_query_usd", label: "Costo por consulta", better: "lower", fmt: (v) => `$${v.toFixed(4)}` },
];

const NAMES: Record<string, string> = {
  baseline: "Baseline (denso)",
  "+ctx": "+ Contextual retrieval",
  "+rerank": "+ Reranking",
  "+query_rewrite": "+ Multi-query / HyDE",
  "+crag": "+ CRAG (grader)",
  "+small_to_big": "+ Small-to-big",
  full: "+ Verificador (todo)",
};

export function EvalDashboard() {
  const [data, setData] = useState<{ order: string[]; reports: Record<string, Report> } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState<Metric>(QUALITY[0]);

  useEffect(() => {
    getReports()
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, []);

  const num = (cfg: string, key: string) => {
    const v = data?.reports[cfg]?.[key];
    return typeof v === "number" ? v : null;
  };

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-8">
      <h1 className="text-2xl font-semibold tracking-tight">¿Cuánto aporta cada técnica?</h1>
      <p className="mt-2 max-w-3xl text-muted">
        Ablation sobre un golden set de 91 preguntas (47 factuales, 16 multi-hop, 12 con términos
        exactos y 16 sin respuesta en el corpus). Cada fila agrega <strong>una</strong> técnica a la
        anterior. Calidad medida con métricas de retrieval y un juez LLM; costo real en Vertex AI.
      </p>

      {error && <p className="mt-6 text-bad">{error}</p>}
      {!data && !error && <p className="mt-6 text-muted">Cargando resultados…</p>}

      {data && (
        <>
          <div className="mt-8 flex flex-wrap gap-2">
            {[...QUALITY, ...OPS].map((m) => (
              <button
                key={m.key}
                onClick={() => setMetric(m)}
                className={`rounded-full px-3 py-1 text-sm ${
                  metric.key === m.key ? "bg-accent text-white" : "border border-line text-muted hover:text-ink"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
          <Bars order={data.order} metric={metric} value={num} />

          <div className="mt-10 overflow-x-auto rounded-xl border border-line bg-surface">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs text-muted">
                  <th className="p-3 font-medium">Configuración</th>
                  {[...QUALITY, ...OPS].map((m) => (
                    <th key={m.key} className="p-3 text-right font-medium">
                      {m.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.order.map((cfg) => (
                  <tr key={cfg} className="border-b border-line last:border-0">
                    <td className="p-3 font-medium">{NAMES[cfg] ?? cfg}</td>
                    {[...QUALITY, ...OPS].map((m) => {
                      const v = num(cfg, m.key);
                      const best = bestValue(data.order, m, num);
                      return (
                        <td
                          key={m.key}
                          className={`p-3 text-right font-mono ${v !== null && v === best ? "font-semibold text-ok" : ""}`}
                        >
                          {v === null ? "–" : m.fmt(v)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-10 grid gap-4 md:grid-cols-2">
            <Finding title="El baseline ya era fuerte">
              El chunking estructural (norma › capítulo › artículo en cada fragmento) deja el artículo
              correcto en el top-5 el 95% de las veces antes de cualquier técnica avanzada.
            </Finding>
            <Finding title="Búsqueda híbrida: peor en este corpus">
              BM25 solo acierta el 48% en primer lugar frente al 87% de los embeddings. Combinarlos
              (incluso con BM25 al 30%) bajó el hit@1 de 0.87 a 0.73. Medir antes de adoptar.
            </Finding>
            <Finding title="Reranking + multi-query: las estrellas">
              Llevan el artículo correcto al contexto del modelo casi siempre (hit@5 ≈ 0.99) y bajan
              las abstenciones innecesarias de 5.3% a 1.3%.
            </Finding>
            <Finding title="CRAG y verificador: seguridad">
              El grader hace que el sistema diga “no encontré” en el 100% de las preguntas sin
              respuesta. El verificador exige una cita textual por afirmación y corrige lo no
              respaldado; en este set funcionó como red de seguridad.
            </Finding>
          </div>
        </>
      )}
    </div>
  );
}

function bestValue(order: string[], m: Metric, num: (c: string, k: string) => number | null) {
  const vals = order.map((c) => num(c, m.key)).filter((v): v is number => v !== null);
  if (!vals.length) return null;
  return m.better === "higher" ? Math.max(...vals) : Math.min(...vals);
}

function Bars({
  order,
  metric,
  value,
}: {
  order: string[];
  metric: Metric;
  value: (c: string, k: string) => number | null;
}) {
  const vals = order.map((c) => value(c, metric.key) ?? 0);
  const hi = Math.max(...vals);
  const lowest = Math.min(...vals);
  // Eje recortado: las diferencias entre técnicas son de pocos puntos; desde 0 serían invisibles.
  const pad = Math.max((hi - lowest) * 0.6, hi * 0.02);
  const lo = Math.max(0, lowest - pad);
  const clipped = lo > 0;
  const best = metric.better === "higher" ? hi : lowest;
  const width = (v: number) => (hi === lo ? 100 : 8 + ((v - lo) / (hi - lo)) * 92);
  return (
    <div className="mt-4 space-y-2 rounded-xl border border-line bg-surface p-4">
      <p className="mb-2 text-xs text-muted">
        {metric.label} · {metric.better === "higher" ? "más alto es mejor" : "más bajo es mejor"}
        {clipped && ` · eje desde ${metric.fmt(lo)}`}
      </p>
      {order.map((cfg, i) => (
        <div key={cfg} className="grid grid-cols-[150px_1fr_80px] items-center gap-3 text-sm sm:grid-cols-[200px_1fr_90px]">
          <span className="truncate">{NAMES[cfg] ?? cfg}</span>
          <div className="h-5 rounded bg-surface-2">
            <div
              className={`h-5 rounded ${vals[i] === best ? "bg-accent" : "bg-muted/40"}`}
              style={{ width: `${width(vals[i])}%` }}
            />
          </div>
          <span className="text-right font-mono text-xs">{metric.fmt(vals[i])}</span>
        </div>
      ))}
    </div>
  );
}

function Finding({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <h3 className="font-medium">{title}</h3>
      <p className="mt-1 text-sm text-muted">{children}</p>
    </div>
  );
}
