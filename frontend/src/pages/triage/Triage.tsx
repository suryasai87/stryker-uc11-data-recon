import { AlarmClock, CheckCheck, ClipboardCheck, MessageSquare, ShieldQuestion, UserPlus } from "lucide-react";
import { useMemo, useState } from "react";
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, KeyVal, Modal, PageHeader, SideDrawer, SkeletonCard, Timeline } from "../../components";
import { INPUT, SELECT } from "../../components/Field";
import { useAppState } from "../../context/AppState";
import { useToast } from "../../context/Toast";
import { useApi } from "../../hooks/useApi";
import { api, ApiError } from "../../lib/api";
import { ago, dateTime } from "../../lib/format";
import { checkLabel, pairLabel, pairShort } from "../../lib/status";
import type { Envelope, Sample, TriageEvent, TriageItem } from "../../lib/types";

const FILTERS = ["OPEN_ALL", "OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED", "ACCEPTED_EXPECTED", "ALL"] as const;
const LABEL: Record<string, string> = { OPEN_ALL: "All open", ALL: "Everything" };

export default function Triage() {
  const list = useApi<Envelope & { items: TriageItem[] }>("/triage", { pollMs: 30000 });
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("OPEN_ALL");
  const [open, setOpen] = useState<number | null>(null);
  const items = useMemo(() => (list.data?.items ?? []).filter((i) =>
    filter === "ALL" ? true : filter === "OPEN_ALL" ? ["OPEN", "ACKNOWLEDGED", "IN_PROGRESS"].includes(i.status) : i.status === filter), [list.data, filter]);
  const counts = (s: string) => (list.data?.items ?? []).filter((i) => (s === "OPEN_ALL" ? ["OPEN", "ACKNOWLEDGED", "IN_PROGRESS"].includes(i.status) : s === "ALL" || i.status === s)).length;
  const overdue = (list.data?.items ?? []).filter((i) => i.overdue).length;
  return (
    <div>
      <PageHeader eyebrow="Investigate" title="Failure Triage" icon={<ClipboardCheck size={18} />} meta={list}
        why="Every failed check becomes an owned, SLA-tracked item. The engine suggests the root cause; a data steward approves, overrides or rejects it, and legitimate differences become approved expected-difference rules." />
      <div className="mb-3 flex flex-wrap items-center gap-1.5">
        {FILTERS.map((f) => (
          <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)} data-testid={`triage-filter-${f}`}
            className={`rounded-full border px-3 py-1 text-ui-xs font-semibold ${filter === f ? "border-primary bg-primary/15" : "border-border text-muted-foreground"}`}>
            {LABEL[f] ?? f.replace(/_/g, " ")} <span className="font-mono text-ui-2xs">{counts(f)}</span>
          </button>
        ))}
        {overdue > 0 && <span className="ml-2 inline-flex items-center gap-1 text-ui-xs font-semibold text-destructive"><AlarmClock size={13} />{overdue} past SLA</span>}
      </div>
      {list.error && !list.data ? <ErrorState error={list.error} onRetry={list.refetch} /> : !list.data ? <SkeletonCard lines={8} /> : (
        <Card testId="triage-card">
          <DataTable rows={items} rowKey={(r) => String(r.triage_id)} onRowClick={(r) => setOpen(r.triage_id)} testId="triage-table" maxHeight={560}
            columns={[
              { key: "triage_id", header: "#", mono: true },
              { key: "severity", header: "Severity", render: (r) => <Badge value={r.severity} /> },
              { key: "status", header: "Status", render: (r) => <Badge value={r.status} /> },
              { key: "dataset_id", header: "Dataset", mono: true },
              { key: "layer_pair", header: "Pair", render: (r) => pairShort(r.layer_pair) },
              { key: "check_type", header: "Check", render: (r) => checkLabel(r.check_type) },
              { key: "owner", header: "Owner", render: (r) => <span className="text-ui-xs">{r.owner ?? "unassigned"}</span> },
              { key: "sla_due_at", header: "SLA", render: (r) => <span className={`text-ui-xs ${r.overdue ? "font-bold text-destructive" : ""}`} title={dateTime(r.sla_due_at)}>{r.status === "RESOLVED" || r.status === "ACCEPTED_EXPECTED" ? "—" : r.overdue ? `overdue ${ago(r.sla_due_at)}` : `due ${ago(r.sla_due_at)}`}</span> },
              { key: "root_cause_decision", header: "Root cause", render: (r) => <Badge value={r.root_cause_decision} /> },
              { key: "occurrences", header: "Seen", align: "right", mono: true },
              { key: "recheck", header: "Re-check", render: (r) => <span className="text-ui-2xs text-muted-foreground">{r.recheck ?? ""}</span> },
            ]} empty={<EmptyState compact title="Nothing to triage" message="No item matches this filter." />} />
        </Card>
      )}
      <TriageDrawer id={open} onClose={() => setOpen(null)} onChanged={list.refetch} />
    </div>
  );
}

