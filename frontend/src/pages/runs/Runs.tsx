import { CheckCircle2, ExternalLink, FlaskConical, History, ListTree, Timer } from "lucide-react";
import { useState } from "react";
import { Badge, Card, DataTable, EmptyState, ErrorState, KeyVal, PageHeader, SideDrawer, SkeletonCard } from "../../components";
import { ActiveJobs, RunButton } from "../../components/RunControls";
import { useApi } from "../../hooks/useApi";
import { dateTime, num } from "../../lib/format";
import { checkLabel, pairShort } from "../../lib/status";
import type { Envelope, JobsStatus, RunRow, Unit } from "../../lib/types";

interface RunsPayload extends Envelope { runs: RunRow[]; jobs: JobsStatus }
interface RunDetail extends Envelope { run: RunRow | null; units: Unit[]; audit: { task_key: string; layer_pair: string | null; event: string; status: string; started_at: string; ended_at: string; datasets_ok: number; datasets_error: number; retries: number; message: string }[]; alerts: { alert_id: string; severity: string; title: string; message: string }[] }
interface Planted extends Envelope { defects: { defect_id: string; dataset_id: string; layer_pair: string; check_type: string; expected_status: string; scenario: string; description: string; actual_status: string | null; evidence_run: string | null; result: string }[]; detected: number; total: number }

