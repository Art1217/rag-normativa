"use client";

import { useEffect, useState } from "react";
import { getReports, type Report } from "@/lib/api";
import { USD_PEN } from "@/lib/format";

type Metric = {
  key: string;
  label: string;
  better: "higher" | "lower";
  fmt: (v: number) => string;
};

const pct = (v: number) => `${(v * 100).toFixed(1)}%`;
const pen = (v: number) => `S/ ${(v * USD_PEN).toFixed(3)}`;

const METRICS: Metric[] = [
  { key: "hit@5", label: "Artículo correcto en top-5", better: "higher", fmt: pct },
  { key: "correctness", label: "Correctitud (juez 1–5)", better: "higher", fmt: (v) => v.toFixed(2) },
  { key: "faithfulness", label: "Fidelidad a las fuentes", better: "higher", fmt: pct },
  { key: "abstention_accuracy_unanswerable", label: "Dice «no encontré» cuando toca", better: "higher", fmt: pct },
  { key: "false_abstention_rate", label: "Se rinde sin necesidad", better: "lower", fmt: pct },
  { key: "latency_p50_s", label: "Tiempo", better: "lower", fmt: (v) => `${v.toFixed(1)} s` },
  { key: "cost_per_query_usd", label: "Costo por consulta", better: "lower", fmt: pen },
];

const NAMES: Record<string, string> = {
  baseline: "Básico (búsqueda simple)",
  "+ctx": "+ Contexto por artículo",
  "+rerank": "+ Reordenar (reranker)",
  "+query_rewrite": "+ Reformular pregunta",
  "+crag": "+ Revisor (CRAG)",
  "+small_to_big": "+ Artículo completo",
  full: "+ Verificador (todo)",
  seguro: "Lo que usa la web",
};

const NOTAS = [
  {
    bg: "bg-postit",
    ink: "text-[#3B2A00]",
    rot: "-rotate-[1.2deg]",
    t: "Lo básico ya era bueno",
    d: "Cortar por artículo y ponerle «norma › capítulo › artículo» a cada pedazo ya acierta el 95%.",
  },
  {
    bg: "bg-[#FFD0E4]",
    ink: "text-[#4A0F2B]",
    rot: "rotate-1",
    t: "La búsqueda por palabras restó",
    d: "Mezclar BM25 bajó el acierto en primer lugar de 87% a 74%. Medir antes de copiar «buenas prácticas».",
  },
  {
    bg: "bg-[#CDEFDD]",
    ink: "text-[#0B3A27]",
    rot: "-rotate-[0.6deg]",
    t: "Reordenar y reformular, las estrellas",
    d: "El artículo correcto llega casi siempre, y el «no encontré» por error baja de 4.0% a 1.3%.",
  },
  {
    bg: "bg-[#CFEFF7]",
    ink: "text-[#0B3A47]",
    rot: "rotate-[1.4deg]",
    t: "El revisor da seguridad, no nota",
    d: "Con CRAG dice «no lo encontré» en 15 de las 16 preguntas sin respuesta (antes, 14), a cambio de más tiempo.",
  },
];

