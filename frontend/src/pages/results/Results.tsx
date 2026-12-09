import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, ChevronRight, FileSearch, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonCard } from "../../components";
import { INPUT, SELECT } from "../../components/Field";
import { useApi } from "../../hooks/useApi";
import { dateTime, num } from "../../lib/format";
import { checkLabel, pairLabel, SYSTEM_LABEL, worst } from "../../lib/status";
import type { Check, Envelope, RunRow, Sample, Unit } from "../../lib/types";
import { CheckDetail } from "./CheckDetail";

interface ResultsPayload extends Envelope { runs: RunRow[]; run_id: string | null; units: Unit[]; retained: string[] }

const STATUSES = ["ALL", "FAIL", "WARNING", "PASS", "ERROR", "SKIPPED"];

export default function Results() {
  const [params, setParams] = useSearchParams();
  const runParam = params.get("run");
  const res = useApi<ResultsPayload>(runParam ? `/results?run_id=${encodeURIComponent(runParam)}` : "/results");
  const status = params.get("status") || "ALL";
  const system = params.get("system") || "ALL";
  const [q, setQ] = useState("");
  const d = res.data;
  const runId = d?.run_id ?? null;
  const samples = useApi<Envelope & { samples: Sample[] }>(runId ? `/samples?run_id=${encodeURIComponent(runId)}` : null);
  const set = (k: string, v: string | null) => {
    const n = new URLSearchParams(params);
    if (v && v !== "ALL") n.set(k, v); else n.delete(k);
    setParams(n, { replace: true });
  };
  const tree = useMemo(() => {
    const units = (d?.units ?? []).filter((u) => (system === "ALL" || u.system_id === system));
    const bySys = new Map<string, Map<string, Unit[]>>();
    for (const u of units) {
      const checks = u.checks.filter((c) => (status === "ALL" || c.status === status)
        && (!q || `${u.dataset_id} ${c.check_type} ${c.root_cause} ${c.findings.map((f) => f.column_name).join(" ")}`.toLowerCase().includes(q.toLowerCase())));
      if (!checks.length) continue;
      const m = bySys.get(u.system_id) ?? new Map<string, Unit[]>();
      m.set(u.dataset_id, [...(m.get(u.dataset_id) ?? []), { ...u, checks }]);
      bySys.set(u.system_id, m);
    }
    return [...bySys.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [d, status, system, q]);
  const systems = [...new Set((d?.units ?? []).map((u) => u.system_id))].sort();
  const run = d?.runs.find((r) => r.run_id === runId);

  return (
    <div>
      <PageHeader eyebrow="Investigate" title="Results Explorer" icon={<FileSearch size={18} />} meta={res}
        why="Drill down source → table → layer pair → check → column → record. Every check carries its metrics, thresholds, classification (match / expected / discrepancy) and an explainable root cause." />
      <Card className="mb-4 !p-3" testId="results-filters">
        <div className="flex flex-wrap items-end gap-3">
          <label className="min-w-[260px] text-ui-xs font-semibold text-muted-foreground">Run
            <select className={`${SELECT} mt-1`} value={runId ?? ""} onChange={(e) => set("run", e.target.value)} data-testid="run-select">
              {(d?.runs ?? []).map((r) => (
                <option key={r.run_id} value={r.run_id} disabled={!d?.retained.includes(r.run_id)}>
                  {r.run_id} · {dateTime(r.started_at)} · {r.mode} · {r.result ?? r.status}{d?.retained.includes(r.run_id) ? "" : " (summary only)"}
                </option>
              ))}
            </select>
          </label>
          <label className="text-ui-xs font-semibold text-muted-foreground">Source system
            <select className={`${SELECT} mt-1`} value={system} onChange={(e) => set("system", e.target.value)} data-testid="system-select">
              <option value="ALL">All sources</option>
              {systems.map((s) => <option key={s} value={s}>{SYSTEM_LABEL[s] ?? s}</option>)}
            </select>
          </label>
          <div className="text-ui-xs font-semibold text-muted-foreground">Status
            <div className="mt-1 flex gap-1">
              {STATUSES.map((s) => (
                <button key={s} type="button" aria-pressed={status === s} onClick={() => set("status", s)} data-testid={`status-filter-${s}`}
                  className={`rounded-md border px-2 py-1.5 text-ui-2xs font-bold ${status === s ? "border-primary bg-primary/15 text-foreground" : "border-border text-muted-foreground hover:text-foreground"}`}>{s}</button>
              ))}
            </div>
          </div>
          <label className="min-w-[220px] flex-1 text-ui-xs font-semibold text-muted-foreground">Search
            <span className="relative mt-1 block"><Search size={14} className="absolute left-2.5 top-2.5 text-muted-foreground" />
              <input className={`${INPUT} pl-8`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="dataset, check, column, root cause…" data-testid="results-search" /></span>
          </label>
        </div>
        {run && <p className="mt-2 text-ui-2xs text-muted-foreground">Run {run.run_id}: {run.message} · requested by {run.requested_by ?? "scheduler"} · config v{run.config_version}</p>}
      </Card>
      {res.error && !d ? <ErrorState error={res.error} onRetry={res.refetch} /> : !d ? <SkeletonCard lines={10} /> : !tree.length ? (
        <EmptyState title="Nothing matches" message="No check matches the filters for this run." />
      ) : (
        <div className="space-y-4" data-testid="results-tree">
          {tree.map(([sys, dsMap]) => (
            <Card key={sys} title={<span className="flex items-center gap-2">{SYSTEM_LABEL[sys] ?? sys}<Badge value={worst([...dsMap.values()].flat().map((u) => u.status))} /></span>} testId="system-group">
              <div className="space-y-3">
                {[...dsMap.entries()].map(([ds, units]) => (
                  <div key={ds} className="rounded-lg border border-border/70" data-testid="dataset-group">
                    <div className="flex items-center justify-between gap-2 border-b border-border/60 bg-background/30 px-3 py-2">
                      <Link to={`/datasets/${encodeURIComponent(ds)}?run=${runId}`} className="font-mono text-ui-sm font-bold hover:text-primary">{ds}</Link>
                      <span className="text-ui-2xs text-muted-foreground">{units.length} layer pair(s)</span>
                    </div>
                    {units.map((u) => <UnitBlock key={u.layer_pair} unit={u} samples={(samples.data?.samples ?? []).filter((s) => s.dataset_id === u.dataset_id && s.layer_pair === u.layer_pair)} />)}
                  </div>
                ))}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function UnitBlock({ unit, samples }: { unit: Unit; samples: Sample[] }) {
  const [open, setOpen] = useState(unit.status === "FAIL" || unit.status === "ERROR");
  return (
    <div className="border-t border-border/40 first:border-t-0" data-testid="unit-block" data-pair={unit.layer_pair}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        className="flex w-full flex-wrap items-center gap-3 px-3 py-2 text-left hover:bg-accent/40">
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <span className="min-w-[200px] text-ui-sm font-semibold">{pairLabel(unit.layer_pair)}</span>
        <Badge value={unit.status} />
        <span className="font-mono text-ui-2xs text-muted-foreground">
          {unit.right_layer ? `${num(unit.left_count)} → ${num(unit.right_count)} rows · expected ${num(unit.expected_right_count)}` : `${num(unit.left_count)} rows`}
          {" "}· window {unit.window_kind}{unit.window_batches?.length ? ` (${unit.window_batches.join(", ")})` : ""}
        </span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.25, ease: "easeInOut" }} className="overflow-hidden">
            <div className="space-y-2 px-3 pb-3">
              <p className="text-ui-2xs text-muted-foreground">{unit.left_object} {unit.right_object ? `↔ ${unit.right_object}` : ""} · {unit.window_note}{unit.attempts > 1 ? ` · ${unit.attempts} attempts` : ""}</p>
              {unit.error && <pre className="max-h-40 overflow-auto rounded bg-destructive/10 p-2 text-ui-2xs text-destructive">{unit.error}</pre>}
              {unit.checks.map((c) => <CheckRow key={`${c.check_type}-${c.rule_id}`} check={c} samples={samples.filter((s) => s.check_type === c.check_type)} />)}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function CheckRow({ check, samples }: { check: Check; samples: Sample[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-border/60 bg-card/40" data-testid="check-row" data-check={check.check_type} data-status={check.status}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="grid w-full grid-cols-[18px_160px_88px_120px_1fr] items-start gap-2 px-2.5 py-2 text-left">
        {open ? <ChevronDown size={13} className="mt-0.5" /> : <ChevronRight size={13} className="mt-0.5" />}
        <span className="text-ui-xs font-semibold">{checkLabel(check.check_type)}<span className="block font-mono text-ui-2xs text-muted-foreground">{check.rule_id}</span></span>
        <Badge value={check.status} />
        <span className="text-ui-2xs"><Badge value={check.classification} /></span>
        <span className="line-clamp-2 text-ui-xs text-muted-foreground">{check.root_cause}</span>
      </button>
      {open && <CheckDetail check={check} samples={samples} />}
    </div>
  );
}
