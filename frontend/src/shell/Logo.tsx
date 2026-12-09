/** App mark: four stacked layers (source → silver) joined by a reconciliation check. */
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="hsl(var(--db-lava) / 0.12)" />
      <path d="M7 9h12M7 14h15M7 19h12M7 24h9" stroke="hsl(var(--primary-strong))" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M20 21.5l2.6 2.6L27 18" fill="none" stroke="hsl(var(--db-lava))" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
