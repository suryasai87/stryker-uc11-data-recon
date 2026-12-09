import { ReactNode, useId, KeyboardEvent } from "react";

export interface TabDef<T extends string> { value: T; label: ReactNode; count?: number | null; testId?: string }

/** Tab list with roving focus (arrow keys) and optional counts. Panels are rendered by the caller. */
export function Tabs<T extends string>({ value, tabs, onChange, label }: { value: T; tabs: TabDef<T>[]; onChange: (v: T) => void; label: string }) {
  const id = useId();
  const onKey = (e: KeyboardEvent, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const next = tabs[(i + d + tabs.length) % tabs.length];
    onChange(next.value);
    (document.getElementById(`${id}-${next.value}`) as HTMLButtonElement | null)?.focus();
  };
  return (
    <div role="tablist" aria-label={label} className="mb-4 flex flex-wrap gap-1 border-b border-border">
      {tabs.map((t, i) => {
        const on = t.value === value;
        return (
          <button key={t.value} id={`${id}-${t.value}`} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.value)} onKeyDown={(e) => onKey(e, i)} data-testid={t.testId ?? `tab-${t.value}`}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-ui-sm font-semibold transition ${on ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
            {t.label}
            {t.count !== undefined && t.count !== null && (
              <span className={`num rounded-full px-1.5 text-ui-2xs ${on ? "bg-primary/15 text-primary" : "bg-muted text-muted-foreground"}`}>{t.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
