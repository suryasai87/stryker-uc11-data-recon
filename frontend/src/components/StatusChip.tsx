import type { ReactNode } from "react";
import type { Tone } from "../lib/status";

export type { Tone };

export const TONE_CLASS: Record<Tone, string> = {
  success: "bg-success/12 text-success border-success/35",
  warning: "bg-warning/12 text-warning border-warning/40",
  danger: "bg-destructive/12 text-destructive border-destructive/40",
  info: "bg-info/12 text-info border-info/35",
  neutral: "bg-muted text-muted-foreground border-border",
  twin: "bg-twin/15 text-twin border-twin/40",
  primary: "bg-primary/12 text-primary border-primary/40",
  lava: "bg-db-lava/15 text-db-lava border-db-lava/45",
};

export const TONE_TEXT: Record<Tone, string> = {
  success: "text-success", warning: "text-warning", danger: "text-destructive", info: "text-info",
  neutral: "text-muted-foreground", twin: "text-twin", primary: "text-primary", lava: "text-db-lava",
};

export const TONE_BG: Record<Tone, string> = {
  success: "bg-success", warning: "bg-warning", danger: "bg-destructive", info: "bg-info",
  neutral: "bg-muted-foreground", twin: "bg-twin", primary: "bg-primary", lava: "bg-db-lava",
};

/** Small status chip. `pulse` animates it (live states such as PENDING / DISPATCHING). */
export function StatusChip({ label, tone = "neutral", title, pulse = false, className = "", testId = "status-chip", icon }: {
  label: string;
  tone?: Tone;
  title?: string;
  pulse?: boolean;
  className?: string;
  testId?: string;
  icon?: ReactNode;
}) {
  return (
    <span data-testid={testId} data-tone={tone} title={title}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-px text-ui-2xs font-bold uppercase tracking-wide ${TONE_CLASS[tone]} ${pulse ? "pulse-soft" : ""} ${className}`}>
      {icon}
      {label}
    </span>
  );
}
