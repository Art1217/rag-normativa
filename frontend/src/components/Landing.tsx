"use client";

import Image from "next/image";
import type { ReactNode } from "react";
import type { PresetName } from "@/lib/api";
import { Sello } from "./Sello";

const EXAMPLES = [
  "¿Puedo teletrabajar desde otro país?",
  "¿En cuánto tiempo prescribe una deuda con SUNAT?",
  "Si SUNAFIL encuentra una falta leve en mi microempresa, ¿me multan de frente?",
  "¿Cuándo necesito un comité de seguridad y salud en el trabajo?",
  "¿Qué porcentaje del sueldo se aporta a la AFP?",
];
// Pide una cuenta: se responde con el modo agente.
const EJEMPLO_CUENTA =
  "SUNAT me notificó una resolución de determinación el 1 de julio de 2026. ¿Hasta cuándo puedo reclamar?";

type Cat = "Tributario" | "Empresa" | "Laboral" | "Datos" | "General";
const CAT_STYLE: Record<Cat, { band: string; chip: string }> = {
  Tributario: { band: "bg-toldo", chip: "bg-toldo-soft text-toldo-dark" },
  Empresa: { band: "bg-naranja", chip: "bg-[#FFE6D5] text-[#9A3A00]" },
  Laboral: { band: "bg-ok", chip: "bg-ok-soft text-[#0B5C3D]" },
  Datos: { band: "bg-celeste", chip: "bg-[#D9F2F8] text-[#0B5F75]" },
  General: { band: "bg-ink border-b-[3px] border-letrero", chip: "bg-[#ECE7F5] text-[#3B2F5C]" },
};
const NORMAS: { name: string; ref: string; cat: Cat; n: number }[] = [
  { name: "Código Tributario", ref: "TUO · D.S. 133-2013-EF", cat: "Tributario", n: 260 },
  { name: "Ley MYPE", ref: "TUO · D.S. 013-2013-PRODUCE", cat: "Empresa", n: 86 },
  { name: "Seguridad y Salud en el Trabajo", ref: "Ley 29783 + reglamento", cat: "Laboral", n: 223 },
  { name: "Teletrabajo", ref: "Ley 31572 + reglamento", cat: "Laboral", n: 88 },
  { name: "Inspección del Trabajo", ref: "Ley 28806 + reglamento", cat: "Laboral", n: 111 },
  { name: "Hostigamiento Sexual", ref: "Ley 27942 + reglamento", cat: "Laboral", n: 102 },
  { name: "Protección de Datos Personales", ref: "Ley 29733 + reglamento", cat: "Datos", n: 166 },
  { name: "Constitución Política", ref: "1993 · texto actualizado", cat: "General", n: 212 },
];

const PASOS = [
  { n: "01", color: "text-toldo", t: "Entiende tu pregunta", d: "La reformula en lenguaje legal y en palabras de la calle, para no perderse ningún artículo." },
  { n: "02", color: "text-[#B84A00]", t: "Busca en el anaquel", d: "Revisa más de 1,200 artículos vigentes y ordena los 30 mejores por relevancia real." },
  { n: "03", color: "text-ok", t: "Descarta lo que no sirve", d: "Un revisor separa lo que de verdad responde. Si nada sirve, te dice «no lo encontré»." },
  { n: "04", color: "text-[#0A6F87]", t: "Firma con sello", d: "Cada afirmación lleva su cita textual. Lo que no tiene sustento, se corrige." },
];

