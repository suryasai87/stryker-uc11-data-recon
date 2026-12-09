import { BookOpen, Pencil, Plus, Settings2, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, DataTable, ErrorState, Modal, PageHeader, SkeletonCard, Tabs } from "../../components";
import { INPUT, SELECT } from "../../components/Field";
import { useAppState } from "../../context/AppState";
import { useToast } from "../../context/Toast";
import { useApi } from "../../hooks/useApi";
import { api, ApiError } from "../../lib/api";
import type { Catalogue, ConfigPayload, ConfigRow, EntityMeta } from "../../lib/types";

const ORDER = ["source_system", "dataset", "layer_object", "column_map", "rule", "expected_rule"] as const;
type Tab = (typeof ORDER)[number] | "catalogue";
const SHOWN: Record<string, string[]> = {
  source_system: ["system_id", "system_name", "system_type", "connector", "naming_convention", "owner_team", "is_active"],
  dataset: ["dataset_id", "system_id", "business_name", "domain", "criticality", "load_type", "hash_buckets", "max_attempts", "is_active"],
  layer_object: ["dataset_id", "layer", "object_type", "object_name", "batch_column", "watermark_column", "cdc_op_column", "order_column", "row_filter"],
  column_map: ["dataset_id", "canonical_name", "canonical_type", "is_primary_key", "is_business_key", "src_column", "landing_column", "bronze_column", "silver_column", "compare_values"],
  rule: ["rule_id", "dataset_id", "layer_pair", "check_type", "severity", "warn_threshold", "fail_threshold", "threshold_unit", "params", "is_active"],
  expected_rule: ["expected_id", "dataset_id", "layer_pair", "kind", "side", "params", "description", "is_active"],
};

