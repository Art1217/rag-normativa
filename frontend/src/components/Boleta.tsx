"use client";

import type { Flags, PresetName, Source, StageEvent, StageName } from "@/lib/api";
import { PRESET_INFO, secs, shortLabel, soles, usd } from "@/lib/format";

export type RunState = {
  stages: Partial<Record<StageName, StageEvent>>; // último evento por etapa
  running: StageName | null;
  sources: Source[];
  costUsd?: number;
  totalMs?: number;
  flags?: Flags;
  startedAt: number; // epoch ms (para la fecha de la boleta)
  number: number; // correlativo de la consulta en la sesión
  preset: PresetName;
};

function lineText(stage: StageName, ev: StageEvent | undefined): string {
  switch (stage) {
    case "cache":
      return ev?.hit ? "Ya la tenía respondida y verificada" : "Miré si ya la había respondido";
    case "guardrails":
      return ev?.ocultos?.length
        ? `Tapé tus datos personales (${ev.ocultos.join(", ")})`
        : ev?.categoria && ev.categoria !== "ok"
          ? "Esa consulta no es de esta bodega"
          : "Revisé que la consulta sea del rubro";
    case "agent":
      return "Busqué y saqué cuentas";
    case "ref_graph":
      return `Seguí ${ev?.n ?? 0} artículos citados`;
    case "condense":
      return "Entendí el contexto de la conversación";
    case "query_rewrite":
      return `Reformulé la pregunta ×${ev?.queries?.length ?? 3}`;
    case "retrieval":
      return `Busqué en 8 normas${ev?.n ? ` · ${ev.n} art.` : ""}`;
    case "rerank":
      return "Ordené por relevancia";
    case "crag":
      return ev?.grades
        ? `Revisé ${ev.grades.length} fragmentos · ${ev.kept ? `sirven ${ev.kept}` : "ninguno sirve"}`
        : "Revisando fragmentos";
    case "generation":
      return "Redacté la respuesta con citas";
    case "verifier":
      return "Verifiqué cada afirmación";
  }
}

/** Boleta de consulta: cada técnica del pipeline es una línea, el costo es el total. */
export function Boleta({ run, expected }: { run: RunState; expected: StageName[] }) {
  const done = run.costUsd !== undefined;
  const ver = run.stages.verifier;
  const date = new Date(run.startedAt);
  const fecha = `${date.toLocaleDateString("es-PE")} ${date.toLocaleTimeString("es-PE", { hour: "2-digit", minute: "2-digit" })}`;

  return (
    <div aria-label="Boleta de consulta: qué hizo el sistema" className="drop-shadow-[0_18px_30px_rgb(29_20_51/0.14)]">
      <div aria-hidden="true" className="boleta-top" />
      <div className="bg-card px-6 py-5 font-mono text-[13.5px] text-ink">
        <div className="flex flex-col items-center gap-0.5 text-center">
          <span className="font-display text-xl">BOLETA DE CONSULTA</span>
          <span className="text-xs text-muted">
            N° 0001-{String(run.number).padStart(6, "0")} · {fecha}
          </span>
          <span className="text-xs text-muted">Modo: {PRESET_INFO[run.preset].label}</span>
        </div>
        <hr className="my-3.5 border-t-2 border-dashed border-ink" />

        <ol className="flex flex-col gap-3">
          {expected.map((stage) => {
            const ev = run.stages[stage];
            const isDone = ev?.status === "done";
            const isRunning = run.running === stage;
            return (
              <li key={stage} className={isDone || isRunning ? "" : "text-muted/60"}>
                <div className="flex justify-between gap-3">
                  <span className="flex gap-2">
                    <span aria-hidden="true" className={isDone ? "text-ok" : isRunning ? "pulse-dot text-toldo" : ""}>
                      {isDone ? "✔" : isRunning ? "●" : "○"}
                    </span>
                    <span>{lineText(stage, ev)}</span>
                  </span>
                  <span className="shrink-0">{isDone && ev?.ms !== undefined ? secs(ev.ms) : isRunning ? "…" : ""}</span>
                </div>
                {(isDone || stage === "agent") && ev && <StageDetail ev={ev} />}
              </li>
            );
          })}
        </ol>

        {done && (
          <>
            <hr className="mt-4 mb-3 border-t-2 border-dashed border-ink" />
            <Row k="Fuentes entregadas" v={String(run.sources.length)} />
            {ver?.confidence !== undefined && !Number.isNaN(ver.confidence) && (
              <Row k="Afirmaciones con respaldo" v={`${Math.round(ver.confidence * 100)}%`} />
            )}
            <Row k="Tiempo" v={secs(run.totalMs ?? 0)} />
            <hr className="my-3 border-t-2 border-ink" />
            <div className="flex items-baseline justify-between">
              <span className="font-bold">TOTAL</span>
              <span className="font-display text-[28px] text-toldo">{soles(run.costUsd ?? 0)}</span>
            </div>
            <div className="text-right text-xs text-muted">≈ {usd(run.costUsd ?? 0)}</div>
            <p className="mt-4 text-center text-xs leading-relaxed text-muted">
              Información referencial. No reemplaza la asesoría legal.
              <br />
              ¡Vuelva pronto, casero!
            </p>
          </>
        )}
      </div>
      <div aria-hidden="true" className="boleta-bottom" />
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between text-[13px]">
      <span>{k}</span>
      <span>{v}</span>
    </div>
  );
}

function StageDetail({ ev }: { ev: StageEvent }) {
  if (ev.stage === "agent" && ev.pasos) {
    return (
      <div className="mt-1 ml-5 flex flex-col gap-1 text-xs leading-relaxed text-muted">
        {ev.pasos.map((p, i) => (
          <div key={i} className="break-words">
            {i + 1}. {p.resumen}
          </div>
        ))}
      </div>
    );
  }
  if (ev.stage === "condense" && ev.question) {
    return <p className="mt-1 ml-5 text-xs text-muted">“{ev.question}”</p>;
  }
  if (ev.stage === "query_rewrite" && ev.queries) {
    return (
      <div className="mt-1 ml-5 text-xs leading-relaxed text-muted">
        {ev.queries.map((q) => (
          <div key={q}>· {q}</div>
        ))}
        {ev.hyde && (
          <details className="mt-1">
            <summary className="cursor-pointer text-ink">Artículo imaginado (HyDE)</summary>
            <p className="mt-1 italic">{ev.hyde}</p>
          </details>
        )}
      </div>
    );
  }
  if (ev.stage === "crag" && ev.grades) {
    return (
      <div className="mt-1.5 ml-5 flex flex-wrap gap-1.5 text-xs">
        {ev.grades.map((g, i) => (
          <span
            key={`${g.chunk_id}-${i}`}
            className={`rounded px-1.5 py-0.5 ${
              g.relevant ? "bg-ok-soft font-bold text-ok" : "bg-[#F4ECEF] text-[#7A5A66] line-through"
            }`}
          >
            {g.relevant ? "✔" : "✘"} {shortLabel(g.label)}
          </span>
        ))}
        {ev.retry_query && <div className="mt-1 w-full text-muted">Reintento: “{ev.retry_query}”</div>}
      </div>
    );
  }
  if (ev.stage === "verifier" && ev.unsupported && ev.unsupported.length > 0) {
    return (
      <div className="mt-1 ml-5 text-xs text-toldo-dark">
        Corregí {ev.unsupported.length} afirmación(es) sin respaldo:
        {ev.unsupported.map((u) => (
          <div key={u}>· {u}</div>
        ))}
      </div>
    );
  }
  return null;
}
