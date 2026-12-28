"use client";

import { useState } from "react";
import { sendVote } from "@/lib/api";

/** 👍/👎 sobre una respuesta. Se puede cambiar de opinión: el voto nuevo reemplaza al anterior. */
export function Votos({ traceId }: { traceId: string }) {
  const [voto, setVoto] = useState<boolean | null>(null);
  const [error, setError] = useState(false);

  async function votar(util: boolean) {
    const previo = voto;
    setVoto(util);
    setError(false);
    try {
      await sendVote(traceId, util);
    } catch {
      setVoto(previo);
      setError(true);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm text-muted" onClick={(e) => e.stopPropagation()}>
      <span aria-live="polite">
        {error ? "No se guardó, prueba otra vez." : voto === null ? "¿Te sirvió?" : "¡Gracias, casero!"}
      </span>
      {[true, false].map((util) => (
        <button
          key={String(util)}
          type="button"
          aria-pressed={voto === util}
          aria-label={util ? "Sí me sirvió" : "No me sirvió"}
          onClick={() => votar(util)}
          className={`grid h-11 w-11 place-items-center rounded-full border-2 border-ink transition-colors ${
            voto === util ? "bg-ink text-paper" : "bg-card text-ink hover:bg-letrero"
          }`}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={util ? "" : "rotate-180"}>
            <path d="M7 10v11H3V10h4z" />
            <path d="M7 10l4-8a3 3 0 0 1 3 3v4h5.5a2 2 0 0 1 2 2.3l-1.3 8a2 2 0 0 1-2 1.7H7" />
          </svg>
        </button>
      ))}
    </div>
  );
}
