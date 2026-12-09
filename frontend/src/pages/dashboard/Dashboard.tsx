import { motion } from "framer-motion";
import { AlertOctagon, BarChart3, CheckCircle2, Clock3, Copy, ExternalLink, Gauge, LayoutDashboard, Layers, ListChecks, ShieldAlert, TriangleAlert } from "lucide-react";
import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { Link, useNavigate } from "react-router-dom";
import { AXIS, Badge, Card, DataTable, EmptyState, ErrorState, GRID, KpiTile, PageHeader, SkeletonTiles, TOOLTIP } from "../../components";
import { ActiveJobs, RunButton } from "../../components/RunControls";
import { useApi } from "../../hooks/useApi";
import { ago, dateTime, num, shortDate } from "../../lib/format";
import { checkLabel, pairShort, PAIRS, STATUS_HSL, SYSTEM_LABEL } from "../../lib/status";
import type { Health, Overview, Status } from "../../lib/types";

const CELL: Record<string, string> = {
  PASS: "bg-success/15 text-success border-success/30", WARNING: "bg-warning/15 text-warning border-warning/35",
  FAIL: "bg-destructive/15 text-destructive border-destructive/35", ERROR: "bg-twin/15 text-twin border-twin/35",
  SKIPPED: "bg-muted text-muted-foreground border-border",
};

function StatusHero({ status, label }: { status: string; label: string }) {
  const Icon = status === "PASS" ? CheckCircle2 : status === "WARNING" ? TriangleAlert : AlertOctagon;
  const tone = status === "PASS" ? "text-success" : status === "WARNING" ? "text-warning" : "text-destructive";
  return (
    <div className="flex items-center gap-3" data-testid="overall-status" data-status={status}>
      <motion.span initial={{ scale: 0.7, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ type: "spring", stiffness: 260, damping: 18 }}
        className={`grid h-14 w-14 place-items-center rounded-2xl bg-card ${tone}`}><Icon size={30} /></motion.span>
      <div>
        <div className={`text-ui-3xl font-extrabold leading-none ${tone}`}>{status}</div>
        <div className="mt-1 text-ui-xs text-muted-foreground">{label}</div>
      </div>
    </div>
  );
}

