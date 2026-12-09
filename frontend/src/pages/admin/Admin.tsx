import { Factory, KeyRound, ShieldCheck, UserMinus, UserPlus } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, KeyVal, Modal, PageHeader, SkeletonCard } from "../../components";
import { INPUT, SELECT } from "../../components/Field";
import { ActiveJobs } from "../../components/RunControls";
import { useAppState } from "../../context/AppState";
import { useToast } from "../../context/Toast";
import { useApi } from "../../hooks/useApi";
import { api, ApiError } from "../../lib/api";
import { ago, dateTime } from "../../lib/format";
import type { Envelope, Health, RoleInfo } from "../../lib/types";

interface Access extends Envelope {
  bootstrap_admins: { email: string; source: string }[]; admins: { email: string; granted_by: string; granted_at: string; reason: string }[];
  roles: { id: number; email: string; role: string; granted_by: string; granted_at: string; reason: string }[];
  audit: { id: number; at: string; actor: string; action: string; target_email: string; role: string; reason: string }[]; role_catalog: RoleInfo[];
}

export default function Admin() {
  const { can, me } = useAppState();
  const isAdmin = can("admin.roles");
  const access = useApi<Access>(isAdmin ? "/admin/access" : null);
  const health = useApi<Health>("/health");
  const toast = useToast();
  const [grant, setGrant] = useState<{ email: string; role: string; revoke: boolean } | null>(null);
  const [estate, setEstate] = useState<string | null>(null);
  return (
    <div>
      <PageHeader eyebrow="Platform" title="Admin & Demo" icon={<ShieldCheck size={18} />} meta={access.data ? access : health}
        why="Who may do what (roles granted inside the app, every grant and revoke audited, the last admin protected) and the demo controls that simulate the next ingestion load so trends and incremental windows can be shown live." />
      <ActiveJobs />
      {!isAdmin ? (
        <Card testId="not-admin"><EmptyState compact icon={<KeyRound size={22} />} title="Admins only" message={`You are ${me?.effective_role_label ?? "a viewer"}${me?.viewing_as ? " (viewing as a persona — switch back with “View as: myself”)" : ""}. Role management and demo loads need the Recon admin role.`} /></Card>
      ) : access.error && !access.data ? <ErrorState error={access.error} onRetry={access.refetch} /> : !access.data ? <SkeletonCard lines={8} /> : (
        <div className="space-y-4">
          <div className="grid gap-4 xl:grid-cols-[1.3fr_1fr]">
            <Card title="Roles" subtitle="Bootstrap admins come from the deployment (the deployer first); everyone else is granted here." testId="roles-card"
              actions={<Button size="sm" variant="primary" icon={<UserPlus size={13} />} onClick={() => setGrant({ email: "", role: "DATA_STEWARD", revoke: false })} data-testid="grant-button">Grant role</Button>}>
              <div className="mb-3 flex flex-wrap gap-2">{access.data.bootstrap_admins.map((b) => <span key={b.email} className="rounded-full border border-primary/40 bg-primary/10 px-2.5 py-0.5 text-ui-xs">{b.email} · {b.source}</span>)}</div>
              <DataTable dense testId="roles-table" rows={[...access.data.admins.map((a) => ({ id: `a-${a.email}`, email: a.email, role: "RECON_ADMIN", granted_by: a.granted_by, granted_at: a.granted_at, reason: a.reason })),
                ...access.data.roles.map((r) => ({ ...r, id: String(r.id) }))]} rowKey={(r) => r.id}
                columns={[{ key: "email", header: "User" }, { key: "role", header: "Role", render: (r) => <Badge value={r.role} /> }, { key: "granted_by", header: "Granted by", render: (r) => <span className="text-ui-xs">{r.granted_by} · {ago(r.granted_at)}</span> },
                  { key: "reason", header: "Reason", render: (r) => <span className="text-ui-xs">{r.reason}</span> },
                  { key: "_r", header: "", render: (r) => <Button size="sm" variant="ghost" icon={<UserMinus size={13} />} onClick={() => setGrant({ email: r.email, role: r.role, revoke: true })}>Revoke</Button> }]}
                empty={<EmptyState compact title="No granted roles yet" message="Every signed-in user is a Viewer until granted a role." />} />
              <div className="mt-3 grid gap-2 sm:grid-cols-2">{access.data.role_catalog.map((r) => <div key={r.role} className="rounded border border-border/60 p-2 text-ui-xs"><span className="font-bold">{r.label}</span> — {r.help}</div>)}</div>
            </Card>
            <div className="space-y-4">
              <Card title="Demo: simulate the next load" icon={<Factory size={15} />} testId="estate-card"
                subtitle="Rebuilds the simulated estate. day2 adds batch B20261209 (new / changed rows, a CDC delete, a new SAP column, fixed Salesforce casing). Then run the reconciliation to see incremental windows and trends.">
                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => setEstate("day1")} data-testid="estate-day1">Reset to day 1</Button>
                  <Button variant="primary" onClick={() => setEstate("day2")} data-testid="estate-day2">Load day 2 batch</Button>
                </div>
              </Card>
              <Card title="Health" testId="health-card">
                {health.data && <KeyVal items={[["Status", <Badge key="s" value={health.data.status === "ok" ? "PASS" : "WARNING"} />], ["Read tier", health.data.tier],
                  ["Lakebase", health.data.lakebase.ok ? `ok · ${health.data.lakebase.latency_ms} ms` : health.data.lakebase.error ?? "not configured"],
                  ["Migrations", health.data.migrations.status], ["Channels", Object.entries(health.data.channels).map(([k, v]) => `${k}: ${v}`).join(" · ")],
                  ["Jobs", `run ${health.data.jobs.recon ?? "—"} · estate ${health.data.jobs.estate ?? "—"}`], ["Version", health.data.version]]} />}
              </Card>
            </div>
          </div>
          <Card title="Access audit" subtitle="Every grant and revoke, newest first." testId="audit-card">
            <DataTable dense rows={access.data.audit} rowKey={(r) => String(r.id)} maxHeight={320}
              columns={[{ key: "at", header: "When", render: (r) => <span className="text-ui-xs" title={dateTime(r.at)}>{ago(r.at)}</span> }, { key: "actor", header: "Actor" }, { key: "action", header: "Action", render: (r) => <span className="text-ui-2xs font-bold">{r.action}</span> },
                { key: "target_email", header: "User" }, { key: "role", header: "Role" }, { key: "reason", header: "Reason", render: (r) => <span className="text-ui-xs">{r.reason}</span> }]}
              empty={<EmptyState compact title="No access changes yet" />} />
          </Card>
        </div>
      )}
      {grant && <GrantDialog init={grant} roles={access.data?.role_catalog ?? []} onClose={() => setGrant(null)} onDone={() => { setGrant(null); access.refetch(); }} />}
      {estate && (
        <EstateDialog scenario={estate} onClose={() => setEstate(null)} onDone={(id) => { setEstate(null); toast.success(`Estate ${estate} load started (run ${id})`, "≈2 minutes; then run the reconciliation."); }} />
      )}
    </div>
  );
}

