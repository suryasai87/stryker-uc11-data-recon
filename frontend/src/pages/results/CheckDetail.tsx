import { Badge, DataTable, KeyVal } from "../../components";
import type { Check, Sample } from "../../lib/types";

const METRIC_LABEL: Record<string, string> = {
  left_count: "Left rows", right_count: "Right rows", expected_right_count: "Expected right rows", unexplained_diff: "Unexplained difference",
  raw_diff: "Raw difference", in_flight_excluded: "In-flight keys excluded", rejected_count: "Rejected records", rejected_pct: "Rejected %",
  max_reject_pct: "Reject tolerance %", left_keys: "Left keys", right_keys: "Right keys", missing_count: "Missing on right",
  extra_count: "Additional on right", extra_removed_by_expected_rule: "Additional despite an expected rule", joined_rows: "Joined rows",
  mismatched_rows: "Mismatched rows", buckets: "Hash buckets", mismatched_buckets: "Differing buckets", drilldown_pct: "Rows drilled (%)",
  missing_rows: "Rows without counterpart", duplicate_keys: "Duplicated keys", duplicate_groups: "Duplicate groups", surplus_rows: "Surplus rows",
  nulls_introduced: "Values that became NULL", null_cells: "NULL cells", columns_checked: "Columns checked", scope: "Scope", rows: "Rows",
};

function fmt(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** One check expanded: thresholds, metrics, expected-rule explanations, column findings and record samples. */
export function CheckDetail({ check, samples }: { check: Check; samples: Sample[] }) {
  const m = check.metrics ?? {};
  const expl = (m.explanations as { id: string; kind: string; side: string; removed: number; effect: string | null; note: string | null; description: string }[] | undefined) ?? [];
  const shown = Object.entries(m).filter(([k, v]) => METRIC_LABEL[k] && v !== null && v !== undefined && !(Array.isArray(v) && !v.length));
  return (
    <div className="space-y-3 border-t border-border/50 px-3 pb-3 pt-2" data-testid="check-detail">
      <p className="text-ui-sm leading-relaxed">{check.root_cause}</p>
      <div className="grid gap-4 lg:grid-cols-2">
        <KeyVal items={[
          ["Severity", <Badge key="s" value={check.severity} />],
          ["Observed", `${check.observed}${check.threshold_unit === "PCT" ? " %" : ""}`],
          ["Thresholds", `warn > ${check.warn_threshold ?? "—"} · fail > ${check.fail_threshold ?? "—"} (${check.threshold_unit})`],
          ["Duration", `${check.duration_ms} ms`],
        ]} />
        <KeyVal items={shown.slice(0, 10).map(([k, v]) => [METRIC_LABEL[k], fmt(v)] as [string, string])} />
      </div>
      {expl.length > 0 && (
        <div>
          <div className="mb-1 text-ui-xs font-bold">Expected-difference rules applied</div>
          <ul className="space-y-1 text-ui-xs">
            {expl.map((e) => (
              <li key={`${e.id}-${e.side}`} className="rounded border border-border/60 px-2 py-1">
                <span className="font-mono font-semibold">{e.id}</span> · {e.kind} ({e.side.toLowerCase()} side) — {e.effect ?? e.note} <span className="text-muted-foreground">· {e.description}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {check.findings.length > 0 && (
        <div>
          <div className="mb-1 text-ui-xs font-bold">Column-level findings</div>
          <DataTable dense rows={check.findings} rowKey={(r, i) => `${r.column_name}-${i}`} maxHeight={240} testId="findings-table"
            columns={[
              { key: "column_name", header: "Column", mono: true }, { key: "finding", header: "Finding" },
              { key: "level", header: "Level", render: (r) => <Badge value={r.level} /> },
              { key: "left_value", header: "Expected / left", mono: true }, { key: "right_value", header: "Actual / right", mono: true },
              { key: "affected", header: "Affected", align: "right", mono: true }, { key: "detail", header: "Detail", render: (r) => <span className="text-ui-xs">{r.detail}</span> },
            ]} />
        </div>
      )}
      {samples.length > 0 && (
        <div>
          <div className="mb-1 text-ui-xs font-bold">Record-level samples</div>
          <DataTable dense rows={samples} rowKey={(r, i) => `${r.record_key}-${r.column_name}-${i}`} maxHeight={240} testId="samples-table"
            columns={[
              { key: "issue", header: "Issue", render: (r) => <span className="text-ui-2xs font-semibold">{r.issue}</span> },
              { key: "record_key", header: "Record key", mono: true }, { key: "column_name", header: "Column", mono: true },
              { key: "left_value", header: "Left", mono: true }, { key: "right_value", header: "Right", mono: true },
              { key: "batch_id", header: "Batch", mono: true },
            ]} />
        </div>
      )}
    </div>
  );
}
