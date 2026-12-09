import { Loader2, Play, RefreshCw } from "lucide-react";
import { useState } from "react";
import { useAppState } from "../context/AppState";
import { useToast } from "../context/Toast";
import { useApi } from "../hooks/useApi";
import { api, ApiError } from "../lib/api";
import type { JobsStatus } from "../lib/types";
import { Modal } from "./Overlay";
import { Button, Segmented } from "./ui";

/** "Run reconciliation" button + modal (mode, datasets). The app SP triggers the Workflows job (CAN_MANAGE_RUN). */
export function RunButton({ datasets, onStarted, size = "md" }: { datasets: string[]; onStarted?: () => void; size?: "sm" | "md" }) {
  const { can } = useAppState();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"auto" | "full">("auto");
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const allowed = can("run.trigger");
  async function start() {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post<{ job_run_id: number }>("/runs", { mode, datasets: picked });
      toast.success(`Reconciliation run ${r.job_run_id} started`, "Results appear here when the workflow finishes (≈3 min).");
      setOpen(false);
      onStarted?.();
    } catch (e) {
      setErr(e instanceof ApiError ? e.detail : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button variant="cta" size={size} icon={<Play size={14} />} disabled={!allowed} data-testid="run-button"
        title={allowed ? "Trigger the reconciliation workflow" : "Needs the Data engineer role or higher"} onClick={() => setOpen(true)}>
        Run reconciliation
      </Button>
      <Modal open={open} onClose={() => !busy && setOpen(false)} title="Run reconciliation" busy={busy} testId="run-modal"
        subtitle="Triggers the serverless Databricks Workflows job on demand (the daily schedule stays paused in this workspace)."
        footer={<>
          <Button onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
          <Button variant="primary" onClick={start} disabled={busy} data-testid="run-confirm" icon={busy ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}>Start run</Button>
        </>}>
        <div className="space-y-4">
          <div>
            <div className="mb-1.5 text-ui-xs font-semibold text-muted-foreground">Comparison mode</div>
            <Segmented label="Mode" value={mode} onChange={setMode} options={[
              { value: "auto", label: "Auto (incremental where configured)" }, { value: "full", label: "Full comparison" }]} />
            <p className="mt-1.5 text-ui-xs text-muted-foreground">
              {mode === "auto" ? "INCREMENTAL datasets compare only the batches newer than each pair's watermark; FULL datasets compare their latest snapshot."
                : "Every dataset compares all batches (source bounded by the newest extraction watermark) — use for periodic full reconciliation."}
            </p>
          </div>
          <div>
            <div className="mb-1.5 text-ui-xs font-semibold text-muted-foreground">Datasets (none selected = all active)</div>
            <div className="flex flex-wrap gap-1.5">
              {datasets.map((d) => {
                const on = picked.includes(d);
                return (
                  <button key={d} type="button" aria-pressed={on} onClick={() => setPicked((p) => (on ? p.filter((x) => x !== d) : [...p, d]))}
                    className={`rounded-full border px-2.5 py-1 font-mono text-ui-2xs ${on ? "border-primary bg-primary/15 text-foreground" : "border-border text-muted-foreground"}`}>{d}</button>
                );
              })}
            </div>
          </div>
          {err && <p className="rounded-lg border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert" data-testid="run-error">{err}</p>}
        </div>
      </Modal>
    </>
  );
}

/** Live job banner: shows running reconciliation / estate jobs (polls while something is active). */
export function ActiveJobs({ onFinished }: { onFinished?: () => void }) {
  const jobs = useApi<JobsStatus>("/jobs", { pollMs: 10000 });
  const [wasActive, setWasActive] = useState(false);
  const active = [...(jobs.data?.recon ?? []), ...(jobs.data?.estate ?? [])].filter((r) => r.life_cycle_state && ["PENDING", "QUEUED", "RUNNING", "BLOCKED", "TERMINATING"].includes(r.life_cycle_state));
  if (active.length && !wasActive) setWasActive(true);
  if (!active.length && wasActive) {
    setWasActive(false);
    onFinished?.();
  }
  if (!active.length) return null;
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-info/40 bg-info/10 px-4 py-2.5 text-ui-sm" data-testid="active-jobs" role="status">
      <RefreshCw size={15} className="animate-spin text-info" />
      {active.map((r) => (
        <span key={r.run_id}>
          {r.job_id === jobs.data?.recon[0]?.job_id ? "Reconciliation" : "Estate load"} run{" "}
          {r.run_page_url ? <a className="font-mono text-primary hover:underline" href={r.run_page_url} target="_blank" rel="noreferrer">{r.run_id}</a> : <span className="font-mono">{r.run_id}</span>}
          {" "}is {r.life_cycle_state?.toLowerCase()}{r.parameters?.mode ? ` (mode ${r.parameters.mode}${r.parameters.scenario ? `, ${r.parameters.scenario}` : ""})` : r.parameters?.scenario ? ` (${r.parameters.scenario})` : ""}
        </span>
      ))}
    </div>
  );
}
