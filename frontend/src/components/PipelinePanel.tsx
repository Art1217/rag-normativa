"use client";

import type { Flags, Source, StageEvent, StageName } from "@/lib/api";

export type RunState = {
  stages: Partial<Record<StageName, StageEvent>>; // último evento por etapa
  running: StageName | null;
  sources: Source[];
  costUsd?: number;
  totalMs?: number;
  flags?: Flags;
};

const STAGES: { key: StageName; label: string; flag?: keyof Flags; always?: boolean }[] = [
  { key: "condense", label: "Contexto de la conversación" },
  { key: "query_rewrite", label: "Reformular pregunta (multi-query + HyDE)", flag: "query_rewrite" },
  { key: "retrieval", label: "Búsqueda en 8 normas", always: true },
  { key: "rerank", label: "Reranking (Vertex AI Ranking)", flag: "rerank" },
  { key: "crag", label: "Grader de relevancia (CRAG)", flag: "crag" },
  { key: "generation", label: "Respuesta con citas", always: true },
  { key: "verifier", label: "Verificación de afirmaciones", flag: "verifier" },
];

export function expectedStages(flags: Flags | undefined, hasHistory: boolean): StageName[] {
  return STAGES.filter((s) => {
    if (s.key === "condense") return hasHistory;
    if (s.always) return true;
    return flags ? Boolean(flags[s.flag!]) : false;
  }).map((s) => s.key);
}

export function PipelinePanel({
  run,
  expected,
  onCite,
}: {
  run: RunState | null;
  expected: StageName[];
  onCite: (n: number) => void;
}) {
  if (!run) {
    return (
      <div className="rounded-xl border border-dashed border-line p-5 text-sm text-muted">
        Aquí verás, paso a paso, qué hace cada técnica del pipeline con tu pregunta: reformulaciones,
        artículos recuperados, qué fragmentos descartó el grader y qué revisó el verificador.
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <ol className="space-y-2">
        {STAGES.filter((s) => expected.includes(s.key)).map((s) => {
          const ev = run.stages[s.key];
          const status = ev?.status === "done" ? "done" : run.running === s.key ? "running" : "pending";
          return (
            <li key={s.key} className="rounded-lg border border-line bg-surface p-3">
              <div className="flex items-center justify-between gap-2 text-sm">
                <div className="flex items-center gap-2">
                  <StatusDot status={status} />
                  <span className={status === "pending" ? "text-muted" : "font-medium"}>{s.label}</span>
                </div>
                {ev?.ms !== undefined && (
                  <span className="font-mono text-xs text-muted">{(ev.ms / 1000).toFixed(1)} s</span>
                )}
              </div>
              {ev?.status === "done" && <StageDetail ev={ev} />}
            </li>
          );
        })}
      </ol>

      {run.sources.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">
            Fuentes entregadas al modelo
          </h3>
          <ul className="space-y-1.5">
            {run.sources.map((src) => (
              <li key={src.chunk_id}>
                <button
                  onClick={() => onCite(src.n)}
                  className="flex w-full items-start gap-2 rounded-lg border border-line bg-surface p-2 text-left text-sm hover:border-accent"
                >
                  <span className="mt-0.5 grid h-5 min-w-5 place-items-center rounded bg-accent-soft text-[11px] font-semibold text-accent">
                    {src.n}
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-medium">
                      {src.label}
                      {src.title ? `. ${src.title}` : ""}
                    </span>
                    <span className="block truncate text-xs text-muted">{src.norma}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {run.costUsd !== undefined && (
        <div className="grid grid-cols-2 gap-2 text-sm">
          <Metric label="Tiempo total" value={`${((run.totalMs ?? 0) / 1000).toFixed(1)} s`} />
          <Metric label="Costo de la consulta" value={`$${run.costUsd.toFixed(4)}`} />
        </div>
      )}
    </div>
  );
}

function StageDetail({ ev }: { ev: StageEvent }) {
  switch (ev.stage) {
    case "condense":
      return <Detail>Pregunta autónoma: “{ev.question}”</Detail>;
    case "query_rewrite":
      return (
        <Detail>
          <ul className="list-disc space-y-0.5 pl-4">
            {ev.queries?.map((q) => <li key={q}>{q}</li>)}
          </ul>
          {ev.hyde && (
            <details className="mt-1">
              <summary className="cursor-pointer">Pasaje hipotético (HyDE)</summary>
              <p className="mt-1 italic">{ev.hyde}</p>
            </details>
          )}
        </Detail>
      );
    case "retrieval":
      return (
        <Detail>
          {ev.n} candidatos · búsqueda {ev.mode}
        </Detail>
      );
    case "crag":
      return (
        <Detail>
          <div className="flex flex-wrap gap-1">
            {ev.grades?.map((g) => (
              <span
                key={g.chunk_id}
                className={`rounded px-1.5 py-0.5 ${g.relevant ? "bg-ok-soft text-ok" : "bg-bad-soft text-bad line-through"}`}
              >
                {g.label}
              </span>
            ))}
          </div>
          <p className="mt-1">
            {ev.kept} fragmento(s) relevantes
            {ev.retry_query ? ` · reintento con: “${ev.retry_query}”` : ""}
          </p>
        </Detail>
      );
    case "verifier":
      return (
        <Detail>
          Confianza:{" "}
          <strong>{ev.confidence !== undefined ? `${Math.round(ev.confidence * 100)}%` : "–"}</strong>
          {ev.revised && " · respuesta corregida"}
          {ev.unsupported && ev.unsupported.length > 0 && (
            <ul className="mt-1 list-disc pl-4 text-bad">
              {ev.unsupported.map((u) => <li key={u}>{u}</li>)}
            </ul>
          )}
        </Detail>
      );
    default:
      return null;
  }
}

function Detail({ children }: { children: React.ReactNode }) {
  return <div className="mt-2 pl-5 text-xs text-muted">{children}</div>;
}

function StatusDot({ status }: { status: "done" | "running" | "pending" }) {
  const cls =
    status === "done" ? "bg-ok" : status === "running" ? "bg-accent pulse-dot" : "bg-line";
  return <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${cls}`} />;
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-2">
      <div className="text-xs text-muted">{label}</div>
      <div className="font-mono font-medium">{value}</div>
    </div>
  );
}
