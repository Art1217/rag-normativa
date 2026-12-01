"use client";

import { Fragment, type ReactNode } from "react";
import type { Source } from "@/lib/api";
import { shortLabel } from "@/lib/format";

/** Render mínimo de la respuesta: párrafos, viñetas, **negritas** y citas [n] como etiquetas. */
export function AnswerText({
  text,
  sources,
  onCite,
}: {
  text: string;
  sources: Source[];
  onCite: (n: number) => void;
}) {
  // "[2][3]" con dos fragmentos del mismo artículo → una sola etiqueta.
  const parentOf = (n: string) => sources.find((s) => s.n === Number(n))?.parent_id ?? n;
  const deduped = text.replace(/(?:\[\d+\]\s*){2,}/g, (group) => {
    const seen = new Set<string>();
    return [...group.matchAll(/\[(\d+)\]/g)]
      .filter(([, n]) => !seen.has(parentOf(n)) && seen.add(parentOf(n)))
      .map(([m]) => m)
      .join("");
  });
  const blocks = deduped.split(/\n{2,}/);
  return (
    <div className="space-y-3 text-[17px] leading-[1.7] sm:text-lg">
      {blocks.map((block, i) => {
        const lines = block.split("\n").filter((l) => l.trim());
        const isList = lines.length > 0 && lines.every((l) => /^\s*([*-]|\d+\.)\s+/.test(l));
        if (isList) {
          return (
            <ul key={i} className="list-disc space-y-1.5 pl-6 marker:text-toldo">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(/^\s*([*-]|\d+\.)\s+/, ""), sources, onCite)}</li>
              ))}
            </ul>
          );
        }
        return (
          <p key={i}>
            {lines.map((l, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                {inline(l, sources, onCite)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function inline(text: string, sources: Source[], onCite: (n: number) => void): ReactNode[] {
  const parts = text.split(/(\[\d+\]|\*\*[^*]+\*\*)/g);
  return parts.map((p, i) => {
    const cite = p.match(/^\[(\d+)\]$/);
    if (cite) {
      const n = Number(cite[1]);
      const src = sources.find((s) => s.n === n);
      if (!src) return null; // cita sin fuente (no debería pasar): se omite
      return (
        <button
          key={i}
          type="button"
          onClick={() => onCite(n)}
          title={`${src.label}${src.title ? `. ${src.title}` : ""} — ${src.norma}`}
          className="mx-0.5 inline-flex items-center gap-1 rounded-[4px_10px_10px_4px] border-[1.5px] border-toldo bg-toldo-soft px-2 py-0 align-[2px] text-[13px] leading-6 font-extrabold text-toldo-dark transition-colors hover:bg-toldo hover:text-white"
        >
          <span aria-hidden="true">●</span>
          {shortLabel(src.label)}
        </button>
      );
    }
    if (p.startsWith("**") && p.endsWith("**")) return <strong key={i}>{p.slice(2, -2)}</strong>;
    return <Fragment key={i}>{p}</Fragment>;
  });
}
