"use client";

import { useEffect, useRef, useState } from "react";
import {
  API_URL,
  streamChat,
  type ChatEvent,
  type Flags,
  type HistoryMessage,
  type PresetName,
  type Source,
  type StageName,
} from "@/lib/api";
import { AnswerText } from "./AnswerText";
import { PipelinePanel, expectedStages, type RunState } from "./PipelinePanel";
import { SourceDrawer } from "./SourceDrawer";

type Msg =
  | { role: "user"; content: string }
  | {
      role: "assistant";
      content: string;
      run: RunState;
      expected: StageName[];
      confidence?: number | null;
      revised?: boolean;
      error?: string;
      pending: boolean;
    };

const PRESETS: { key: PresetName; label: string; hint: string }[] = [
  { key: "seguro", label: "Seguro", hint: "Todas las técnicas · ~10 s" },
  { key: "rapido", label: "Rápido", hint: "Contexto + reranking · ~3 s" },
  { key: "baseline", label: "Baseline", hint: "Búsqueda densa simple · ~2 s" },
];

const FALLBACK_FLAGS: Record<PresetName, Flags> = {
  baseline: flags({}),
  rapido: flags({ contextual_chunks: true, rerank: true }),
  seguro: flags({
    contextual_chunks: true,
    rerank: true,
    query_rewrite: true,
    crag: true,
    verifier: true,
  }),
};

const EXAMPLES = [
  "¿Puedo teletrabajar desde otro país?",
  "¿En cuánto tiempo prescribe una deuda tributaria?",
  "¿Cuándo es obligatorio tener un comité de seguridad y salud en el trabajo?",
  "Si SUNAFIL encuentra una falta leve en mi microempresa, ¿me multan de frente?",
  "¿Qué porcentaje del sueldo se aporta a la AFP?",
];

function flags(on: Partial<Flags>): Flags {
  return {
    hybrid_search: false,
    sparse_weight: 1,
    contextual_chunks: false,
    rerank: false,
    query_rewrite: false,
    crag: false,
    verifier: false,
    small_to_big: false,
    ...on,
  };
}