type Dialog = null | "assign" | "status" | "comment" | "decide" | "expected";

function TriageDrawer({ id, onClose, onChanged }: { id: number | null; onClose: () => void; onChanged: () => void }) {
  const det = useApi<Envelope & { item: TriageItem | null; events: TriageEvent[] }>(id ? `/triage/${id}` : null);
  const { can, me } = useAppState();
  const toast = useToast();
  const [dialog, setDialog] = useState<Dialog>(null);
  const it = det.data?.item;
  async function act(path: string, body: Record<string, unknown>, ok: string) {
    try {
      await api.post(`/triage/${id}/${path}`, { ...body, row_version: it?.row_version });
      toast.success(ok);
      setDialog(null);
      det.refetch();
      onChanged();
    } catch (e) {
      toast.fromError(e, "The action was not saved");
      throw e;
    }
  }
  return (
    <SideDrawer open={!!id} onClose={onClose} width={780} testId="triage-drawer"
      title={it ? `#${it.triage_id} · ${it.dataset_id} · ${checkLabel(it.check_type)}` : "Triage item"} subtitle={it ? pairLabel(it.layer_pair) : ""}>
      {!det.data ? <SkeletonCard lines={8} /> : !it ? <EmptyState compact title="Not found" /> : (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2"><Badge value={it.severity} /><Badge value={it.status} />{it.overdue && <Badge value="OVERDUE" />}</div>
          <KeyVal items={[["Owner", it.owner ?? "unassigned"], ["SLA due", `${dateTime(it.sla_due_at)} (${ago(it.sla_due_at)})`], ["First / last seen", `run ${it.first_seen_run} / ${it.last_seen_run} · ${it.occurrences}×`],
            ["Last check status", it.last_check_status], ["Re-check", it.recheck ?? "—"], ["Rule", it.rule_id], ["Resolution", it.resolution ?? "—"]]} />
          <Card title="Root cause" icon={<ShieldQuestion size={15} />} className="!bg-background/30" testId="root-cause-card"
            subtitle="Engine suggestion → steward decision (approve / override / reject). Every decision is recorded.">
            <p className="text-ui-sm leading-relaxed" data-testid="engine-root-cause">{it.engine_root_cause}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-ui-xs">Decision: <Badge value={it.root_cause_decision} testId="rc-decision" />{it.final_root_cause && it.root_cause_decision === "OVERRIDDEN" && <span className="text-muted-foreground">Corrected: {it.final_root_cause}</span>}</div>
          </Card>
          <div className="flex flex-wrap gap-2" data-testid="triage-actions">
            <Button size="sm" variant="primary" icon={<CheckCheck size={13} />} disabled={!can("triage.ack") || it.status !== "OPEN"} onClick={() => act("ack", {}, "Acknowledged")} data-testid="ack">Acknowledge</Button>
            <Button size="sm" icon={<UserPlus size={13} />} disabled={!can("triage.manage")} onClick={() => setDialog("assign")} data-testid="assign">Assign</Button>
            <Button size="sm" disabled={!can("triage.manage")} onClick={() => setDialog("status")} data-testid="change-status">Change status</Button>
            <Button size="sm" icon={<MessageSquare size={13} />} disabled={!can("triage.comment")} onClick={() => setDialog("comment")} data-testid="comment">Comment</Button>
            <Button size="sm" disabled={!can("triage.decide")} onClick={() => setDialog("decide")} data-testid="decide">Decide root cause</Button>
            <Button size="sm" variant="secondary" disabled={!can("triage.decide") || !["OPEN", "ACKNOWLEDGED", "IN_PROGRESS"].includes(it.status)} onClick={() => setDialog("expected")} data-testid="accept-expected">Accept as expected…</Button>
          </div>
          {!can("triage.ack") && <p className="text-ui-2xs text-muted-foreground">You are {me?.effective_role_label} — triage actions need the Source owner role or higher.</p>}
          {(it.samples ?? []).length > 0 && (
            <div>
              <div className="mb-1 text-ui-sm font-bold">Sample records</div>
              <DataTable dense rows={(it.samples ?? []) as Sample[]} rowKey={(r, i) => `${r.record_key}-${i}`} maxHeight={220}
                columns={[{ key: "issue", header: "Issue" }, { key: "record_key", header: "Key", mono: true }, { key: "column_name", header: "Column", mono: true },
                  { key: "left_value", header: "Left", mono: true }, { key: "right_value", header: "Right", mono: true }]} />
            </div>
          )}
          <div>
            <div className="mb-2 text-ui-sm font-bold">History</div>
            <Timeline testId="triage-history" items={det.data.events.map((e) => ({
              at: e.at, actor: e.actor, tone: e.event === "CREATED" || e.event === "REOPENED" ? "FAIL" : e.event === "RECHECK" ? (e.to_value ?? "") : e.event === "ESCALATION" ? "CRITICAL" : e.to_value ?? "INFO",
              title: `${e.event.replace(/_/g, " ")}${e.from_value || e.to_value ? `: ${e.from_value ?? "—"} → ${e.to_value ?? "—"}` : ""}`, detail: e.comment ?? undefined,
            }))} />
          </div>
          <ActionDialog kind={dialog} item={it} onClose={() => setDialog(null)} act={act} />
        </div>
      )}
    </SideDrawer>
  );
}