export default function Runs() {
  const runs = useApi<RunsPayload>("/runs");
  const planted = useApi<Planted>("/planted");
  const marks = useApi<Envelope & { watermarks: { dataset_id: string; layer_pair: string; last_batch_id: string; last_watermark: string | null; last_run_id: string; updated_at: string }[] }>("/watermarks");
  const datasets = useApi<Envelope & { datasets: { dataset_id: string }[] }>("/datasets");
  const [open, setOpen] = useState<string | null>(null);
  const refresh = () => { runs.refetch(); planted.refetch(); marks.refetch(); };
  return (
    <div>
      <PageHeader eyebrow="Investigate" title="Runs & History" icon={<History size={18} />} meta={runs}
        why="Every scheduled and on-demand execution of the reconciliation workflow, with per-task audit (attempts, retries, exceptions), the incremental watermarks and the planted-defect test oracle."
        actions={<RunButton datasets={(datasets.data?.datasets ?? []).map((d) => d.dataset_id)} onStarted={refresh} />} />
      <ActiveJobs onFinished={refresh} />
      {runs.error && !runs.data ? <ErrorState error={runs.error} onRetry={runs.refetch} /> : !runs.data ? <SkeletonCard lines={8} /> : (
        <div className="space-y-4">
          <Card title="Reconciliation runs" icon={<ListTree size={15} />} subtitle="Full run history (recon_run). Click a run for its tasks, alerts and units." testId="runs-card">
            <DataTable rows={runs.data.runs} rowKey={(r) => r.run_id} onRowClick={(r) => setOpen(r.run_id)} testId="runs-table" maxHeight={420}
              columns={[
                { key: "run_id", header: "Run", mono: true },
                { key: "started_at", header: "Started", format: "datetime" },
                { key: "trigger_type", header: "Trigger" },
                { key: "requested_by", header: "Requested by", render: (r) => <span className="text-ui-xs">{r.requested_by ?? "—"}</span> },
                { key: "mode", header: "Mode" }, { key: "config_version", header: "Config", render: (r) => `v${r.config_version}` },
                { key: "status", header: "Execution", render: (r) => <Badge value={r.status} /> },
                { key: "result", header: "Result", render: (r) => <Badge value={r.result} /> },
                { key: "checks", header: "Pass / warn / fail / err", render: (r) => <span className="font-mono text-ui-xs"><span className="text-success">{r.n_pass}</span> / <span className="text-warning">{r.n_warning}</span> / <span className="text-destructive">{r.n_fail}</span> / {r.n_error}</span> },
                { key: "n_expected", header: "Expected", align: "right", mono: true },
              ]} empty={<EmptyState compact title="No runs yet" />} />
          </Card>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Workflow jobs" icon={<Timer size={15} />} subtitle="Live state from the Jobs API; who triggered what from Lakebase." testId="jobs-card">
              <DataTable dense rows={[...runs.data.jobs.recon.map((r) => ({ ...r, kind: "Reconciliation" })), ...runs.data.jobs.estate.map((r) => ({ ...r, kind: "Estate load" }))]}
                rowKey={(r) => String(r.run_id)} maxHeight={300}
                columns={[
                  { key: "kind", header: "Job" },
                  { key: "run_id", header: "Run", render: (r) => r.run_page_url ? <a href={r.run_page_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-ui-xs text-primary hover:underline">{r.run_id}<ExternalLink size={11} /></a> : <span className="font-mono">{r.run_id}</span> },
                  { key: "life_cycle_state", header: "State", render: (r) => <Badge value={r.result_state ?? r.life_cycle_state} /> },
                  { key: "parameters", header: "Parameters", render: (r) => <span className="font-mono text-ui-2xs">{Object.entries(r.parameters ?? {}).filter(([k]) => ["mode", "scenario", "trigger_type", "datasets"].includes(k)).map(([k, v]) => `${k}=${v}`).join(" ")}</span> },
                ]} />
            </Card>
            <Card title="Planted-defect test oracle" icon={<FlaskConical size={15} />} testId="oracle-card"
              subtitle={planted.data ? `${planted.data.detected} of ${planted.data.total} planted discrepancies reported with the expected status (latest full comparison).` : "Loading…"}>
              <DataTable dense rows={planted.data?.defects ?? []} rowKey={(r) => r.defect_id} maxHeight={300} testId="oracle-table"
                columns={[
                  { key: "defect_id", header: "Defect", mono: true }, { key: "dataset_id", header: "Dataset", mono: true },
                  { key: "check_type", header: "Check", render: (r) => <span className="text-ui-xs">{pairShort(r.layer_pair)} · {checkLabel(r.check_type)}</span> },
                  { key: "expected_status", header: "Expected", render: (r) => <Badge value={r.expected_status} /> },
                  { key: "actual_status", header: "Actual", render: (r) => <Badge value={r.actual_status} /> },
                  { key: "result", header: "Result", render: (r) => <Badge value={r.result} /> },
                  { key: "description", header: "What was planted", render: (r) => <span className="text-ui-2xs">{r.description}</span> },
                ]} />
            </Card>
          </div>
          <Card title="Incremental watermarks" icon={<CheckCircle2 size={15} />} subtitle="The last batch each dataset × layer pair reconciled; the next incremental window starts after it." testId="watermarks">
            <DataTable dense rows={marks.data?.watermarks ?? []} rowKey={(r) => `${r.dataset_id}-${r.layer_pair}`} maxHeight={300}
              columns={[{ key: "dataset_id", header: "Dataset", mono: true }, { key: "layer_pair", header: "Pair", render: (r) => pairShort(r.layer_pair) },
                { key: "last_batch_id", header: "Last batch", mono: true }, { key: "last_watermark", header: "Extraction watermark", mono: true },
                { key: "last_run_id", header: "Advanced by run", mono: true }, { key: "updated_at", header: "Updated", format: "datetime" }]} />
          </Card>
        </div>
      )}
      <RunDrawer runId={open} onClose={() => setOpen(null)} />
    </div>
  );
}

function RunDrawer({ runId, onClose }: { runId: string | null; onClose: () => void }) {
  const det = useApi<RunDetail>(runId ? `/runs/${encodeURIComponent(runId)}` : null);
  const r = det.data?.run;
  return (
    <SideDrawer open={!!runId} onClose={onClose} title={`Run ${runId ?? ""}`} subtitle={r?.message ?? ""} width={760} testId="run-drawer">
      {!det.data ? <SkeletonCard lines={6} /> : !r ? <EmptyState compact title="Run not found" /> : (
        <div className="space-y-4">
          <KeyVal items={[["Started", dateTime(r.started_at)], ["Ended", dateTime(r.ended_at)], ["Trigger", `${r.trigger_type} · ${r.requested_by ?? "scheduler"}`],
            ["Mode / config", `${r.mode} · v${r.config_version}`], ["Execution", <Badge key="e" value={r.status} />], ["Result", <Badge key="r" value={r.result} />],
            ["Units / checks", `${num(r.units)} / ${num(r.checks)}`]]} />
          <div>
            <div className="mb-1 text-ui-sm font-bold">Task audit (attempts, retries, exceptions)</div>
            <DataTable dense rows={det.data.audit} rowKey={(a, i) => `${a.task_key}-${i}`} testId="audit-table"
              columns={[{ key: "task_key", header: "Task", mono: true }, { key: "event", header: "Event" }, { key: "status", header: "Status", render: (a) => <Badge value={a.status === "OK" ? "PASS" : a.status} /> },
                { key: "datasets_ok", header: "OK", align: "right", mono: true }, { key: "datasets_error", header: "Err", align: "right", mono: true }, { key: "retries", header: "Retries", align: "right", mono: true },
                { key: "message", header: "Message", render: (a) => <span className="line-clamp-3 text-ui-2xs">{a.message}</span> }]} />
          </div>
          <div>
            <div className="mb-1 text-ui-sm font-bold">Alerts raised ({det.data.alerts.length})</div>
            <ul className="space-y-1">{det.data.alerts.map((a) => <li key={a.alert_id} className="rounded border border-border/60 p-2 text-ui-xs"><Badge value={a.severity} /> <span className="font-semibold">{a.title}</span><p className="mt-1 text-muted-foreground">{a.message}</p></li>)}</ul>
          </div>
          <div>
            <div className="mb-1 text-ui-sm font-bold">Units ({det.data.units.length})</div>
            <DataTable dense rows={det.data.units} rowKey={(u) => `${u.dataset_id}-${u.layer_pair}`} maxHeight={320}
              columns={[{ key: "dataset_id", header: "Dataset", mono: true }, { key: "layer_pair", header: "Pair", render: (u) => pairShort(u.layer_pair) }, { key: "status", header: "Status", render: (u) => <Badge value={u.status} /> },
                { key: "window_kind", header: "Window" }, { key: "left_count", header: "Left", align: "right", mono: true }, { key: "right_count", header: "Right", align: "right", mono: true }, { key: "attempts", header: "Attempts", align: "right", mono: true }]} />
          </div>
        </div>
      )}
    </SideDrawer>
  );
}