export function Chat() {
  const [preset, setPreset] = useState<PresetName>("seguro");
  const [presetFlags, setPresetFlags] = useState<Record<PresetName, Flags>>(FALLBACK_FLAGS);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [drawer, setDrawer] = useState<Source | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const busy = messages.some((m) => m.role === "assistant" && m.pending);

  useEffect(() => {
    fetch(`${API_URL}/api/presets`)
      .then((r) => r.json())
      .then((p) => setPresetFlags((prev) => ({ ...prev, ...p })))
      .catch(() => {});
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const updateLast = (fn: (m: Extract<Msg, { role: "assistant" }>) => void) =>
    setMessages((prev) => {
      const next = [...prev];
      const last = next[next.length - 1];
      if (last?.role !== "assistant") return prev;
      const copy = { ...last, run: { ...last.run, stages: { ...last.run.stages } } };
      fn(copy);
      next[next.length - 1] = copy;
      return next;
    });

  function onEvent(ev: ChatEvent) {
    updateLast((m) => {
      switch (ev.type) {
        case "stage":
          m.run.stages[ev.stage] = ev;
          m.run.running = ev.status === "start" ? ev.stage : null;
          break;
        case "sources":
          m.run.sources = ev.sources;
          break;
        case "token":
          m.content += ev.text;
          break;
        case "answer":
          m.content = ev.answer;
          m.revised = ev.revised;
          m.confidence = ev.confidence;
          break;
        case "done":
          m.run.costUsd = ev.cost_usd;
          m.run.totalMs = ev.total_ms;
          m.run.flags = ev.flags;
          m.pending = false;
          break;
        case "error":
          m.error = ev.message;
          m.pending = false;
          break;
      }
    });
  }

  async function ask(question: string) {
    const q = question.trim();
    if (q.length < 3 || busy) return;
    const history: HistoryMessage[] = messages
      .filter((m) => !(m.role === "assistant" && m.error))
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content }));
    const expected = expectedStages(presetFlags[preset], history.length > 0);
    setSelected(messages.length + 1);
    setMessages((prev) => [
      ...prev,
      { role: "user", content: q },
      {
        role: "assistant",
        content: "",
        run: { stages: {}, running: null, sources: [] },
        expected,
        pending: true,
      },
    ]);
    setInput("");
    abortRef.current = new AbortController();
    try {
      await streamChat({ question: q, preset, history }, onEvent, abortRef.current.signal);
    } catch (e) {
      updateLast((m) => {
        m.error = e instanceof Error ? e.message : "Error de conexión";
        m.pending = false;
      });
    }
  }

  const sel = selected !== null ? messages[selected] : undefined;
  const selAssistant = sel?.role === "assistant" ? sel : undefined;
  const openCite = (msg: Extract<Msg, { role: "assistant" }>) => (n: number) => {
    const src = msg.run.sources.find((s) => s.n === n);
    if (src) setDrawer(src);
  };

  return (
    <div className="mx-auto grid w-full max-w-7xl flex-1 gap-6 px-4 py-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      {/* --- Columna del chat --- */}
      <section className="flex min-h-[70vh] flex-col">
        {messages.length === 0 ? (
          <Intro onAsk={ask} />
        ) : (
          <div className="flex-1 space-y-5 pb-4">
            {messages.map((m, i) =>
              m.role === "user" ? (
                <div key={i} className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-ink px-4 py-2.5 text-bg">
                    {m.content}
                  </div>
                </div>
              ) : (
                <div
                  key={i}
                  onClick={() => setSelected(i)}
                  className={`cursor-pointer rounded-2xl border bg-surface p-4 transition-colors ${
                    selected === i ? "border-accent/60" : "border-line hover:border-muted"
                  }`}
                >
                  {m.error ? (
                    <p className="text-bad">⚠ {m.error}</p>
                  ) : m.content ? (
                    <AnswerText text={m.content} onCite={openCite(m)} maxCite={m.run.sources.length} />
                  ) : (
                    <Thinking run={m.run} />
                  )}
                  {!m.pending && !m.error && (
                    <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
                      {m.confidence != null && !Number.isNaN(m.confidence) && (
                        <span
                          className={`rounded-full px-2 py-0.5 ${
                            m.confidence >= 0.99 ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"
                          }`}
                        >
                          Verificado · {Math.round(m.confidence * 100)}% de afirmaciones con respaldo
                        </span>
                      )}
                      {m.revised && (
                        <span className="rounded-full bg-warn-soft px-2 py-0.5 text-warn">
                          Corregida por el verificador
                        </span>
                      )}
                      <span>
                        {m.run.sources.length} fuente(s) · {((m.run.totalMs ?? 0) / 1000).toFixed(1)} s
                      </span>
                    </div>
                  )}
                </div>
              ),
            )}
            <div ref={bottomRef} />
          </div>
        )}

        {/* --- Entrada --- */}
        <div className="sticky bottom-0 bg-bg pb-2 pt-3">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              ask(input);
            }}
            className="rounded-2xl border border-line bg-surface p-2 shadow-sm focus-within:border-accent"
          >
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  ask(input);
                }
              }}
              rows={2}
              maxLength={1000}
              placeholder="Pregunta sobre normativa laboral o tributaria…"
              className="w-full resize-none bg-transparent px-2 py-1 outline-none placeholder:text-muted"
            />
            <div className="flex flex-wrap items-center justify-between gap-2 px-1">
              <div className="flex gap-1" role="radiogroup" aria-label="Preset de técnicas">
                {PRESETS.map((p) => (
                  <button
                    key={p.key}
                    type="button"
                    role="radio"
                    aria-checked={preset === p.key}
                    title={p.hint}
                    onClick={() => setPreset(p.key)}
                    className={`rounded-full px-3 py-1 text-xs transition-colors ${
                      preset === p.key
                        ? "bg-accent text-white"
                        : "border border-line text-muted hover:text-ink"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <button
                type="submit"
                disabled={busy || input.trim().length < 3}
                className="rounded-lg bg-ink px-4 py-1.5 text-sm font-medium text-bg disabled:opacity-40"
              >
                {busy ? "Pensando…" : "Preguntar"}
              </button>
            </div>
          </form>
          <p className="mt-2 text-center text-xs text-muted">
            Información referencial basada en el texto de las normas; no es asesoría legal.
          </p>
        </div>
      </section>

      {/* --- Panel del pipeline --- */}
      <aside className="lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto">
        <h2 className="mb-3 text-sm font-semibold">Qué hizo el pipeline</h2>
        <PipelinePanel
          run={selAssistant?.run ?? null}
          expected={selAssistant?.expected ?? []}
          onCite={selAssistant ? openCite(selAssistant) : () => {}}
        />
      </aside>

      <SourceDrawer source={drawer} onClose={() => setDrawer(null)} />
    </div>
  );
}

function Thinking({ run }: { run: RunState }) {
  const labels: Record<string, string> = {
    condense: "Entendiendo el contexto…",
    query_rewrite: "Reformulando tu pregunta…",
    retrieval: "Buscando en las normas…",
    rerank: "Ordenando por relevancia…",
    crag: "Revisando si los fragmentos sirven…",
    generation: "Redactando…",
    verifier: "Verificando citas…",
  };
  return (
    <p className="flex items-center gap-2 text-muted">
      <span className="pulse-dot h-2 w-2 rounded-full bg-accent" />
      {run.running ? labels[run.running] : "Conectando…"}
    </p>
  );
}

function Intro({ onAsk }: { onAsk: (q: string) => void }) {
  return (
    <div className="flex flex-1 flex-col justify-center py-8">
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
        Consulta la normativa laboral y tributaria
        <span className="text-accent"> con citas verificables</span>.
      </h1>
      <p className="mt-3 max-w-2xl text-muted">
        Busca en 8 normas peruanas (Código Tributario, SST, Teletrabajo, MYPE, Datos Personales,
        Inspección del Trabajo, Hostigamiento Sexual y la Constitución) y responde citando el
        artículo exacto. Si la respuesta no está en las normas, lo dice.
      </p>
      <div className="mt-6 flex flex-wrap gap-2">
        {EXAMPLES.map((q) => (
          <button
            key={q}
            onClick={() => onAsk(q)}
            className="rounded-full border border-line bg-surface px-3 py-1.5 text-left text-sm hover:border-accent"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
