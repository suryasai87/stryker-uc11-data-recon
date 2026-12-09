import { motion } from "framer-motion";
import { Info } from "lucide-react";
import { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Skeleton } from "./Skeleton";
import { Tooltip } from "./Tooltip";

export interface KpiTileProps {
  label: string;
  /** Already formatted value. */
  value: ReactNode;
  hint?: ReactNode;
  definition?: string;
  icon?: ReactNode;
  loading?: boolean;
  /** Deep link (makes the whole tile clickable). */
  to?: string;
  tone?: "default" | "warning" | "danger" | "success" | "lava";
  testId?: string;
}

const TONE_RING: Record<NonNullable<KpiTileProps["tone"]>, string> = {
  default: "",
  warning: "border-warning/45",
  danger: "border-destructive/45",
  success: "border-success/40",
  lava: "border-db-lava/55 shadow-[0_0_24px_hsl(var(--db-lava)/0.12)]",
};
const TONE_VALUE: Record<NonNullable<KpiTileProps["tone"]>, string> = {
  default: "", warning: "text-warning", danger: "text-destructive", success: "text-success", lava: "text-db-lava",
};

/** KPI tile: label, value, hint, optional definition tooltip and deep link. */
export function KpiTile(p: KpiTileProps) {
  const tone = p.tone ?? "default";
  return (
    <motion.div whileHover={p.to ? { y: -2 } : undefined} transition={{ type: "spring", stiffness: 520, damping: 30 }}
      data-testid={p.testId ?? "kpi-tile"}
      className={`glass relative flex h-full min-h-[96px] flex-col justify-between gap-2 rounded-xl p-3.5 ${p.to ? "card-hover" : ""} ${TONE_RING[tone]}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          {p.icon && <span className="shrink-0 text-muted-foreground">{p.icon}</span>}
          {p.to ? (
            <Link to={p.to} className="line-clamp-2 text-ui-xs font-semibold uppercase leading-tight tracking-wide text-muted-foreground outline-none after:absolute after:inset-0 after:rounded-xl after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-ring">{p.label}</Link>
          ) : (
            <span className="line-clamp-2 text-ui-xs font-semibold uppercase leading-tight tracking-wide text-muted-foreground">{p.label}</span>
          )}
        </div>
        {p.definition && (
          <span className="relative z-[1]">
            <Tooltip width={280} content={p.definition}>
              <button type="button" aria-label={`Definition of ${p.label}`} className="rounded p-0.5 text-muted-foreground hover:text-foreground"
                onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}>
                <Info size={13} />
              </button>
            </Tooltip>
          </span>
        )}
      </div>
      {p.loading ? <Skeleton className="h-8 w-24" /> : (
        <div className={`num text-ui-3xl font-medium leading-none tracking-tight ${TONE_VALUE[tone]}`} data-testid="kpi-value">{p.value}</div>
      )}
      <div className="min-h-[16px] truncate text-ui-2xs text-muted-foreground">{p.hint}</div>
    </motion.div>
  );
}
