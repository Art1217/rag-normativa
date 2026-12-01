"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Consultar" },
  { href: "/evaluacion/", label: "Evaluación" },
];

/** Cabecera con toldo de bodega y letrero pintado. */
export function Header() {
  const pathname = usePathname();
  return (
    <header className="relative z-20">
      <div aria-hidden="true" className="toldo-franjas h-4 sm:h-[22px]" />
      <div aria-hidden="true" className="toldo-feston h-7" />
      <div className="mx-auto -mt-1.5 flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 sm:px-8">
        <Link
          href="/"
          className="inline-flex -rotate-[1.5deg] items-center gap-2 rounded-[10px] border-[3px] border-ink bg-letrero px-3 py-1.5 shadow-hard-sm transition-transform hover:rotate-0"
        >
          <span className="font-display text-lg sm:text-[22px]">NORMATIVA</span>
          <span className="font-display text-lg text-toldo sm:text-[22px]">PYME</span>
        </Link>
        <nav aria-label="Principal" className="flex gap-1.5 text-[15px] font-semibold">
          {LINKS.map((l) => {
            const active = l.href === "/" ? pathname === "/" : pathname.startsWith(l.href);
            return (
              <Link
                key={l.href}
                href={l.href}
                aria-current={active ? "page" : undefined}
                className={`rounded-full px-4 py-3 transition-colors ${
                  active ? "bg-ink text-paper" : "text-ink hover:bg-paper-2"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