export function EvalDashboard() {
  const [data, setData] = useState<{ order: string[]; reports: Record<string, Report> } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState<Metric>(METRICS[0]);

  useEffect(() => {
    getReports()
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, []);

  const num = (cfg: string, key: string) => {
    const v = data?.reports[cfg]?.[key];
    return typeof v === "number" ? v : null;
  };
  const best = (m: Metric) => {
    const vals = (data?.order ?? []).map((c) => num(c, m.key)).filter((v): v is number => v !== null);
    if (!vals.length) return null;
    return m.better === "higher" ? Math.max(...vals) : Math.min(...vals);
  };
  const totalCost = data
    ? Object.values(data.reports).reduce((s, r) => s + (typeof r.cost_usd === "number" ? r.cost_usd : 0), 0)
    : 0;

  return (
    <div className="cuaderno flex-1">
      <div className="mx-auto flex max-w-7xl flex-col gap-8 px-4 py-10 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-5">
          <div className="flex max-w-[720px] flex-col gap-2">
            <span className="text-[13px] font-bold tracking-[0.15em] text-toldo uppercase">El cuaderno de cuentas</span>
            <h1 className="font-display text-4xl leading-none sm:text-[54px]">¿CUÁNTO SUMA CADA TÉCNICA?</h1>
            <p className="text-lg leading-relaxed text-ink-2">
              92 preguntas de examen: 48 del día a día, 14 que cruzan dos artículos, 11 con términos
              exactos, 3 sobre textos no vigentes y 16 que <strong className="text-ink">no</strong> tienen respuesta en las normas.
              Cada fila suma una técnica a la anterior; la última es la que usa esta web.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Stat value="92" label="preguntas" />
            <Stat value="8" label="configuraciones" />
            <Stat value={`S/ ${(totalCost * USD_PEN).toFixed(2)}`} label="costo de evaluar todo" highlight />
          </div>
        </div>

        {error && <p className="rounded-xl bg-toldo-soft p-3 text-toldo-dark">No pude abrir el cuaderno: {error}</p>}
        {!data && !error && <p className="text-muted">Abriendo el cuaderno…</p>}

        {data && (
          <>
            <div role="tablist" aria-label="Métrica" className="flex flex-wrap gap-2">
              {METRICS.map((m) => {
                const on = metric.key === m.key;
                return (
                  <button
                    key={m.key}
                    type="button"
                    role="tab"
                    aria-selected={on}
                    onClick={() => setMetric(m)}
                    className={`min-h-11 rounded-full border-2 border-ink px-4 text-sm transition-colors ${
                      on ? "bg-ink font-bold text-paper" : "bg-card font-semibold hover:bg-paper"
                    }`}
                  >
                    {m.label}
                  </button>
                );
              })}
            </div>

            <Bars order={data.order} metric={metric} value={num} />

            <div className="overflow-x-auto rounded-2xl border-2 border-ink bg-card">
              <table className="w-full min-w-[900px] border-collapse text-[15px]">
                <thead>
                  <tr className="bg-ink text-right text-paper">
                    <th scope="col" className="px-4 py-3 text-left font-bold">Configuración</th>
                    {METRICS.map((m) => (
                      <th key={m.key} scope="col" className="px-4 py-3 font-bold">{m.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="text-right font-mono">
                  {data.order.map((cfg) => {
                    const last = cfg === "seguro";
                    return (
                      <tr key={cfg} className={`border-b border-dashed border-line last:border-0 ${last ? "bg-toldo-soft" : ""}`}>
                        <th scope="row" className={`px-4 py-3 text-left font-sans font-bold ${last ? "text-toldo-dark" : ""}`}>
                          {NAMES[cfg] ?? cfg}
                        </th>
                        {METRICS.map((m) => {
                          const v = num(cfg, m.key);
                          const isBest = v !== null && v === best(m);
                          return (
                            <td key={m.key} className={`px-4 py-3 ${isBest ? "font-bold text-ok" : ""}`}>
                              {v === null ? "–" : m.fmt(v)}
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <ul className="grid grid-cols-1 gap-6 pt-2 sm:grid-cols-2 lg:grid-cols-4">
              {NOTAS.map((n) => (
                <li key={n.t} className={`cinta relative ${n.bg} ${n.rot} px-5 pt-6 pb-5 shadow-[0_10px_20px_rgb(29_20_51/0.14)]`}>
                  <h2 className="mb-2 text-lg font-extrabold">{n.t}</h2>
                  <p className={`text-[15px] leading-relaxed ${n.ink}`}>{n.d}</p>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

function Stat({ value, label, highlight = false }: { value: string; label: string; highlight?: boolean }) {
  return (
    <div className={`rounded-xl border-2 border-ink px-4 py-3 text-center ${highlight ? "bg-letrero shadow-hard-sm" : "bg-card"}`}>
      <div className="font-display text-[26px]">{value}</div>
      <div className="text-[13px] text-ink-2">{label}</div>
    </div>
  );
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
  // Eje recortado y avisado: las diferencias son de pocos puntos; desde 0 serían invisibles.
  const pad = Math.max((hi - lowest) * 0.6, hi * 0.02);
  const lo = Math.max(0, lowest - pad);
  const bestVal = metric.better === "higher" ? hi : lowest;
  const width = (v: number) => (hi === lo ? 100 : 8 + ((v - lo) / (hi - lo)) * 92);

  return (
    <section
      aria-label={`${metric.label} por configuración`}
      className="flex flex-col gap-3.5 rounded-[18px] border-[3px] border-ink bg-card p-5 shadow-hard sm:p-7"
    >
      <p className="text-[13px] text-muted">
        {metric.better === "higher" ? "Más alto es mejor" : "Más bajo es mejor"}
        {lo > 0 && ` · eje desde ${metric.fmt(lo)}`}
      </p>
      {order.map((cfg, i) => {
        const isBest = vals[i] === bestVal;
        return (
          <div key={cfg} className="grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 sm:grid-cols-[230px_1fr_90px] sm:gap-4">
            <span className={`truncate text-sm font-bold sm:text-base ${isBest ? "text-toldo" : ""}`}>{NAMES[cfg] ?? cfg}</span>
            <div className="order-last col-span-2 h-4 rounded-md bg-[#F3EBDA] sm:order-none sm:col-span-1 sm:h-6">
              <div
                className={`h-full rounded-md transition-[width] duration-500 ${isBest ? "bg-toldo" : "bg-ink"}`}
                style={{ width: `${width(vals[i])}%` }}
              />
            </div>
            <span className={`text-right font-mono text-sm ${isBest ? "font-bold text-toldo" : ""}`}>
              {metric.fmt(vals[i])}
            </span>
          </div>
        );
      })}
    </section>
  );
}
