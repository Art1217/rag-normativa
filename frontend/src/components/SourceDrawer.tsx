"use client";

import { useEffect, useState } from "react";
import { getArticle, type Article, type Source } from "@/lib/api";

/** Panel lateral con el artículo completo de una fuente citada. */
export function SourceDrawer({ source, onClose }: { source: Source | null; onClose: () => void }) {
  // Resultado de la carga asociado a su ID: si no coincide con la fuente actual, está cargando.
  const [loaded, setLoaded] = useState<{ id: string; article?: Article; error?: string } | null>(
    null,
  );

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

  const current = loaded && source && loaded.id === source.parent_id ? loaded : null;
  const article = current?.article ?? null;
  const error = current?.error ?? null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!source) return null;
  const pages =
    source.page_start === source.page_end
      ? `pág. ${source.page_start}`
      : `págs. ${source.page_start}–${source.page_end}`;

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onClick={onClose}>
      <aside
        className="flex h-full w-full max-w-xl flex-col bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line p-4">
          <div>
            <div className="text-xs uppercase tracking-wide text-muted">Fuente [{source.n}]</div>
            <h2 className="mt-1 font-semibold">
              {source.label}
              {source.title ? `. ${source.title}` : ""}
            </h2>
            <p className="mt-1 text-sm text-muted">
              {source.norma} · {pages}
            </p>
            {source.path.length > 0 && (
              <p className="mt-1 text-xs text-muted">{source.path.join(" › ")}</p>
            )}
          </div>
          <button
            onClick={onClose}
            className="rounded-md px-2 py-1 text-muted hover:bg-surface-2"
            aria-label="Cerrar"
          >
            ✕
          </button>
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto p-4 text-sm">
          {source.context && (
            <div className="rounded-lg border border-line bg-surface-2 p-3">
              <div className="mb-1 text-xs font-medium text-muted">
                Contexto generado al indexar (Contextual Retrieval)
              </div>
              <p className="italic">{source.context}</p>
            </div>
          )}
          <div>
            <div className="mb-1 text-xs font-medium text-muted">Fragmento usado en la respuesta</div>
            <p className="whitespace-pre-line rounded-lg bg-accent-soft/50 p-3">{source.text}</p>
          </div>
          {article?.text.trim() === source.text.trim() ? (
            <p className="text-xs text-muted">El fragmento es el artículo completo.</p>
          ) : (
            <div>
              <div className="mb-1 text-xs font-medium text-muted">Artículo completo</div>
              {error && <p className="text-bad">{error}</p>}
              {!article && !error && <p className="text-muted">Cargando…</p>}
              {article && <p className="whitespace-pre-line leading-relaxed">{article.text}</p>}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
