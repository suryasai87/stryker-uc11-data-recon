import { CheckCircle2, PlugZap, ScanSearch, Send, Wand2 } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, DataTable, EmptyState, Modal, PageHeader } from "../../components";
import { INPUT, SELECT } from "../../components/Field";
import { useAppState } from "../../context/AppState";
import { useToast } from "../../context/Toast";
import { useApi } from "../../hooks/useApi";
import { api, ApiError } from "../../lib/api";
import { ago } from "../../lib/format";
import type { ConfigPayload, Envelope, OnboardingRequest } from "../../lib/types";

const LAYERS = ["SOURCE", "LANDING", "BRONZE", "SILVER"] as const;
type Obj = { object_type: string; object_name: string; file_format?: string; batch_column?: string };
type Col = Record<string, unknown>;

export default function Onboarding() {
  const cfg = useApi<ConfigPayload>("/config");
  const reqs = useApi<Envelope & { requests: OnboardingRequest[] }>("/onboarding");
  const { can } = useAppState();
  const toast = useToast();
  const catalog = String((cfg.data?.rows.layer_object?.[0]?.object_name ?? "catalog.x.y")).split(".")[0].replace(/^\/Volumes\//, "");
  const [form, setForm] = useState({ dataset_id: "", system_id: "ADLS", business_name: "", domain: "", criticality: "HIGH", load_type: "FULL", owner_team: "", reason: "", primary_key: "" });
  const [objects, setObjects] = useState<Record<string, Obj>>(() => Object.fromEntries(LAYERS.map((l) => [l, { object_type: "TABLE", object_name: "", batch_column: "_batch_id" }])) as Record<string, Obj>);
  const [proposal, setProposal] = useState<{ columns: Col[]; unmatched: Record<string, string[]>; notes: string[] } | null>(null);
  const [schemas, setSchemas] = useState<Record<string, { name: string; type: string }[]> | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [review, setReview] = useState<{ req: OnboardingRequest; action: "approve" | "reject" } | null>(null);
  const systems = (cfg.data?.rows.source_system ?? []).map((r) => String(r.system_id));

  function example() {
    setForm({ dataset_id: "ADLS.PRICE_LIST", system_id: "ADLS", business_name: "List prices", domain: "Pricing", criticality: "HIGH", load_type: "FULL",
      owner_team: "Commercial Pricing", reason: "Pricing team needs the list-price feed reconciled before the 2027 price release", primary_key: "price_list_id, sku, customer_tier" });
    setObjects({
      SOURCE: { object_type: "FILES", object_name: `/Volumes/${catalog}/stryker_uc11_src_adls/landing_zone/price_list`, file_format: "parquet", batch_column: "batch" },
      LANDING: { object_type: "TABLE", object_name: `${catalog}.stryker_uc11_landing.adls_price_list`, batch_column: "_batch_id" },
      BRONZE: { object_type: "TABLE", object_name: `${catalog}.stryker_uc11_bronze.adls_price_list`, batch_column: "_batch_id" },
      SILVER: { object_type: "TABLE", object_name: `${catalog}.stryker_uc11_silver.price_list`, batch_column: "_batch_id" },
    });
    setProposal(null); setSchemas(null);
  }
  const body = () => ({ ...form, primary_key: form.primary_key.split(",").map((s) => s.trim()).filter(Boolean), objects,
    batch_control_object: `${catalog}.stryker_uc11_landing.batch_control` });
  async function discover() {
    setBusy(true); setErr(null);
    try {
      const r = await api.post<{ schemas: Record<string, { name: string; type: string }[]>; proposal: typeof proposal }>("/onboarding/discover", body());
      setSchemas(r.schemas); setProposal(r.proposal);
    } catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  async function submit() {
    setBusy(true); setErr(null);
    try {
      const r = await api.post<OnboardingRequest>("/onboarding", { ...body(), proposal, submit: true });
      toast.success(`Onboarding request #${r.request_id} submitted`, "A data steward approves it below; approval generates and publishes the configuration rows.");
      reqs.refetch();
    } catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  const setCol = (i: number, k: string, v: unknown) => setProposal((p) => p && { ...p, columns: p.columns.map((c, j) => (j === i ? { ...c, [k]: v } : c)) });
  return (
    <div>
      <PageHeader eyebrow="Configure" title="Onboard a Table" icon={<PlugZap size={18} />} meta={reqs}
        why="New source tables need configuration rows only — never engine code. Point at the four layer objects, let the app discover the physical schemas and propose the column mapping, adjust it, submit; a steward approves and the next run reconciles the new dataset." />
      <div className="grid gap-4 xl:grid-cols-[1.2fr_1fr]">
        <Card title="1 · Dataset" subtitle="Identity, criticality and load type." actions={<Button size="sm" icon={<Wand2 size={13} />} onClick={example} data-testid="example-button">Use the ADLS price-list example</Button>} testId="onb-dataset">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-ui-xs font-semibold">Source system<select className={`${SELECT} mt-1`} value={form.system_id} onChange={(e) => setForm({ ...form, system_id: e.target.value })}>{systems.map((s) => <option key={s}>{s}</option>)}</select></label>
            <label className="text-ui-xs font-semibold">Dataset id (SYSTEM.TABLE)<input className={`${INPUT} mt-1 font-mono`} value={form.dataset_id} onChange={(e) => setForm({ ...form, dataset_id: e.target.value })} data-testid="onb-dataset-id" /></label>
            <label className="text-ui-xs font-semibold">Business name<input className={`${INPUT} mt-1`} value={form.business_name} onChange={(e) => setForm({ ...form, business_name: e.target.value })} /></label>
            <label className="text-ui-xs font-semibold">Domain<input className={`${INPUT} mt-1`} value={form.domain} onChange={(e) => setForm({ ...form, domain: e.target.value })} /></label>
            <label className="text-ui-xs font-semibold">Criticality<select className={`${SELECT} mt-1`} value={form.criticality} onChange={(e) => setForm({ ...form, criticality: e.target.value })}>{["CRITICAL", "HIGH", "MEDIUM", "LOW"].map((s) => <option key={s}>{s}</option>)}</select></label>
            <label className="text-ui-xs font-semibold">Load type<select className={`${SELECT} mt-1`} value={form.load_type} onChange={(e) => setForm({ ...form, load_type: e.target.value })}><option>FULL</option><option>INCREMENTAL</option></select></label>
            <label className="text-ui-xs font-semibold">Owner team<input className={`${INPUT} mt-1`} value={form.owner_team} onChange={(e) => setForm({ ...form, owner_team: e.target.value })} /></label>
            <label className="text-ui-xs font-semibold">Primary key (physical names, comma separated)<input className={`${INPUT} mt-1 font-mono`} value={form.primary_key} onChange={(e) => setForm({ ...form, primary_key: e.target.value })} /></label>
            <label className="text-ui-xs font-semibold sm:col-span-2">Business reason<input className={`${INPUT} mt-1`} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} data-testid="onb-reason" /></label>
          </div>
        </Card>
        <Card title="2 · Layer objects" subtitle="Unity Catalog tables or /Volumes file folders (CSV / Parquet)." testId="onb-objects">
          <div className="space-y-2">
            {LAYERS.map((l) => (
              <div key={l} className="grid grid-cols-[80px_90px_1fr_80px] items-center gap-2">
                <span className="text-ui-2xs font-bold text-primary">{l}</span>
                <select aria-label={`${l} type`} className={SELECT} value={objects[l].object_type} onChange={(e) => setObjects({ ...objects, [l]: { ...objects[l], object_type: e.target.value } })}><option>TABLE</option><option>FILES</option></select>
                <input aria-label={`${l} object`} className={`${INPUT} font-mono text-ui-2xs`} value={objects[l].object_name} onChange={(e) => setObjects({ ...objects, [l]: { ...objects[l], object_name: e.target.value } })} />
                {objects[l].object_type === "FILES" ? (
                  <select aria-label={`${l} format`} className={SELECT} value={objects[l].file_format ?? "parquet"} onChange={(e) => setObjects({ ...objects, [l]: { ...objects[l], file_format: e.target.value } })}><option>parquet</option><option>csv</option><option>json</option></select>
                ) : <input aria-label={`${l} batch column`} className={`${INPUT} font-mono text-ui-2xs`} value={objects[l].batch_column ?? ""} onChange={(e) => setObjects({ ...objects, [l]: { ...objects[l], batch_column: e.target.value } })} title="batch column" />}
              </div>
            ))}
            <Button variant="primary" icon={<ScanSearch size={14} />} onClick={discover} disabled={busy || !can("onboarding.request")} data-testid="discover-button">Discover schemas & propose mapping</Button>
            {!can("onboarding.request") && <p className="text-ui-2xs text-muted-foreground">Needs the Data engineer role or higher.</p>}
          </div>
        </Card>
      </div>
      {err && <p className="mt-3 rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert" data-testid="onb-error">{err}</p>}
      {proposal && (
        <Card className="mt-4" title="3 · Proposed column mapping" subtitle={proposal.notes.join(" · ")} testId="onb-proposal"
          actions={<Button variant="cta" icon={<Send size={14} />} onClick={submit} disabled={busy} data-testid="onb-submit">Submit for approval</Button>}>
          {schemas && <p className="mb-2 text-ui-2xs text-muted-foreground">Discovered: {Object.entries(schemas).map(([l, c]) => `${l} ${c.length} cols`).join(" · ")}</p>}
          <DataTable dense rows={proposal.columns} rowKey={(r) => String(r.canonical_name)} maxHeight={420} testId="proposal-table"
            columns={[
              { key: "canonical_name", header: "Canonical", render: (r) => <span className="font-mono text-ui-xs font-semibold">{String(r.canonical_name)}</span> },
              { key: "canonical_type", header: "Type", render: (r) => <span className="font-mono text-ui-2xs">{String(r.canonical_type)}</span> },
              { key: "is_primary_key", header: "PK", render: (r) => <input type="checkbox" checked={!!r.is_primary_key} aria-label="primary key" onChange={(e) => setCol(proposal.columns.indexOf(r), "is_primary_key", e.target.checked)} /> },
              { key: "compare_values", header: "Compare", render: (r) => <input type="checkbox" checked={!!r.compare_values} aria-label="compare values" onChange={(e) => setCol(proposal.columns.indexOf(r), "compare_values", e.target.checked)} /> },
              ...(["src", "landing", "bronze", "silver"] as const).map((l) => ({ key: l, header: l, render: (r: Col) => <span className="font-mono text-ui-2xs">{String(r[`${l}_column`] ?? "—")}<span className="block text-muted-foreground">{String(r[`${l}_type`] ?? "")}{r[`${l}_transform`] ? ` · ${String(r[`${l}_transform`])}` : ""}</span></span> })),
            ]} />
        </Card>
      )}
      <Card className="mt-4" title="Onboarding requests" subtitle="SUBMITTED → APPROVED (config rows generated as approved change requests) → ONBOARDED (published)." testId="onb-requests">
        <DataTable rows={reqs.data?.requests ?? []} rowKey={(r) => String(r.request_id)} testId="onb-table"
          columns={[
            { key: "request_id", header: "#", mono: true }, { key: "dataset_id", header: "Dataset", mono: true },
            { key: "status", header: "Status", render: (r) => <Badge value={r.status} /> },
            { key: "requested_by", header: "Requested", render: (r) => <span className="text-ui-xs">{r.requested_by} · {ago(r.requested_at)}</span> },
            { key: "proposal", header: "Columns", render: (r) => `${r.proposal?.columns?.length ?? 0}` },
            { key: "change_ids", header: "Change requests", render: (r) => <span className="font-mono text-ui-2xs">{r.change_ids?.length ? `#${r.change_ids[0]}…#${r.change_ids[r.change_ids.length - 1]}` : "—"}</span> },
            { key: "published_version", header: "Version", render: (r) => r.published_version ? `v${r.published_version}` : "—" },
            { key: "_a", header: "", render: (r) => r.status === "SUBMITTED" ? (
              <span className="flex gap-1"><Button size="sm" variant="primary" icon={<CheckCircle2 size={13} />} disabled={!can("onboarding.approve")} onClick={() => setReview({ req: r, action: "approve" })} data-testid="onb-approve">Approve & publish</Button>
                <Button size="sm" variant="danger" disabled={!can("onboarding.approve")} onClick={() => setReview({ req: r, action: "reject" })}>Reject</Button></span>) : null },
          ]} empty={<EmptyState compact title="No onboarding requests yet" />} />
      </Card>
      {review && <ReviewDialog review={review} onClose={() => setReview(null)} onDone={() => { setReview(null); reqs.refetch(); cfg.refetch(); }} />}
    </div>
  );
}

function ReviewDialog({ review, onClose, onDone }: { review: { req: OnboardingRequest; action: "approve" | "reject" }; onClose: () => void; onDone: () => void }) {
  const { me } = useAppState();
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const own = review.req.requested_by === me?.email;
  async function go() {
    setBusy(true); setErr(null);
    try {
      const r = await api.post<{ status: string; published_version?: number }>(`/onboarding/${review.req.request_id}/${review.action}`, { reason, override_reason: override || null, publish: true });
      toast.success(`Request #${review.req.request_id} ${r.status.toLowerCase()}`, r.published_version ? `Configuration v${r.published_version} published — run the reconciliation to see ${review.req.dataset_id}.` : undefined);
      onDone();
    } catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} title={`${review.action === "approve" ? "Approve & publish" : "Reject"} onboarding #${review.req.request_id}`} subtitle={review.req.dataset_id} testId="onb-review"
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button><Button variant={review.action === "approve" ? "primary" : "danger"} onClick={go} disabled={busy} data-testid="onb-review-confirm">{review.action === "approve" ? "Approve & publish" : "Reject"}</Button></>}>
      <div className="space-y-3 text-ui-sm">
        <label className="block">Review reason (≥ 5 characters)<input className={`${INPUT} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="onb-review-reason" /></label>
        {review.action === "approve" && own && <label className="block text-warning">Four-eyes override (admins only, audited)<input className={`${INPUT} mt-1`} value={override} onChange={(e) => setOverride(e.target.value)} data-testid="onb-override" /></label>}
        {err && <p className="rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert">{err}</p>}
      </div>
    </Modal>
  );
}