function ActionDialog({ kind, item, onClose, act }: { kind: Dialog; item: TriageItem; onClose: () => void; act: (p: string, b: Record<string, unknown>, ok: string) => Promise<void> }) {
  const [text, setText] = useState("");
  const [text2, setText2] = useState("");
  const [choice, setChoice] = useState("");
  const [params, setParams] = useState("{}");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!kind) return null;
  const run = async () => {
    setBusy(true); setErr(null);
    try {
      if (kind === "assign") await act("assign", { owner: text, comment: text2 }, `Assigned to ${text}`);
      if (kind === "status") await act("status", { status: choice || "IN_PROGRESS", comment: text }, "Status changed");
      if (kind === "comment") await act("comment", { comment: text }, "Comment added");
      if (kind === "decide") await act("root_cause", { decision: choice || "APPROVED", reason: text, root_cause: text2 }, "Root-cause decision recorded");
      if (kind === "expected") {
        let p: unknown;
        try { p = JSON.parse(params || "{}"); } catch { setErr("Parameters must be valid JSON"); setBusy(false); return; }
        await act("accept-expected", { kind: choice || "FILTER", params: p, reason: text, layer_pair: item.layer_pair, side: text2 || "LEFT" }, "Expected-difference change request raised");
      }
    } catch (e) {
      setErr(e instanceof ApiError ? e.detail : String(e));
    } finally {
      setBusy(false);
    }
  };
  const title = { assign: "Assign owner", status: "Change status", comment: "Add comment", decide: "Decide the root cause", expected: "Accept as an expected difference" }[kind];
  return (
    <Modal open onClose={onClose} title={title} busy={busy} testId="triage-dialog"
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button><Button variant="primary" onClick={run} disabled={busy} data-testid="triage-dialog-confirm">Save</Button></>}>
      <div className="space-y-3 text-ui-sm">
        {kind === "assign" && <>
          <label className="block">Owner email<input className={`${INPUT} mt-1`} value={text} onChange={(e) => setText(e.target.value)} placeholder="name@company.com" data-testid="owner-input" /></label>
          <label className="block">Note (optional)<input className={`${INPUT} mt-1`} value={text2} onChange={(e) => setText2(e.target.value)} /></label>
        </>}
        {kind === "status" && <>
          <label className="block">New status<select className={`${SELECT} mt-1`} value={choice} onChange={(e) => setChoice(e.target.value)} data-testid="status-select">
            <option value="IN_PROGRESS">IN PROGRESS</option><option value="ACKNOWLEDGED">ACKNOWLEDGED</option><option value="RESOLVED">RESOLVED</option><option value="OPEN">OPEN (reopen)</option></select></label>
          <label className="block">Comment / resolution note (≥ 5 characters)<textarea className={`${INPUT} mt-1 h-20`} value={text} onChange={(e) => setText(e.target.value)} data-testid="status-comment" /></label>
        </>}
        {kind === "comment" && <label className="block">Comment<textarea className={`${INPUT} mt-1 h-24`} value={text} onChange={(e) => setText(e.target.value)} data-testid="comment-input" /></label>}
        {kind === "decide" && <>
          <p className="rounded border border-border/60 bg-background/40 p-2 text-ui-xs">{item.engine_root_cause}</p>
          <label className="block">Decision<select className={`${SELECT} mt-1`} value={choice} onChange={(e) => setChoice(e.target.value)} data-testid="decision-select">
            <option value="APPROVED">Approve the engine's root cause</option><option value="OVERRIDDEN">Override with a corrected root cause</option><option value="REJECTED">Reject (wrong diagnosis)</option></select></label>
          {choice === "OVERRIDDEN" && <label className="block">Corrected root cause (≥ 10 characters)<textarea className={`${INPUT} mt-1 h-20`} value={text2} onChange={(e) => setText2(e.target.value)} data-testid="corrected-input" /></label>}
          <label className="block">Reason (≥ 5 characters)<input className={`${INPUT} mt-1`} value={text} onChange={(e) => setText(e.target.value)} data-testid="decision-reason" /></label>
        </>}
        {kind === "expected" && <>
          <p className="text-ui-xs text-muted-foreground">Raises a SUBMITTED change request for an expected-difference rule on {item.dataset_id} · {pairLabel(item.layer_pair)}. It takes effect once a steward approves and publishes it; this item is marked ACCEPTED_EXPECTED.</p>
          <label className="block">Kind<select className={`${SELECT} mt-1`} value={choice} onChange={(e) => setChoice(e.target.value)} data-testid="expected-kind">
            {["FILTER", "DEDUPE", "CDC_DELETE", "REJECTS", "IGNORE_COLUMNS"].map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
          <label className="block">Side<select className={`${SELECT} mt-1`} value={text2} onChange={(e) => setText2(e.target.value)}><option value="LEFT">LEFT (derive the expected right side)</option><option value="RIGHT">RIGHT (normalise the right side)</option></select></label>
          <label className="block">Parameters (JSON), e.g. {"{\"predicate\": \"account_type = 'Prospect'\"}"} or {"{\"columns\": [\"ZZUDI_DI\"]}"}<textarea className={`${INPUT} mt-1 h-16 font-mono`} value={params} onChange={(e) => setParams(e.target.value)} data-testid="expected-params" /></label>
          <label className="block">Business justification (≥ 10 characters)<textarea className={`${INPUT} mt-1 h-16`} value={text} onChange={(e) => setText(e.target.value)} data-testid="expected-reason" /></label>
        </>}
        {err && <p className="rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert" data-testid="triage-error">{err}</p>}
      </div>
    </Modal>
  );
}
