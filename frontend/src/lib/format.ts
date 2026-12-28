import type { Flags, PresetName, Source, StageName } from "./api";

/** Tipo de cambio referencial para mostrar costos en soles (la boleta es en S/). */
export const USD_PEN = 3.75;

export const soles = (usd: number, digits = 3) => `S/ ${(usd * USD_PEN).toFixed(digits)}`;
export const usd = (v: number) => `USD ${v.toFixed(4)}`;
export const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

/** "Artículo 43" → "Art. 43"; "Primera Disposición Complementaria Final" → "1.ª DCF". */
export function shortLabel(label: string): string {
  const art = label.match(/^Art[íi]culo\s+(.+)$/i);
  if (art) return `Art. ${art[1]}`;
  const norma = label.match(/^Norma\s+(.+)$/i);
  if (norma) return `Norma ${norma[1]}`;
  const ord = ["Primera", "Segunda", "Tercera", "Cuarta", "Quinta", "Sexta", "Séptima", "Octava", "Novena", "Décima"];
  const i = ord.findIndex((o) => label.startsWith(o));
  if (i >= 0) {
    const sigla = label
      .slice(ord[i].length)
      .split(/\s+/)
      .filter((w) => w && w[0] === w[0].toUpperCase())
      .map((w) => w[0])
      .join("");
    return `${i + 1}.ª ${sigla}`;
  }
  return label.length > 16 ? `${label.slice(0, 15)}…` : label;
}

/** Nombre corto de la norma para etiquetas ("Ley N° 31572, Ley del Teletrabajo…" → tal cual recortado). */
export function shortNorma(src: Pick<Source, "norma" | "doc_title">): string {
  const n = src.norma || src.doc_title;
  return n.length > 48 ? `${n.slice(0, 46)}…` : n;
}

export const PRESET_INFO: Record<PresetName, { label: string; hint: string }> = {
  seguro: { label: "Bien revisado", hint: "Reformula, reordena, revisa y verifica · ~10 s" },
  agente: { label: "Con cuentas", hint: "Calcula plazos, UIT y montos con los artículos · ~8 s" },
  rapido: { label: "Al toque", hint: "Contexto + reordenamiento · ~3 s" },
  baseline: { label: "Básico", hint: "Búsqueda simple, sin revisión · ~2 s" },
};

export const PRESET_ORDER: PresetName[] = ["seguro", "agente", "rapido", "baseline"];

const STAGE_ORDER: StageName[] = [
  "cache",
  "guardrails",
  "condense",
  "agent",
  "query_rewrite",
  "retrieval",
  "rerank",
  "ref_graph",
  "crag",
  "generation",
  "verifier",
];

/** Etapas que deberían aparecer en la boleta según los flags del preset. */
export function expectedStages(flags: Flags | undefined, hasHistory: boolean): StageName[] {
  return STAGE_ORDER.filter((s) => {
    switch (s) {
      case "cache": // solo se guardan respuestas verificadas y sin conversación previa
        return Boolean(flags?.verifier) && !flags?.agent && !hasHistory;
      case "condense":
        return hasHistory;
      case "retrieval":
      case "generation":
        return !flags?.agent; // el agente busca y redacta por su cuenta
      default:
        return Boolean(flags?.[s as keyof Flags]);
    }
  });
}