/** Portada: hero con caja de pregunta + ilustración, anaquel de normas y cómo funciona. */
export function Landing({
  askBox,
  onAsk,
}: {
  askBox: ReactNode;
  onAsk: (q: string, preset?: PresetName) => void;
}) {
  return (
    <>
      <section className="mx-auto grid w-full max-w-7xl gap-10 overflow-x-clip px-4 pt-10 pb-14 sm:px-8 lg:grid-cols-12 lg:gap-8 lg:pt-14">
        <div className="flex flex-col gap-6 lg:col-span-7">
          <span className="inline-flex items-center gap-2 self-start rounded-full border-2 border-dashed border-toldo bg-card px-3.5 py-1.5 text-sm font-bold text-toldo-dark">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M3 9l1-5h16l1 5" />
              <path d="M4 9v11h16V9" />
              <path d="M9 20v-6h6v6" />
            </svg>
            Para bodegas, talleres y emprendedores
          </span>
          <h1 className="font-display text-[44px] leading-[0.98] tracking-tight sm:text-[64px] xl:text-[76px]">
            LA LEY,
            <br />
            <span className="text-toldo">CLARITA</span>
            <br />Y CON SU{" "}
            <span className="inline-block -rotate-1 bg-letrero px-3 shadow-[6px_6px_0_var(--ink)]">BOLETA.</span>
          </h1>
          <p className="max-w-[620px] text-lg leading-relaxed text-ink-2 sm:text-xl">
            Pregunta como le preguntarías a tu contador. Te respondo citando el{" "}
            <strong className="text-ink">artículo exacto</strong> de 8 normas peruanas — y si la
            respuesta no está en la norma, te lo digo sin inventar.
          </p>
          <div className="max-w-[680px]">{askBox}</div>
          <div className="flex flex-col gap-2.5">
            <span className="text-[13px] font-bold tracking-wider text-muted uppercase">
              Lo que más preguntan en el mostrador
            </span>
            <div className="flex flex-wrap gap-2.5">
              {[...EXAMPLES, EJEMPLO_CUENTA].map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => onAsk(q, q === EJEMPLO_CUENTA ? "agente" : undefined)}
                  className="inline-flex min-h-11 items-center gap-2.5 rounded-[6px_18px_18px_6px] border-2 border-ink bg-card py-2 pr-4 pl-2.5 text-left text-[15px] transition-transform hover:-translate-y-0.5 hover:bg-letrero"
                >
                  <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-full border-2 border-ink bg-paper" />
                  {q}
                </button>
              ))}
            </div>
          </div>
        </div>

        <aside aria-label="Bodega ilustrada y boleta de ejemplo" className="relative mx-auto w-full max-w-[480px] self-start pb-28 lg:col-span-5 lg:pb-24">
          <Image
            src="/bodega.webp"
            alt="Ilustración: bodeguero sonriente detrás del mostrador, bajo un toldo a rayas, con un cuaderno de cuentas y una balanza de la justicia"
            width={900}
            height={1125}
            priority
            className="h-auto w-full rounded-[22px] border-[3px] border-ink shadow-[10px_10px_0_var(--ink)]"
          />
          <div className="absolute bottom-0 left-0 w-[290px] -rotate-3 sm:-left-10 sm:w-[310px]">
            <div aria-hidden="true" className="boleta-top" />
            <div className="bg-card px-5 py-4 font-mono text-[13px] shadow-[0_18px_40px_rgb(29_20_51/0.18)]">
              <div className="text-center font-display text-base">BOLETA DE CONSULTA</div>
              <div className="text-center text-[11px] text-muted">Ejemplo · Bien revisado</div>
              <hr className="my-2.5 border-t-2 border-dashed border-ink" />
              {[
                ["✔ Reformulé ×3", "2.2 s"],
                ["✔ Busqué 30 art.", "2.8 s"],
                ["✔ Sirven 1 de 6", "1.5 s"],
                ["✔ Verifiqué 100%", "1.8 s"],
              ].map(([a, b]) => (
                <div key={a} className="flex justify-between">
                  <span>{a}</span>
                  <span>{b}</span>
                </div>
              ))}
              <hr className="my-2.5 border-t-2 border-dashed border-ink" />
              <div className="flex items-baseline justify-between">
                <strong>TOTAL</strong>
                <span className="font-display text-2xl text-toldo">S/ 0.014</span>
              </div>
            </div>
            <div aria-hidden="true" className="boleta-bottom" />
            <Sello pct={100} size={92} className="absolute -right-16 -bottom-8 -rotate-12" />
          </div>
        </aside>
      </section>

      <div aria-hidden="true" className="manta h-[18px]" />

      <section className="bg-ink py-14 text-paper">
        <div className="mx-auto flex max-w-7xl flex-col gap-7 px-4 sm:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <span className="text-[13px] font-bold tracking-[0.15em] text-letrero uppercase">En el anaquel</span>
              <h2 className="mt-1.5 font-display text-3xl sm:text-[40px]">8 NORMAS, SOLO LO VIGENTE</h2>
            </div>
            <p className="max-w-[420px] text-base leading-relaxed text-[#CFC6E0]">
              Más de 1,200 artículos de las ediciones consolidadas de El Peruano y SUNAT. Lo que ya no rige, o todavía no, se separa.
            </p>
          </div>
          <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {NORMAS.map((n) => (
              <li key={n.name} className="flex flex-col overflow-hidden rounded-[14px] bg-paper text-ink">
                <div aria-hidden="true" className={`h-2.5 ${CAT_STYLE[n.cat].band}`} />
                <div className="flex flex-col gap-2 p-4">
                  <span className={`self-start rounded-md px-2 py-0.5 text-xs font-extrabold tracking-wider uppercase ${CAT_STYLE[n.cat].chip}`}>
                    {n.cat}
                  </span>
                  <h3 className="text-[19px] font-extrabold">{n.name}</h3>
                  <p className="text-sm text-muted">{n.ref}</p>
                  <p className="font-mono text-[13px]">{n.n} artículos</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="como" className="mx-auto flex w-full max-w-7xl flex-col gap-7 px-4 py-16 sm:px-8">
        <div className="flex flex-col gap-1.5">
          <span className="text-[13px] font-bold tracking-[0.15em] text-toldo uppercase">Cómo funciona</span>
          <h2 className="font-display text-3xl sm:text-[40px]">COMO UN CASERO DESCONFIADO</h2>
          <p className="max-w-[680px] text-[17px] leading-relaxed text-ink-2">
            Antes de responderte, revisa la mercadería dos veces: busca, descarta lo que no sirve y
            confirma que cada frase tenga su artículo.
          </p>
        </div>
        <ol className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PASOS.map((p) => (
            <li key={p.n} className="flex flex-col gap-2.5 rounded-2xl border-2 border-ink bg-card p-5">
              <span className={`font-display text-[32px] ${p.color}`}>{p.n}</span>
              <h3 className="text-[19px] font-extrabold">{p.t}</h3>
              <p className="text-[15px] leading-relaxed text-ink-2">{p.d}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}
