import type { Source } from "@/lib/api";
import { shortLabel } from "@/lib/format";

/** Fuente como etiqueta colgante de precio. */
export function FuenteTag({ source, onClick }: { source: Source; onClick: () => void }) {
  const pages =
    source.page_start === source.page_end
      ? `pág. ${source.page_start}`
      : `págs. ${source.page_start}–${source.page_end}`;
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex min-h-11 max-w-full items-center gap-2.5 rounded-[6px_18px_18px_6px] border-2 border-ink bg-paper py-1.5 pr-4 pl-2.5 text-left transition-transform hover:-translate-y-0.5"
    >
      <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-full border-2 border-ink bg-card" />
      <span className="flex min-w-0 flex-col">
        <strong className="truncate text-sm">
          {shortLabel(source.label)}
          {source.title ? ` · ${source.title}` : ""}
        </strong>
        <span className="truncate text-xs text-muted">
          {source.norma} · {pages}
        </span>
      </span>
    </button>
  );
}
