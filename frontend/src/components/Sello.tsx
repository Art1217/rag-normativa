/** Sello circular de "verificado", inclinado como sello de goma. */
export function Sello({
  pct,
  size = 104,
  className = "",
}: {
  pct: number;
  size?: number;
  className?: string;
}) {
  const ok = pct >= 99;
  const color = ok ? "var(--ok)" : "#9A5B00";
  return (
    <div
      role="img"
      aria-label={`Verificado: ${pct}% de las afirmaciones con respaldo`}
      className={`sello grid shrink-0 place-items-center rounded-full text-center font-display leading-[1.15] ${className}`}
      style={{
        width: size,
        height: size,
        border: `4px double ${color}`,
        color,
        fontSize: size * 0.11,
        background: "rgb(255 248 236 / 0.9)",
      }}
    >
      <span>
        {ok ? "VERIFICADO" : "REVISADO"}
        <br />
        <span style={{ fontSize: size * 0.21 }}>{pct}%</span>
        <br />
        CON SUSTENTO
      </span>
    </div>
  );
}
