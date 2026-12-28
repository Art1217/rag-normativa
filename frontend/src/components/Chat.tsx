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
import { PRESET_INFO, expectedStages } from "@/lib/format";
import { AnswerText } from "./AnswerText";
import { AskBox } from "./AskBox";
import { Boleta, type RunState } from "./Boleta";
import { FuenteTag } from "./FuenteTag";
import { Landing } from "./Landing";
import { Sello } from "./Sello";
import { SourceDrawer } from "./SourceDrawer";
import { Votos } from "./Votos";

type Assistant = {
  role: "assistant";
  content: string;
  run: RunState;
  expected: StageName[];
  confidence?: number | null;
  revised?: boolean;
  blocked?: boolean;
  traceId?: string | null;
  error?: string;
  pending: boolean;
};
type Msg = { role: "user"; content: string } | Assistant;

const NOT_FOUND = "no encontré";

const FALLBACK_FLAGS: Record<PresetName, Flags> = {
  baseline: flags({}),
  agente: flags({ agent: true, verifier: true, guardrails: true }),
  rapido: flags({ contextual_chunks: true, rerank: true }),
  seguro: flags({ contextual_chunks: true, rerank: true, query_rewrite: true, crag: true, verifier: true, guardrails: true }),
};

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
    ref_graph: false,
    guardrails: false,
    agent: false,
    ...on,
  };
}

const THINKING: Record<StageName, string> = {
  cache: "Viendo si ya la respondí antes…",
  guardrails: "Leyendo tu consulta…",
  agent: "Buscando la regla y sacando la cuenta…",
  ref_graph: "Siguiendo los artículos citados…",
  condense: "Entendiendo de qué venimos hablando…",
  query_rewrite: "Reformulando tu pregunta…",
  retrieval: "Buscando en el anaquel de normas…",
  rerank: "Ordenando por relevancia…",
  crag: "Revisando si los artículos de verdad sirven…",
  generation: "Redactando…",
  verifier: "Poniéndole el sello: verificando cada cita…",
};

export function Chat() {
  const [preset, setPreset] = useState<PresetName>("seguro");
  const [presetFlags, setPresetFlags] = useState<Record<PresetName, Flags>>(FALLBACK_FLAGS);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [drawer, setDrawer] = useState<Source | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const busy = messages.some((m) => m.role === "assistant" && m.pending);
  const count = messages.filter((m) => m.role === "assistant").length;

  useEffect(() => {
    fetch(`${API_URL}/api/presets`)
      .then((r) => r.json())
      .then((p) => setPresetFlags((prev) => ({ ...prev, ...p })))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (messages.length) bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const updateLast = (fn: (m: Assistant) => void) =>
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last?.role !== "assistant") return prev;
      const copy: Assistant = { ...last, run: { ...last.run, stages: { ...last.run.stages } } };
      fn(copy);
      return [...prev.slice(0, -1), copy];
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
          m.blocked = ev.blocked;
          // Si se frenó o ya estaba guardada, las etapas que no corrieron no van en la boleta.
          if (ev.blocked || ev.cached) m.expected = m.expected.filter((s) => m.run.stages[s]);
          break;
        case "done":
          m.run.costUsd = ev.cost_usd;
          m.run.totalMs = ev.total_ms;
          m.run.flags = ev.flags;
          m.traceId = ev.trace_id;
          m.run.running = null;
          m.pending = false;
          break;
        case "error":
          m.error = ev.message;
          m.pending = false;
          break;
      }
    });
  }

  async function ask(question: string, modo: PresetName = preset) {
    setPreset(modo);
    const q = question.trim();
    if (q.length < 3 || busy) return;
    const history: HistoryMessage[] = messages
      .filter((m) => !(m.role === "assistant" && m.error))
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content }));
    const run: RunState = {
      stages: {},
      running: null,
      sources: [],
      startedAt: Date.now(),
      number: 120 + count + 1,
      preset: modo,
    };
    setSelected(messages.length + 1);
    setMessages((prev) => [
      ...prev,
      { role: "user", content: q },
      {
        role: "assistant",
        content: "",
        run,
        expected: expectedStages(presetFlags[modo], history.length > 0),
        pending: true,
      },
    ]);
    setInput("");
    try {
      await streamChat({ question: q, preset: modo, history }, onEvent);
    } catch (e) {
      updateLast((m) => {
        m.error = e instanceof Error ? e.message : "No pude conectarme con el servidor.";
        m.pending = false;
      });
    }
  }

  const askBox = (variant: "hero" | "compact") => (
    <AskBox
      variant={variant}
      value={input}
      onChange={setInput}
      onSubmit={() => ask(input)}
      preset={preset}
      onPreset={setPreset}
      busy={busy}
    />
  );

  if (messages.length === 0) {
    return <Landing askBox={askBox("hero")} onAsk={ask} />;
  }

  const sel = selected !== null ? messages[selected] : undefined;
  const selAssistant = sel?.role === "assistant" ? sel : undefined;
  const openCite = (msg: Assistant) => (n: number) => {
    const src = msg.run.sources.find((s) => s.n === n);
    if (src) setDrawer(src);
  };

  return (
    <div className="mx-auto flex w-full max-w-[1360px] flex-wrap items-start gap-8 px-4 py-8 sm:px-8">
      <section aria-label="Conversación" className="flex min-w-0 flex-[999_1_620px] flex-col gap-6">
        {messages.map((m, i) =>
          m.role === "user" ? (
            <div key={i} className="flex justify-end">
              <p className="max-w-[80%] rounded-[20px_20px_4px_20px] bg-ink px-4.5 py-3.5 text-[17px] leading-snug text-paper">
                {m.content}
              </p>
            </div>
          ) : (
            <AnswerCard
              key={i}
              msg={m}
              selected={selected === i}
              onSelect={() => setSelected(i)}
              onCite={openCite(m)}
            />
          ),
        )}
        <div ref={bottomRef} />
        {/* En celular va al final: fija taparía media pantalla de la respuesta. */}
        <div className="bg-paper pt-2 pb-4 sm:sticky sm:bottom-0">{askBox("compact")}</div>
      </section>

      <aside className="w-full min-w-0 flex-[1_1_360px] lg:sticky lg:top-6 lg:max-w-[440px]">
        {selAssistant && <Boleta run={selAssistant.run} expected={selAssistant.expected} />}
        {messages.filter((m) => m.role === "assistant").length > 1 && (
          <p className="mt-3 text-center text-xs text-muted">
            Toca otra respuesta para ver su boleta.
          </p>
        )}
      </aside>

      <SourceDrawer source={drawer} onClose={() => setDrawer(null)} />
    </div>
  );
}