export default function Dashboard() {
  const ov = useApi<Overview>("/overview");
  const health = useApi<Health>("/health");
  const nav = useNavigate();
  const d = ov.data;
  const s = d?.latest;
  const c = s?.counts ?? {};
  const evaluated = (c.checks ?? 0) - (c.n_skipped ?? 0);
  const passRate = evaluated ? (c.n_pass ?? 0) / evaluated : null;
  const passRateText = passRate === null ? "—" : `${(passRate * 100).toFixed(1)}%`;
  const datasets = useMemo(() => (s?.by_dataset ?? []).map((x) => x.dataset_id).sort(), [s]);
  const counts = (s?.layer_counts ?? []).map((l) => ({ ...l, name: l.dataset_id.replace(/^[A-Z]+\./, "") }));
  const trend = (d?.trend ?? []).map((t) => ({ ...t, label: `${shortDate(t.started_at)} · ${t.run_id.slice(-4)}`, pass_pct: t.pass_rate }));
  const dashboardUrl = health.data?.dashboard_url ?? null;
  const overall = (s?.run?.result as Status) || "PASS";

  return (
    <div>
      <PageHeader eyebrow="Overview" title="Reconciliation Dashboard" icon={<LayoutDashboard size={18} />} meta={ov}
        why="Is the data that reached Silver complete and correct? Overall Pass / Warning / Fail of the latest run, counts across every layer, the discrepancies that matter and how they trend."
        actions={<>
          {dashboardUrl && <a className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-ui-sm font-semibold hover:bg-accent" data-testid="aibi-link"
            href={dashboardUrl} target="_blank" rel="noreferrer"><BarChart3 size={14} />AI/BI dashboard<ExternalLink size={12} /></a>}
          <RunButton datasets={datasets} onStarted={() => ov.refetch()} />
        </>} />
      <ActiveJobs onFinished={() => ov.refetch()} />
      {ov.error && !d ? <ErrorState error={ov.error} onRetry={ov.refetch} /> : !d ? <SkeletonTiles count={6} /> : !d.has_runs ? (
        <EmptyState icon={<ListChecks size={26} />} title="No reconciliation run yet" message="Run the reconciliation workflow to see results here." action={<RunButton datasets={datasets} />} />
      ) : (
        <div className="space-y-5">
          <div className="grid gap-3 lg:grid-cols-[minmax(260px,1.1fr)_repeat(5,minmax(0,1fr))]">
            <Card className="!p-4" testId="hero">
              <StatusHero status={overall} label={`Run ${s?.run?.run_id} · ${s?.run?.trigger_type ?? ""} · mode ${s?.run?.mode ?? "auto"} · config v${s?.run?.config_version ?? "?"}`} />
              <div className="mt-3 text-ui-xs text-muted-foreground">Finished {ago(s?.run?.ended_at)} ({dateTime(s?.run?.ended_at)}) · execution {s?.run?.status}</div>
            </Card>
            <KpiTile label="Checks evaluated" value={num(evaluated)} hint={`pass rate ${passRateText} · ${c.units ?? 0} units · ${c.datasets ?? 0} datasets`} icon={<ListChecks size={14} />} testId="kpi-checks" />
            <KpiTile label="Failed" value={num(c.n_fail)} tone={c.n_fail ? "danger" : "success"} hint={`${c.n_error ?? 0} errored`} icon={<AlertOctagon size={14} />} to="/results?status=FAIL" testId="kpi-fail" />
            <KpiTile label="Warnings" value={num(c.n_warning)} tone={c.n_warning ? "warning" : "default"} hint="within fail threshold" icon={<TriangleAlert size={14} />} to="/results?status=WARNING" testId="kpi-warn" />
            <KpiTile label="Expected differences" value={num(c.n_expected)} hint="explained by filters / dedupe / CDC / rejects" icon={<ShieldAlert size={14} />}
              definition="Checks whose raw difference is fully explained by configured expected-difference rules — classified EXPECTED, not failures." testId="kpi-expected" />
            <KpiTile label="Last successful run" value={d.last_success?.run ? ago(d.last_success.run) : "—"} hint={d.last_success?.run ? dateTime(d.last_success.run) : "no completed run"} icon={<Clock3 size={14} />}
              definition="Newest run whose workflow completed (every layer-pair task produced results)." testId="kpi-last-success" />
          </div>

          <div className="grid gap-3 md:grid-cols-5" data-testid="source-tiles">
            {(s?.by_source ?? []).map((src, i) => (
              <motion.button key={src.system_id} type="button" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, delay: i * 0.05 }}
                onClick={() => nav(`/results?system=${src.system_id}`)} className="glass card-hover rounded-xl p-3 text-left" data-testid="source-tile">
                <div className="flex items-center justify-between"><span className="text-ui-sm font-bold">{SYSTEM_LABEL[src.system_id] ?? src.system_id}</span><Badge value={src.status} /></div>
                <div className="mt-2 flex gap-3 font-mono text-ui-xs">
                  <span className="text-success">{src.n_pass} pass</span><span className="text-warning">{src.n_warning} warn</span><span className="text-destructive">{src.n_fail} fail</span>
                </div>
                <div className="mt-1 text-ui-2xs text-muted-foreground">{src.datasets} dataset(s)</div>
              </motion.button>
            ))}
          </div>

          <Card title="Status by dataset and layer pair" icon={<Gauge size={15} />} subtitle="Worst check per reconciliation unit. Click a cell to drill into the dataset → column → record." testId="matrix">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-ui-sm">
                <thead><tr className="text-left text-ui-xs text-muted-foreground"><th className="py-1.5 pr-3">Dataset</th>{PAIRS.map((p) => <th key={p.code} className="px-1 py-1.5 text-center">{p.short}</th>)}<th className="px-2 text-right">Checks</th></tr></thead>
                <tbody>
                  {(s?.by_dataset ?? []).map((ds) => (
                    <tr key={ds.dataset_id} className="border-t border-border/60">
                      <td className="py-1.5 pr-3"><Link to={`/datasets/${encodeURIComponent(ds.dataset_id)}`} className="font-mono text-ui-xs font-semibold hover:text-primary">{ds.dataset_id}</Link></td>
                      {PAIRS.map((p) => {
                        const cell = ds.pairs[p.code];
                        return (
                          <td key={p.code} className="px-1 py-1">
                            {cell ? (
                              <Link to={`/datasets/${encodeURIComponent(ds.dataset_id)}?pair=${p.code}`} data-testid="matrix-cell" data-status={cell.status}
                                className={`block rounded-md border px-2 py-1 text-center text-ui-2xs font-bold ${CELL[cell.status] ?? CELL.SKIPPED}`}
                                title={`${p.label}: ${cell.status}${cell.unexplained_diff ? ` · unexplained ${cell.unexplained_diff}` : ""}${cell.classification === "EXPECTED_DIFFERENCE" ? " · expected differences" : ""}`}>
                                {cell.status}{cell.classification === "EXPECTED_DIFFERENCE" && cell.status === "PASS" ? " ✓" : ""}
                              </Link>
                            ) : <span className="block text-center text-muted-foreground">—</span>}
                          </td>
                        );
                      })}
                      <td className="px-2 text-right font-mono text-ui-xs"><span className="text-success">{ds.n_pass}</span>/<span className="text-warning">{ds.n_warning}</span>/<span className="text-destructive">{ds.n_fail}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-ui-2xs text-muted-foreground">✓ = passed with expected (explained) differences. Checks column = pass / warning / fail.</p>
          </Card>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Record counts across Source, Landing, Bronze, Silver" icon={<Layers size={15} />} subtitle="Rows in the reconciliation window of the latest run." testId="layer-counts">
              <div className="h-[280px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={counts} margin={{ top: 4, right: 8, bottom: 4, left: -12 }}>
                    <CartesianGrid {...GRID} />
                    <XAxis dataKey="name" {...AXIS} interval={0} />
                    <YAxis {...AXIS} allowDecimals={false} />
                    <RTooltip {...TOOLTIP} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="source" name="Source" fill="hsl(var(--info))" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="landing" name="Landing" fill="hsl(var(--db-orange))" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="bronze" name="Bronze" fill="hsl(var(--warning))" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="silver" name="Silver" fill="hsl(var(--primary))" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <DataTable dense rows={counts} rowKey={(r) => r.dataset_id} maxHeight={220} testId="count-table"
                columns={[
                  { key: "dataset_id", header: "Dataset", mono: true },
                  { key: "window_kind", header: "Window", render: (r) => <span className="text-ui-2xs">{r.window_kind}</span> },
                  ...(["SRC_LND", "LND_BRZ", "BRZ_SLV", "SRC_SLV"] as const).map((p) => ({
                    key: p, header: pairShort(p), align: "right" as const, sortValue: (r: typeof counts[number]) => r.unexplained[p] ?? 0,
                    render: (r: typeof counts[number]) => { const v = r.unexplained[p]; return <span className={`font-mono ${v ? "font-bold text-destructive" : "text-muted-foreground"}`}>{v === null || v === undefined ? "—" : v > 0 ? `+${v}` : v}</span>; },
                  })),
                ]} />
              <p className="mt-1 text-ui-2xs text-muted-foreground">Unexplained count mismatch per pair = actual right − expected right after expected-difference rules.</p>
            </Card>
            <Card title="Historical reconciliation trend" icon={<BarChart3 size={15} />} subtitle="Checks per run by status, and the pass rate." testId="trend">
              <div className="h-[300px]">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={trend} margin={{ top: 4, right: 8, bottom: 4, left: -12 }}>
                    <CartesianGrid {...GRID} />
                    <XAxis dataKey="label" {...AXIS} />
                    <YAxis yAxisId="n" {...AXIS} allowDecimals={false} />
                    <YAxis yAxisId="p" orientation="right" {...AXIS} domain={[0, 100]} unit="%" />
                    <RTooltip {...TOOLTIP} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar yAxisId="n" dataKey="n_pass" name="Pass" stackId="s" fill={STATUS_HSL.PASS} />
                    <Bar yAxisId="n" dataKey="n_warning" name="Warning" stackId="s" fill={STATUS_HSL.WARNING} />
                    <Bar yAxisId="n" dataKey="n_fail" name="Fail" stackId="s" fill={STATUS_HSL.FAIL} />
                    <Bar yAxisId="n" dataKey="n_error" name="Error" stackId="s" fill={STATUS_HSL.ERROR} />
                    <Line yAxisId="p" dataKey="pass_pct" name="Pass rate %" stroke="hsl(var(--foreground))" strokeWidth={2} dot />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <div className="mt-1 flex flex-wrap gap-2 text-ui-2xs text-muted-foreground">
                {(d.trend ?? []).slice(-6).map((t) => <span key={t.run_id} className="rounded border border-border px-1.5 py-0.5 font-mono">{t.run_id.slice(-6)} {t.mode} · v{t.config_version} · {t.result}</span>)}
              </div>
            </Card>
          </div>

          <Card title="Failed validations & exceptions" icon={<AlertOctagon size={15} />} subtitle="Worst first. The root cause is the engine's explainable suggestion; stewards confirm it in Failure Triage." testId="top-issues">
            <DataTable rows={s?.top_issues ?? []} rowKey={(r, i) => `${r.dataset_id}-${r.layer_pair}-${r.check_type}-${i}`} maxHeight={420}
              onRowClick={(r) => nav(`/datasets/${encodeURIComponent(r.dataset_id)}?pair=${r.layer_pair}&check=${r.check_type}`)}
              columns={[
                { key: "status", header: "Status", render: (r) => <Badge value={r.status} /> },
                { key: "severity", header: "Severity", render: (r) => <Badge value={r.severity} /> },
                { key: "dataset_id", header: "Dataset", mono: true },
                { key: "layer_pair", header: "Pair", render: (r) => pairShort(r.layer_pair) },
                { key: "check_type", header: "Check", render: (r) => checkLabel(r.check_type) },
                { key: "observed", header: "Observed", align: "right", mono: true },
                { key: "root_cause", header: "Root cause", render: (r) => <span className="line-clamp-2 text-ui-xs">{r.root_cause}</span> },
              ]} empty={<EmptyState compact title="No failures or warnings" message="Every check passed in the latest run." />} />
          </Card>

          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="Schema & data-type mismatches" subtitle="Column-level findings (incl. case-only names)." testId="schema-diffs">
              <DataTable dense rows={s?.schema_diffs ?? []} rowKey={(r, i) => `${r.dataset_id}-${r.column_name}-${i}`} maxHeight={300}
                columns={[{ key: "dataset_id", header: "Dataset", mono: true }, { key: "finding", header: "Finding", render: (r) => <span className="text-ui-2xs font-semibold">{r.finding}</span> },
                  { key: "column_name", header: "Column", mono: true }, { key: "level", header: "Level", render: (r) => <Badge value={r.level} /> },
                  { key: "right_value", header: "Actual", render: (r) => <span className="font-mono text-ui-2xs">{r.right_value ?? "—"}</span> }]}
                empty={<EmptyState compact title="No schema drift" />} />
            </Card>
            <Card title="Duplicates in Silver" subtitle="Exact and primary / business key duplicates." testId="duplicates">
              <DataTable dense rows={(s?.duplicates ?? []).filter((x) => x.groups > 0)} rowKey={(r, i) => `${r.dataset_id}-${r.key_type}-${i}`} maxHeight={300}
                columns={[{ key: "dataset_id", header: "Dataset", mono: true }, { key: "key_type", header: "Key" }, { key: "groups", header: "Groups", align: "right", mono: true },
                  { key: "surplus_rows", header: "Surplus", align: "right", mono: true }, { key: "status", header: "Status", render: (r) => <Badge value={r.status} /> }]}
                empty={<EmptyState compact title="No duplicates in Silver" />} />
            </Card>
            <Card title="Missing & mismatched records" subtitle="Key and column-level reconciliation." testId="record-issues">
              <DataTable dense rows={s?.record_issues ?? []} rowKey={(r, i) => `${r.dataset_id}-${r.layer_pair}-${r.check_type}-${i}`} maxHeight={300}
                columns={[{ key: "dataset_id", header: "Dataset", mono: true }, { key: "layer_pair", header: "Pair", render: (r) => pairShort(r.layer_pair) },
                  { key: "missing", header: "Missing", align: "right", mono: true }, { key: "extra", header: "Extra", align: "right", mono: true },
                  { key: "rejected", header: "Rejected", align: "right", mono: true }, { key: "mismatched", header: "Mismatch", align: "right", mono: true }]}
                empty={<EmptyState compact title="No missing or mismatched records" />} />
            </Card>
          </div>
          <p className="flex items-center gap-1.5 text-ui-2xs text-muted-foreground"><Copy size={11} />Run {s?.run?.run_id} · {s?.run?.message}</p>
        </div>
      )}
    </div>
  );
}

