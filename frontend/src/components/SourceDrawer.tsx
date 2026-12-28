"use client";

import { useEffect, useState } from "react";
import { getArticle, type Article, type Source } from "@/lib/api";

/** Ficha de la fuente: el artículo completo, con la nota de contexto como post-it. */
export function SourceDrawer({ source, onClose }: { source: Source | null; onClose: () => void }) {
  // Resultado de la carga asociado a su ID: si no coincide con la fuente actual, está cargando.
  const [loaded, setLoaded] = useState<{ id: string; article?: Article; error?: string } | null>(null);

  useEffect(() => {
    if (!source) return;
    const id = source.parent_id;
    let alive = true;
    getArticle(id)
      .then((article) => alive && setLoaded({ id, article }))
      .catch((e: Error) => alive && setLoaded({ id, error: e.message }));
    return () => {
      alive = false;
    };
  }, [source]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!source) return null;
  const current = loaded && loaded.id === source.parent_id ? loaded : null;
  const article = current?.article ?? null;
  const pages =
    source.page_start === source.page_end
      ? `pág. ${source.page_start}`
      : `págs. ${source.page_start}–${source.page_end}`;
  const same = article && article.text.trim() === source.text.trim();

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-ink/40" onClick={onClose}>
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`Fuente: ${source.label}`}
        className="flex h-full w-full max-w-xl flex-col border-l-[3px] border-ink bg-paper"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 bg-ink px-5 py-4 text-paper">
          <div className="min-w-0">
            <div className="font-mono text-xs text-letrero">
              {source.norma} · {pages}
            </div>
            <h2 className="mt-1 text-lg font-extrabold">
              {source.label}
              {source.title ? `. ${source.title}` : ""}
            </h2>
            {source.path.length > 0 && <p className="mt-0.5 text-xs text-[#CFC6E0]">{source.path.join(" › ")}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar"
            className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border-2 border-paper/40 hover:bg-paper/10"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto p-5">
          {source.nota_vigencia && (
            <p className="rounded-xl border-2 border-ink bg-letrero px-4 py-3 text-[15px] font-semibold">
              {source.nota_vigencia}
            </p>
          )}
          {source.context && (
            <div className="cinta relative rotate-[0.8deg] bg-postit px-4 pt-5 pb-4 shadow-[0_8px_18px_rgb(29_20_51/0.15)]">
              <p className="mb-1 text-xs font-extrabold tracking-wider text-[#6B4A00] uppercase">Nota del indexador</p>
              <p className="text-sm leading-relaxed text-[#3B2A00]">{source.context}</p>
            </div>
          )}

          <div className="rounded-2xl border-2 border-ink bg-card p-4">
            <p className="mb-2 text-xs font-bold tracking-wider text-muted uppercase">
              {same ? "Artículo completo (usado en la respuesta)" : "Fragmento usado en la respuesta"}
            </p>
            <p className="text-[16px] leading-relaxed whitespace-pre-line">{source.text}</p>
          </div>

          {!same && (
            <div>
              <p className="mb-2 text-xs font-bold tracking-wider text-muted uppercase">Artículo completo</p>
              {current?.error && <p className="text-toldo-dark">{current.error}</p>}
              {!current && <p className="text-muted">Buscando en el anaquel…</p>}
              {article && <p className="text-[15px] leading-relaxed whitespace-pre-line">{article.text}</p>}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
