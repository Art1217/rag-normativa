"use client";

import type { PresetName } from "@/lib/api";
import { PRESET_INFO, PRESET_ORDER } from "@/lib/format";

/** Caja de pregunta con selector de modo. `hero`: grande en la portada; `compact`: en el chat. */
export function AskBox({
  value,
  onChange,
  onSubmit,
  preset,
  onPreset,
  busy,
  variant,
}: {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  preset: PresetName;
  onPreset: (p: PresetName) => void;
  busy: boolean;
  variant: "hero" | "compact";
}) {
  const hero = variant === "hero";
  const canSend = !busy && value.trim().length >= 3;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSubmit();
      }}
      className={`flex flex-col gap-3 rounded-[18px] border-[3px] border-ink bg-card ${
        hero ? "p-4 shadow-hard sm:p-5" : "p-3 shadow-hard-sm"
      }`}
    >
      <label htmlFor={`pregunta-${variant}`} className={hero ? "text-[15px] font-bold" : "sr-only"}>
        {hero ? "¿Qué quieres saber de tu negocio, casero?" : "Tu pregunta"}
      </label>
      <textarea
        id={`pregunta-${variant}`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            if (canSend) onSubmit();
          }
        }}
        rows={hero ? 3 : 2}
        maxLength={1000}
        placeholder={
          hero
            ? "Ej.: ¿Mi microempresa tiene que pagarle la luz al trabajador que hace teletrabajo?"
            : "Pregunta otra cosa, o repregunta…"
        }
        className={`w-full resize-none rounded-xl border-2 border-line bg-[#FFFDF8] px-3.5 py-3 text-ink outline-none placeholder:text-muted focus:border-ink ${
          hero ? "text-lg" : "text-base"
        }`}
      />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <fieldset className="flex flex-wrap gap-1.5">
          <legend className="mb-1.5 text-xs font-bold tracking-wider text-muted uppercase">
            ¿Cómo la reviso?
          </legend>
          {PRESET_ORDER.map((p) => {
            const on = preset === p;
            return (
              <button
                key={p}
                type="button"
                aria-pressed={on}
                aria-label={`${PRESET_INFO[p].label}: ${PRESET_INFO[p].hint}`}
                title={PRESET_INFO[p].hint}
                onClick={() => onPreset(p)}
                className={`inline-flex min-h-11 items-center gap-2 rounded-full border-2 px-3.5 text-sm font-bold transition-colors ${
                  on
                    ? "border-ink bg-ink text-paper"
                    : p === "baseline"
                      ? "border-line bg-card text-muted hover:border-ink hover:text-ink"
                      : "border-ink bg-card text-ink hover:bg-paper"
                }`}
              >
                {p === "seguro" && <ShieldIcon />}
                {p === "agente" && <CalcIcon />}
                {p === "rapido" && <BoltIcon />}
                {PRESET_INFO[p].label}
              </button>
            );
          })}
        </fieldset>
        <button
          type="submit"
          disabled={!canSend}
          className="inline-flex min-h-[52px] items-center gap-2.5 rounded-[14px] border-[3px] border-ink bg-toldo px-5 font-display text-lg text-white shadow-hard-sm transition-transform hover:-translate-y-0.5 disabled:translate-y-0 disabled:opacity-45"
        >
          {busy ? "REVISANDO…" : "PREGUNTAR"}
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M5 12h14" />
            <path d="M13 6l6 6-6 6" />
          </svg>
        </button>
      </div>
      <p className="text-xs text-muted">
        Guardamos las preguntas para mejorar el servicio. Ocultamos DNI, RUC, correos y celulares, pero
        evita escribir nombres u otros datos personales.
      </p>
    </form>
  );
}

function ShieldIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6l7-3z" />
      <path d="M9 12l2 2 4-4" />
    </svg>
  );
}

function CalcIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="5" y="3" width="14" height="18" rx="2" />
      <path d="M9 7h6M9 12h.01M15 12h.01M9 16h.01M15 16h.01" />
    </svg>
  );
}

function BoltIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z" />
    </svg>
  );
}