function GrantDialog({ init, roles, onClose, onDone }: { init: { email: string; role: string; revoke: boolean }; roles: RoleInfo[]; onClose: () => void; onDone: () => void }) {
  const [email, setEmail] = useState(init.email);
  const [role, setRole] = useState(init.role);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true); setErr(null);
    try { await api.post(init.revoke ? "/admin/roles/revoke" : "/admin/roles", { email, role, reason }); onDone(); }
    catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} title={init.revoke ? "Revoke role" : "Grant role"} testId="grant-dialog"
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button><Button variant={init.revoke ? "danger" : "primary"} onClick={go} disabled={busy} data-testid="grant-confirm">{init.revoke ? "Revoke" : "Grant"}</Button></>}>
      <div className="space-y-3 text-ui-sm">
        <label className="block">User email<input className={`${INPUT} mt-1`} value={email} disabled={init.revoke} onChange={(e) => setEmail(e.target.value)} data-testid="grant-email" /></label>
        <label className="block">Role<select className={`${SELECT} mt-1`} value={role} disabled={init.revoke} onChange={(e) => setRole(e.target.value)} data-testid="grant-role">{roles.map((r) => <option key={r.role} value={r.role}>{r.label}</option>)}</select></label>
        <label className="block">Reason (≥ 5 characters)<input className={`${INPUT} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="grant-reason" /></label>
        {err && <p className="rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert" data-testid="grant-error">{err}</p>}
      </div>
    </Modal>
  );
}

function EstateDialog({ scenario, onClose, onDone }: { scenario: string; onClose: () => void; onDone: (runId: number) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true); setErr(null);
    try { const r = await api.post<{ job_run_id: number }>("/estate", { scenario }); onDone(r.job_run_id); }
    catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} title={`Simulate estate: ${scenario}`} testId="estate-dialog"
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button><Button variant="primary" onClick={go} disabled={busy} data-testid="estate-confirm">Start load</Button></>}>
      <p className="text-ui-sm">{scenario === "day1" ? "Rebuilds every simulated table and file with only the initial batch B20261208_0600." : "Rebuilds the estate with day 1 plus the incremental batch B20261209_0600."} Reconciliation results already recorded are kept.</p>
      {err && <p className="mt-2 rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert">{err}</p>}
    </Modal>
  );
}