export default function Config() {
  const cfg = useApi<ConfigPayload>("/config");
  const cat = useApi<Catalogue>("/config/catalogue");
  const [tab, setTab] = useState<Tab>("dataset");
  const [ds, setDs] = useState("ALL");
  const [edit, setEdit] = useState<{ entity: string; row: ConfigRow | null; op: "UPSERT" | "RETIRE" } | null>(null);
  const { can } = useAppState();
  const d = cfg.data;
  const meta = tab !== "catalogue" ? d?.entities[tab] : undefined;
  const rows = useMemo(() => (d && tab !== "catalogue" ? (d.rows[tab] ?? []).filter((r) => ds === "ALL" || !("dataset_id" in r) || r.dataset_id === ds || r.dataset_id === "*") : []), [d, tab, ds]);
  const datasets = (d?.rows.dataset ?? []).map((r) => String(r.dataset_id));
  const pending = d?.pending ?? {};
  return (
    <div>
      <PageHeader eyebrow="Configure" title="Metadata & Rules" icon={<Settings2 size={18} />} meta={cfg}
        why="The framework is 100% configuration-driven: source systems, datasets, the four layer objects, column mappings with per-layer normalisation, the rule catalogue with thresholds and the expected-difference rules. Edits become change requests; approved changes are published as a new version."
        actions={<Link to="/changes" className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-ui-sm font-semibold hover:bg-accent" data-testid="pending-link">
          Change requests · {(pending.DRAFT ?? 0) + (pending.SUBMITTED ?? 0)} open · {pending.APPROVED ?? 0} to publish</Link>} />
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <Tabs label="Configuration entity" value={tab} onChange={setTab}
          tabs={[...ORDER.map((e) => ({ value: e as Tab, label: d?.entities[e]?.label ?? e, count: d?.rows[e]?.length ?? null, testId: `tab-${e}` })),
            { value: "catalogue" as Tab, label: "Rule catalogue", testId: "tab-catalogue" }]} />
        <div className="flex items-center gap-2">
          {tab !== "catalogue" && tab !== "source_system" && (
            <select aria-label="Dataset filter" className={SELECT} value={ds} onChange={(e) => setDs(e.target.value)} data-testid="config-dataset-filter">
              <option value="ALL">All datasets</option>{datasets.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          )}
          {tab !== "catalogue" && <Button variant="primary" size="sm" icon={<Plus size={13} />} disabled={!can("config.draft") || !d?.authoring} onClick={() => setEdit({ entity: tab, row: null, op: "UPSERT" })} data-testid="new-row">New</Button>}
        </div>
      </div>
      {cfg.error && !d ? <ErrorState error={cfg.error} onRetry={cfg.refetch} /> : !d ? <SkeletonCard lines={10} /> : tab === "catalogue" ? <CatalogueView cat={cat.data} /> : meta && (
        <Card title={meta.label} subtitle={meta.comment} testId="config-table-card">
          {!d.authoring && <p className="mb-2 rounded border border-warning/40 bg-warning/10 p-2 text-ui-xs text-warning">Showing the published copy (read-only) — the authoring store is unavailable.</p>}
          <DataTable rows={rows} rowKey={(r) => meta.keys.map((k) => String(r[k])).join("|")} maxHeight={600} testId="config-table"
            columns={[
              ...SHOWN[tab].map((c) => ({ key: c, header: c.replace(/_/g, " "), render: (r: ConfigRow) => cell(r[c]) })),
              { key: "row_status", header: "State", render: (r: ConfigRow) => <span className="flex flex-col gap-0.5"><Badge value={r.row_status === "RETIRED" ? "RETIRED" : r.published_version ? "PUBLISHED" : "APPROVED"} title={r.published_version ? `in published v${r.published_version}` : "approved, not yet published"} />{r.published_version ? <span className="font-mono text-ui-2xs text-muted-foreground">v{r.published_version}</span> : null}</span> },
              { key: "_edit", header: "", render: (r: ConfigRow) => (
                <span className="flex gap-1">
                  <button type="button" aria-label="Edit" title="Edit (creates a change request)" disabled={!can("config.draft") || !d.authoring} className="rounded p-1 hover:bg-accent disabled:opacity-30" onClick={(e) => { e.stopPropagation(); setEdit({ entity: tab, row: r, op: "UPSERT" }); }} data-testid="edit-row"><Pencil size={13} /></button>
                  <button type="button" aria-label="Retire" title="Retire (creates a change request)" disabled={!can("config.draft") || !d.authoring || r.row_status === "RETIRED"} className="rounded p-1 hover:bg-accent disabled:opacity-30" onClick={(e) => { e.stopPropagation(); setEdit({ entity: tab, row: r, op: "RETIRE" }); }}><Trash2 size={13} /></button>
                </span>) },
            ]} />
        </Card>
      )}
      {edit && d && <EditDialog meta={d.entities[edit.entity]} row={edit.row} op={edit.op} onClose={() => setEdit(null)} onDone={() => { setEdit(null); cfg.refetch(); }} />}
    </div>
  );
}

function cell(v: unknown) {
  if (v === null || v === undefined || v === "") return <span className="text-muted-foreground">—</span>;
  if (typeof v === "boolean") return <span className={v ? "text-success" : "text-muted-foreground"}>{v ? "yes" : "no"}</span>;
  const s = String(v);
  return <span className={`font-mono text-ui-2xs ${s.length > 40 ? "line-clamp-2 break-all" : ""}`} title={s}>{s}</span>;
}

function EditDialog({ meta, row, op, onClose, onDone }: { meta: EntityMeta; row: ConfigRow | null; op: "UPSERT" | "RETIRE"; onClose: () => void; onDone: () => void }) {
  const [vals, setVals] = useState<Record<string, unknown>>(() => Object.fromEntries(meta.columns.map((c) => [c.name, row?.[c.name] ?? (c.type === "bool" ? false : "")])));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  async function save(submit: boolean) {
    setBusy(true); setErr(null);
    try {
      const payload = op === "RETIRE" ? Object.fromEntries(meta.keys.map((k) => [k, vals[k]])) : vals;
      const ch = await api.post<{ change_id: number; status: string }>("/config/changes", { entity: meta.name, op, payload, reason, submit });
      toast.success(`Change request #${ch.change_id} ${ch.status.toLowerCase()}`, "A data steward approves it in Change Requests, then publishes a new version.");
      onDone();
    } catch (e) {
      setErr(e instanceof ApiError ? e.detail : String(e));
    } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} width={760} testId="config-edit"
      title={`${op === "RETIRE" ? "Retire" : row ? "Edit" : "New"} ${meta.label.replace(/s$/, "").toLowerCase()}`}
      subtitle="Saved as a change request (four-eyes approval) — the engine only sees it after it is approved and published."
      footer={<><Button onClick={onClose} disabled={busy}>Cancel</Button>
        <Button onClick={() => save(false)} disabled={busy} data-testid="save-draft">Save draft</Button>
        <Button variant="primary" onClick={() => save(true)} disabled={busy} data-testid="submit-change">Submit for approval</Button></>}>
      <div className="grid max-h-[55vh] gap-3 overflow-y-auto pr-1 sm:grid-cols-2">
        {meta.columns.map((c) => {
          const isKey = meta.keys.includes(c.name);
          const disabled = op === "RETIRE" || (!!row && isKey);
          const v = vals[c.name];
          return (
            <label key={c.name} className="block text-ui-xs font-semibold" title={c.comment}>
              {c.name}{c.required ? " *" : ""}
              {c.type === "bool" ? (
                <input type="checkbox" className="ml-2 align-middle" checked={!!v} disabled={disabled} onChange={(e) => setVals({ ...vals, [c.name]: e.target.checked })} />
              ) : c.choices.length ? (
                <select className={`${SELECT} mt-1`} value={String(v ?? "")} disabled={disabled} onChange={(e) => setVals({ ...vals, [c.name]: e.target.value })}>
                  <option value="">—</option>{c.choices.map((x) => <option key={x} value={x}>{x}</option>)}</select>
              ) : (
                <input className={`${INPUT} mt-1 font-mono`} value={String(v ?? "")} disabled={disabled} data-testid={`field-${c.name}`}
                  onChange={(e) => setVals({ ...vals, [c.name]: e.target.value })} />
              )}
              <span className="mt-0.5 block font-normal text-muted-foreground">{c.comment}</span>
            </label>
          );
        })}
      </div>
      <label className="mt-3 block text-ui-xs font-semibold">Reason for the change (≥ 5 characters)
        <input className={`${INPUT} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="change-reason" /></label>
      {err && <p className="mt-2 rounded border border-destructive/40 bg-destructive/10 p-2 text-ui-xs text-destructive" role="alert" data-testid="config-error">{err}</p>}
    </Modal>
  );
}

function CatalogueView({ cat }: { cat: Catalogue | null }) {
  if (!cat) return <SkeletonCard lines={8} />;
  return (
    <div className="space-y-4" data-testid="catalogue">
      <Card title="Check types" icon={<BookOpen size={15} />} subtitle={cat.grading}>
        <DataTable dense rows={cat.check_types} rowKey={(r) => r.code} columns={[{ key: "code", header: "Check", mono: true }, { key: "label", header: "Name" },
          { key: "pairs", header: "Layer pairs", render: (r) => <span className="font-mono text-ui-2xs">{r.pairs.join(" · ")}</span> }, { key: "measures", header: "Graded value" },
          { key: "description", header: "What it does", render: (r) => <span className="text-ui-xs">{r.description}</span> }]} />
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Normalisation transforms" subtitle="Expected transformations are normalised before comparison (or EXPR:<Spark SQL with {c}>).">
          <DataTable dense rows={cat.transforms} rowKey={(r) => r.code} maxHeight={420} columns={[{ key: "code", header: "Transform", mono: true },
            { key: "description", header: "Meaning", render: (r) => <span className="text-ui-xs">{r.description}</span> },
            { key: "template", header: "Spark SQL", render: (r) => <span className="line-clamp-2 font-mono text-ui-2xs" title={r.template}>{r.template}</span> }]} />
        </Card>
        <Card title="Expected-difference kinds" subtitle="Legitimate differences the engine classifies as EXPECTED, not failures.">
          <DataTable dense rows={cat.expected_kinds} rowKey={(r) => r.code} columns={[{ key: "code", header: "Kind", mono: true }, { key: "label", header: "Name" },
            { key: "required_params", header: "Params", render: (r) => <span className="font-mono text-ui-2xs">{r.required_params.join(", ") || "—"}</span> },
            { key: "description", header: "Meaning", render: (r) => <span className="text-ui-xs">{r.description}</span> }]} />
        </Card>
      </div>
    </div>
  );
}
