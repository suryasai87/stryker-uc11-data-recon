import { motion } from "framer-motion";
import type { ReactNode } from "react";
import { ago, dateTime } from "../lib/format";
import { toneOf } from "../lib/status";
import { StatusChip, TONE_BG } from "./StatusChip";

/** Status / severity / workflow chip with the app's tone mapping. */
export function Badge({ value, title, testId }: { value: string | null | undefined; title?: string; testId?: string }) {
  if (!value) return <span className="text-muted-foreground">—</span>;
  return <StatusChip label={value.replace(/_/g, " ")} tone={toneOf(value)} title={title} testId={testId ?? "badge"} />;
}

export function Mono({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <span className={`font-mono text-ui-xs ${className}`}>{children}</span>;
}

export function KeyVal({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(110px,max-content)_1fr] gap-x-4 gap-y-1.5 text-ui-sm">
      {items.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0 break-words">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export interface TimelineItem { at: string; title: ReactNode; detail?: ReactNode; actor?: string; tone?: string }

/** Vertical history list (triage events, change history), oldest first. */
export function Timeline({ items, empty = "No history yet.", testId = "timeline" }: { items: TimelineItem[]; empty?: string; testId?: string }) {
  if (!items.length) return <p className="text-ui-xs text-muted-foreground">{empty}</p>;
  return (
    <ol className="relative space-y-2.5 border-l border-border pl-4" data-testid={testId}>
      {items.map((e, i) => (
        <motion.li key={`${e.at}-${i}`} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, ease: "easeOut", delay: Math.min(i, 10) * 0.04 }}
          className="relative" data-testid="timeline-event">
          <span className={`absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full ring-2 ring-card ${TONE_BG[toneOf(e.tone)]}`} aria-hidden />
          <div className="text-ui-sm font-semibold leading-snug">{e.title}</div>
          <div className="text-ui-xs text-muted-foreground" title={dateTime(e.at)}>
            {e.detail}{e.detail ? " · " : ""}{ago(e.at)}{e.actor ? ` · ${e.actor}` : ""}
          </div>
        </motion.li>
      ))}
    </ol>
  );
}
