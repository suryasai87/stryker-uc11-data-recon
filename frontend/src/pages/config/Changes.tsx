import { GitPullRequestArrow, Rocket, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, Modal, PageHeader, SkeletonCard } from "../../components";
import { INPUT } from "../../components/Field";
import { useAppState } from "../../context/AppState";
import { useToast } from "../../context/Toast";
import { useApi } from "../../hooks/useApi";
import { api, ApiError } from "../../lib/api";
import { ago, dateTime } from "../../lib/format";
import type { ConfigChange, Envelope, Publication } from "../../lib/types";

interface Preview extends Envelope { problems: string[]; approved_changes: { change_id: number; entity: string; entity_key: string; op: string }[]; current_version: number | null; next_version: number | null; row_counts: Record<string, number>; checksum: string | null }
type Act = { change: ConfigChange; action: "approve" | "reject" | "submit" | "withdraw" } | null;

export default function Changes() {
  const ch = useApi<Envelope & { changes: ConfigChange[]; publications: Publication[] }>("/config/changes");
  const pv = useApi<Preview>("/config/publish/preview");
  const { can, me } = useAppState();
  const toast = useToast();
  const [act, setAct] = useState<Act>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [sel, setSel] = useState<ConfigChange | null>(null);
  const refresh = () => { ch.refetch(); pv.refetch(); };
  const open = (ch.data?.changes ?? []).filter((c) => ["DRAFT", "SUBMITTED", "APPROVED"].includes(c.status));
  const closed = (ch.data?.changes ?? []).filter((c) => !["DRAFT", "SUBMITTED", "APPROVED"].includes(c.status));
  const cols = [
    { key: "change_id", header: "#", mono: true },
    { key: "status", header: "Status", render: (r: ConfigChange) => <Badge value={r.status} /> },
    { key: "entity", header: "Entity" }, { key: "entity_key", header: "Key", mono: true },
    { key: "op", header: "Op" }, { key: "source", header: "Source", render: (r: ConfigChange) => <span className="text-ui-2xs">{r.source}{r.source_ref ? ` #${r.source_ref}` : ""}</span> },
    { key: "requested_by", header: "Requested by", render: (r: ConfigChange) => <span className="text-ui-xs">{r.requested_by}<span className="block text-muted-foreground">{ago(r.requested_at)}</span></span> },
    { key: "reason", header: "Reason", render: (r: ConfigChange) => <span className="line-clamp-2 text-ui-xs">{r.reason}</span> },
    { key: "reviewed_by", header: "Reviewed", render: (r: ConfigChange) => r.reviewed_by ? <span className="text-ui-xs">{r.reviewed_by}{r.override_reason ? " (override)" : ""}<span className="block text-muted-foreground">{r.review_reason}</span></span> : "—" },
    { key: "published_version", header: "Version", render: (r: ConfigChange) => r.published_version ? `v${r.published_version}` : "—" },
    { key: "_a", header: "", render: (r: ConfigChange) => (
      <span className="flex flex-wrap gap-1" onClick={(e) => e.stopPropagation()}>
        {r.status === "DRAFT" && <Button size="sm" disabled={!can("config.draft")} onClick={() => setAct({ change: r, action: "submit" })}>Submit</Button>}
        {r.status === "SUBMITTED" && <Button size="sm" variant="primary" disabled={!can("config.approve")} onClick={() => setAct({ change: r, action: "approve" })} data-testid="approve-change">Approve</Button>}
        {["SUBMITTED", "DRAFT"].includes(r.status) && <Button size="sm" variant="danger" disabled={!can("config.approve")} onClick={() => setAct({ change: r, action: "reject" })}>Reject</Button>}
        {["SUBMITTED", "DRAFT"].includes(r.status) && r.requested_by === me?.email && <Button size="sm" onClick={() => setAct({ change: r, action: "withdraw" })}>Withdraw</Button>}
      </span>) },
  ];
  return (
    <div>
      <PageHeader eyebrow="Configure" title="Change Requests & Publishing" icon={<GitPullRequestArrow size={18} />} meta={ch}
        why="Configuration is governed: every edit is a change request with a reason; a data steward (not the requester) approves or rejects it; approved changes are validated as a whole and published as a new, versioned configuration the engine executes."
        actions={<Button variant="cta" icon={<Rocket size={14} />} disabled={!can("config.publish") || !(pv.data?.approved_changes.length)} onClick={() => setPublishOpen(true)} data-testid="publish-button">
          Publish v{pv.data?.next_version ?? "?"} ({pv.data?.approved_changes.length ?? 0} approved)</Button>} />
      {ch.error && !ch.data ? <ErrorState error={ch.error} onRetry={ch.refetch} /> : !ch.data ? <SkeletonCard lines={8} /> : (
        <div className="space-y-4">
          {pv.data && pv.data.problems.length > 0 && (
            <Card title="Publish blocked — the configuration does not validate" testId="publish-problems">
              <ul className="list-disc space-y-0.5 pl-5 text-ui-xs text-destructive">{pv.data.problems.slice(0, 12).map((p) => <li key={p}>{p}</li>)}</ul>
            </Card>
          )}
          <Card title="Open requests" subtitle="DRAFT → SUBMITTED → APPROVED (applied to the authoring copy) → PUBLISHED." testId="open-changes">
            <DataTable rows={open} rowKey={(r) => String(r.change_id)} columns={cols} onRowClick={setSel} testId="changes-table"
              empty={<EmptyState compact title="No open change requests" message="Edit a row in Metadata & Rules or onboard a table." />} />
          </Card>
          <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
            <Card title="History" subtitle="Published, rejected and withdrawn requests (before / after kept on each)." testId="closed-changes">
              <DataTable dense rows={closed} rowKey={(r) => String(r.change_id)} columns={cols.slice(0, -1)} onRowClick={setSel} maxHeight={360} />
            </Card>
            <Card title="Published versions" icon={<ShieldCheck size={15} />} subtitle="The engine runs the newest version; each run stores the snapshot it executed." testId="publications">
              <ul className="space-y-2">
                {ch.data.publications.map((p) => (
                  <li key={p.version} className="rounded-lg border border-border/60 p-2 text-ui-xs" data-testid="publication">
                    <div className="flex items-center justify-between"><span className="font-mono text-ui-sm font-bold">v{p.version}</span><Badge value={p.status} /></div>
                    <div className="text-muted-foreground">{dateTime(p.published_at)} · {p.published_by}</div>
                    <div>{p.notes}</div>
                    <div className="font-mono text-ui-2xs text-muted-foreground">{Object.entries(p.row_counts ?? {}).map(([k, v]) => `${k.replace("cfg_", "")} ${v}`).join(" · ")}{p.change_ids?.length ? ` · changes #${p.change_ids.join(", #")}` : ""}</div>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </div>
      )}
      {act && <ActDialog act={act} onClose={() => setAct(null)} onDone={() => { setAct(null); refresh(); }} />}
      {publishOpen && pv.data && <PublishDialog preview={pv.data} onClose={() => setPublishOpen(false)} onDone={(v) => { setPublishOpen(false); toast.success(`Published configuration v${v}`, "The next reconciliation run executes it."); refresh(); }} />}
      <Modal open={!!sel} onClose={() => setSel(null)} title={sel ? `Change #${sel.change_id} · ${sel.entity} ${sel.entity_key}` : ""} width={760} testId="change-detail">
        {sel && <Diff before={sel.before} after={sel.payload} op={sel.op} />}
      </Modal>
    </div>
  );
}

function Diff({ before, after, op }: { before: Record<string, unknown> | null; after: Record<string, unknown>; op: string }) {
  const keys = [...new Set([...Object.keys(after ?? {}), ...Object.keys(before ?? {})])].filter((k) => !["row_version", "row_status"].includes(k));
  return (
    <table className="w-full text-ui-xs" data-testid="change-diff">
      <thead><tr className="text-left text-muted-foreground"><th className="py-1">Field</th><th>Before</th><th>{op === "RETIRE" ? "Retire" : "After"}</th></tr></thead>
      <tbody>{keys.map((k) => {
        const b = before?.[k], a = after?.[k];
        const changed = JSON.stringify(b ?? null) !== JSON.stringify(a ?? null) && op !== "RETIRE";
        return <tr key={k} className={`border-t border-border/40 ${changed ? "bg-warning/10" : ""}`}><td className="py-1 font-mono">{k}</td><td className="font-mono text-muted-foreground">{b === undefined || b === null ? "—" : String(b)}</td><td className="font-mono">{a === undefined || a === null ? "—" : String(a)}</td></tr>;
      })}</tbody>
    </table>
  );
}

function ActDialog({ act, onClose, onDone }: { act: NonNullable<Act>; onClose: () => void; onDone: () => void }) {
  const { me } = useAppState();
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const own = act.change.requested_by === me?.email;
  async function go() {
    setBusy(true); setErr(null);
    try {
      await api.post(`/config/changes/${act.change.change_id}/${act.action}`, { reason, override_reason: override || null });
      onDone();
    } catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} title={`${act.action[0].toUpperCase()}${act.action.slice(1)} change #${act.change.change_id}`} testId="change-action"
      subtitle={`${act.change.entity} ${act.change.entity_key} · requested by ${act.change.requested_by}`}
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button><Button variant={act.action === "reject" ? "danger" : "primary"} onClick={go} disabled={busy} data-testid="change-action-confirm">{act.action}</Button></>}>
      <div className="space-y-3 text-ui-sm">
        <p className="text-ui-xs text-muted-foreground">{act.change.reason}</p>
        {["approve", "reject"].includes(act.action) && <label className="block">Review reason (≥ 5 characters)<input className={`${INPUT} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="review-reason" /></label>}
        {act.action === "approve" && own && (
          <label className="block text-warning">Four-eyes rule: you raised this request. App admins may approve it with an override reason (audited).
            <input className={`${INPUT} mt-1`} value={override} onChange={(e) => setOverride(e.target.value)} data-testid="override-reason" /></label>
        )}
        {err && <p className="rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert" data-testid="change-error">{err}</p>}
      </div>
    </Modal>
  );
}

function PublishDialog({ preview, onClose, onDone }: { preview: Preview; onClose: () => void; onDone: (v: number) => void }) {
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true); setErr(null);
    try { const r = await api.post<{ version: number }>("/config/publish", { notes }); onDone(r.version); }
    catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} title={`Publish configuration v${preview.next_version}`} testId="publish-dialog"
      subtitle="Validates the whole configuration, overwrites the Delta cfg_* tables and writes the cfg_version commit marker last."
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button><Button variant="cta" icon={<Rocket size={14} />} onClick={go} disabled={busy || preview.problems.length > 0} data-testid="publish-confirm">Publish</Button></>}>
      <div className="space-y-2 text-ui-sm">
        <div className="text-ui-xs">Approved changes: {preview.approved_changes.map((c) => `#${c.change_id} ${c.entity} ${c.entity_key}`).join(" · ")}</div>
        <div className="font-mono text-ui-2xs text-muted-foreground">{Object.entries(preview.row_counts).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>
        <label className="block">Publication note (≥ 5 characters)<input className={`${INPUT} mt-1`} value={notes} onChange={(e) => setNotes(e.target.value)} data-testid="publish-notes" /></label>
        {err && <p className="rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert">{err}</p>}
      </div>
    </Modal>
  );
}