function AnswerCard({
  msg,
  selected,
  onSelect,
  onCite,
}: {
  msg: Assistant;
  selected: boolean;
  onSelect: () => void;
  onCite: (n: number) => void;
}) {
  const notFound = !msg.pending && msg.content.toLowerCase().includes(NOT_FOUND);
  const pct =
    msg.confidence != null && !Number.isNaN(msg.confidence) ? Math.round(msg.confidence * 100) : null;
  // Fuentes únicas por artículo (dos fragmentos del mismo artículo = una etiqueta).
  const tags = msg.run.sources.filter(
    (s, i, all) => all.findIndex((o) => o.parent_id === s.parent_id) === i,
  );

  return (
    <article
      onClick={onSelect}
      className={`relative flex cursor-pointer flex-col gap-4 rounded-[20px] border-[3px] bg-card p-5 transition-shadow sm:p-7 ${
        selected ? "border-ink shadow-hard" : "border-ink/40 hover:border-ink"
      }`}
    >
      <div className="flex items-center gap-2.5">
        <span aria-hidden="true" className="grid h-9 w-9 place-items-center rounded-[10px] border-2 border-ink bg-letrero font-display">
          §
        </span>
        <span className="font-extrabold">Normativa Pyme</span>
        <span className="text-sm text-muted">· {PRESET_INFO[msg.run.preset].label}</span>
      </div>

      {msg.error ? (
        <p className="rounded-xl bg-toldo-soft p-3 text-toldo-dark">
          Se nos cayó el sistema, casero: {msg.error}
        </p>
      ) : msg.content ? (
        notFound ? (
          <div className="flex flex-col gap-2 rounded-xl border-2 border-dashed border-ink/50 bg-paper p-4">
            <p className="font-display text-xl">NO LO TENGO EN EL ANAQUEL</p>
            <p className="text-[17px] leading-relaxed">
              No encontré esta información en las 8 normas disponibles. Prefiero decírtelo a
              inventarte una respuesta. Prueba reformulando, o consulta con tu contador o con
              SUNAT/SUNAFIL.
            </p>
          </div>
        ) : (
          <div className={pct !== null ? "sm:pr-28" : ""}>
            <AnswerText text={msg.content} sources={msg.run.sources} onCite={onCite} />
          </div>
        )
      ) : (
        <p className="flex items-center gap-2.5 text-muted">
          <span aria-hidden="true" className="pulse-dot h-2.5 w-2.5 rounded-full bg-toldo" />
          {msg.run.running ? THINKING[msg.run.running] : "Abriendo la bodega…"}
        </p>
      )}

      {!msg.pending && pct !== null && !notFound && (
        <Sello pct={pct} size={104} className="absolute top-5 right-5 hidden sm:grid" />
      )}

      {!msg.pending && !msg.error && !notFound && tags.length > 0 && (
        <div className="flex flex-wrap items-center gap-2.5 border-t-2 border-dashed border-line pt-4">
          <span className="text-[13px] font-bold tracking-wider text-muted uppercase">Fuentes</span>
          {tags.map((s) => (
            <FuenteTag
              key={s.chunk_id}
              source={s}
              onClick={() => onCite(s.n)}
            />
          ))}
        </div>
      )}
      {!msg.pending && tags.some((s) => s.nota_vigencia) && (
        <p className="rounded-xl border-2 border-ink bg-letrero px-4 py-3 text-[15px] font-semibold">
          {tags.find((s) => s.nota_vigencia)?.nota_vigencia}
        </p>
      )}
      {msg.revised && (
        <p className="text-sm text-toldo-dark">
          El verificador corrigió partes de la respuesta que no tenían sustento en la norma.
        </p>
      )}
      {!msg.pending && msg.traceId && !msg.blocked && <Votos traceId={msg.traceId} />}
    </article>
  );
}
