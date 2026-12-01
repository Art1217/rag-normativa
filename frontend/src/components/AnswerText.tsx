"use client";

import { Fragment, type ReactNode } from "react";

/** Render mínimo de la respuesta: párrafos, viñetas, **negritas** y citas [n] clicables. */
export function AnswerText({
  text,
  onCite,
  maxCite,
}: {
  text: string;
  onCite: (n: number) => void;
  maxCite: number;
}) {
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="space-y-3 leading-relaxed">
      {blocks.map((block, i) => {
        const lines = block.split("\n").filter((l) => l.trim());
        const isList = lines.length > 0 && lines.every((l) => /^\s*([*-]|\d+\.)\s+/.test(l));
        if (isList) {
          return (
            <ul key={i} className="list-disc space-y-1 pl-5 marker:text-muted">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(/^\s*([*-]|\d+\.)\s+/, ""), onCite, maxCite)}</li>
              ))}
            </ul>
          );
        }
        return (
          <p key={i}>
            {lines.map((l, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                {inline(l.replace(/^\s*[*-]\s+/, "• "), onCite, maxCite)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function inline(text: string, onCite: (n: number) => void, maxCite: number): ReactNode[] {
  // separa por citas [n] y por **negritas**
  const parts = text.split(/(\[\d+\]|\*\*[^*]+\*\*)/g);
  return parts.map((p, i) => {
    const cite = p.match(/^\[(\d+)\]$/);
    if (cite) {
      const n = Number(cite[1]);
      if (n < 1 || n > maxCite) return <Fragment key={i}>{p}</Fragment>;
      return (
        <button
          key={i}
          onClick={() => onCite(n)}
          className="mx-0.5 inline-grid h-5 min-w-5 place-items-center rounded bg-accent-soft px-1 align-text-top text-[11px] font-semibold text-accent hover:bg-accent hover:text-white"
          title={`Ver fuente ${n}`}
        >
          {n}
        </button>
      );
    }
    if (p.startsWith("**") && p.endsWith("**")) return <strong key={i}>{p.slice(2, -2)}</strong>;
    return <Fragment key={i}>{p}</Fragment>;
  });
}
