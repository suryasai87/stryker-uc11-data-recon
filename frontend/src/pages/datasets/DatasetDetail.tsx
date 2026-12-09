import { motion } from "framer-motion";
import { ArrowRight, Columns3, Database, GitCompareArrows, History } from "lucide-react";
import { useMemo } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Badge, Card, DataTable, EmptyState, ErrorState, KeyVal, PageHeader, SkeletonCard } from "../../components";
import { SELECT } from "../../components/Field";
import { useApi } from "../../hooks/useApi";
import { dateTime, num } from "../../lib/format";
import { checkLabel, pairLabel, PAIRS, SYSTEM_LABEL } from "../../lib/status";
import type { ConfigRow, Envelope, RunRow, Sample, Unit } from "../../lib/types";
import { CheckDetail } from "../results/CheckDetail";

interface DatasetPayload extends Envelope {
  run_id: string | null; units: Unit[]; samples: Sample[]; runs: RunRow[];
  history: { run_id: string; layer_pair: string; status: string; started_at: string; left_count: number; right_count: number; unexplained_diff: number | null; window_kind: string }[];
  config: { dataset: ConfigRow | null; layers: ConfigRow[]; columns: ConfigRow[]; rules: ConfigRow[]; expected: ConfigRow[] }; config_source: string;
}
const LAYERS = ["SOURCE", "LANDING", "BRONZE", "SILVER"] as const;
const CHECKS = ["ROW_COUNT", "SCHEMA", "DATA_TYPE", "KEY_RECON", "NULL_PROFILE", "HASH_RECON", "COLUMN_VALUE", "NULL_CHECK", "DUPLICATE_EXACT", "DUPLICATE_KEY"];
const CELL: Record<string, string> = { PASS: "bg-success/20", WARNING: "bg-warning/30", FAIL: "bg-destructive/35", ERROR: "bg-twin/35", SKIPPED: "bg-muted" };

export default function DatasetDetail() {
  const { datasetId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const run = params.get("run");
  const pair = params.get("pair") || "";
  const check = params.get("check") || "";
  const res = useApi<DatasetPayload>(`/datasets/${encodeURIComponent(datasetId)}${run ? `?run_id=${encodeURIComponent(run)}` : ""}`);
  const d = res.data;
  const units = d?.units ?? [];
  const byPair = new Map(units.map((u) => [u.layer_pair, u]));
  const sel = pair ? byPair.get(pair as Unit["layer_pair"]) : units.find((u) => u.status === "FAIL") ?? units[0];
  const set = (k: string, v: string | null) => { const n = new URLSearchParams(params); if (v) n.set(k, v); else n.delete(k); setParams(n, { replace: true }); };
  const layerCounts: Record<string, number | null> = {
    SOURCE: byPair.get("SRC_LND")?.left_count ?? null, LANDING: byPair.get("SRC_LND")?.right_count ?? null,
    BRONZE: byPair.get("LND_BRZ")?.right_count ?? null, SILVER: byPair.get("BRZ_SLV")?.right_count ?? null,
  };
  const history = useMemo(() => {
    const runs = [...new Set((d?.history ?? []).map((h) => h.run_id))];
    return runs.map((r) => {
      const rows = (d?.history ?? []).filter((h) => h.run_id === r);
      return { run_id: r, started_at: rows[0]?.started_at, window: rows[0]?.window_kind, pairs: Object.fromEntries(rows.map((h) => [h.layer_pair, h.status])) as Record<string, string> };
    }).reverse();
  }, [d]);
  const ds = d?.config.dataset;
  return (
    <div>
      <PageHeader eyebrow="Dataset" title={datasetId} icon={<Database size={18} />} meta={res}
        why={`${ds?.business_name ?? ""} · ${SYSTEM_LABEL[String(ds?.system_id ?? "")] ?? ds?.system_id ?? ""} · ${ds?.load_type ?? ""} load · criticality ${ds?.criticality ?? ""}. Table → layer pair → check → column → record.`}
        actions={d && d.runs.length > 0 ? (
          <select aria-label="Run" className={SELECT} value={d.run_id ?? ""} onChange={(e) => set("run", e.target.value)} data-testid="dataset-run-select">
            {d.runs.map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id} · {dateTime(r.started_at)} · {r.mode}</option>)}
          </select>
        ) : null} />
      {res.error && !d ? <ErrorState error={res.error} onRetry={res.refetch} /> : !d ? <SkeletonCard lines={10} /> : (
        <div className="space-y-4">
          <Card title="Layer lineage" icon={<GitCompareArrows size={15} />} subtitle="Rows in the run's window per layer; arrows show the unexplained difference of each hop." testId="lineage">
            <div className="flex flex-wrap items-stretch gap-2">
              {LAYERS.map((l, i) => {
                const lo = d.config.layers.find((x) => x.layer === l);
                const hop = (["SRC_LND", "LND_BRZ", "BRZ_SLV"] as const)[i];
                const hu = hop ? byPair.get(hop) : undefined;
                return (
                  <div key={l} className="flex items-center gap-2">
                    <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, delay: i * 0.06 }}
                      className="glass min-w-[180px] rounded-xl p-3" data-testid="layer-box">
                      <div className="text-ui-2xs font-bold uppercase tracking-wider text-primary">{l}</div>
                      <div className="font-mono text-ui-2xl font-semibold">{num(layerCounts[l])}</div>
                      <div className="break-all font-mono text-ui-2xs text-muted-foreground">{String(lo?.object_name ?? "")}</div>
                    </motion.div>
                    {i < 3 && (
                      <button type="button" onClick={() => set("pair", hop!)} className="flex flex-col items-center px-1 text-ui-2xs" title={pairLabel(hop!)}>
                        <ArrowRight size={18} className={hu?.status === "FAIL" ? "text-destructive" : hu?.status === "WARNING" ? "text-warning" : "text-success"} />
                        <span className={`font-mono ${hu?.unexplained_diff ? "font-bold text-destructive" : "text-muted-foreground"}`}>{hu?.unexplained_diff ? (hu.unexplained_diff > 0 ? `+${hu.unexplained_diff}` : hu.unexplained_diff) : "±0"}</span>
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </Card>

          <Card title="Checks by layer pair" subtitle="Click a cell to open that pair." testId="check-matrix">
            {units.length === 0 ? <EmptyState compact title="Not reconciled in the retained runs" message="Run the reconciliation workflow (this dataset may be newly onboarded)." /> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] text-ui-xs">
                  <thead><tr className="text-muted-foreground"><th className="py-1 text-left">Pair</th>{CHECKS.map((c) => <th key={c} className="px-1 py-1 text-center font-medium">{checkLabel(c)}</th>)}</tr></thead>
                  <tbody>
                    {PAIRS.map((p) => {
                      const u = byPair.get(p.code);
                      return (
                        <tr key={p.code} className={`border-t border-border/50 ${sel?.layer_pair === p.code ? "bg-primary/5" : ""}`}>
                          <td className="py-1 pr-2"><button type="button" className="font-semibold hover:text-primary" onClick={() => set("pair", p.code)}>{p.short}</button></td>
                          {CHECKS.map((c) => {
                            const cs = u?.checks.filter((x) => x.check_type === c) ?? [];
                            const st = cs.length ? cs.map((x) => x.status).sort().reverse()[0] : null;
                            const worstSt = cs.find((x) => x.status === "FAIL")?.status ?? cs.find((x) => x.status === "WARNING")?.status ?? st;
                            return (
                              <td key={c} className="px-1 py-1 text-center">
                                {worstSt ? <button type="button" onClick={() => { set("pair", p.code); set("check", c); }} data-testid="check-cell" data-status={worstSt}
                                  className={`w-full rounded px-1 py-1 text-ui-2xs font-bold ${CELL[worstSt] ?? ""}`}>{worstSt}</button> : <span className="text-muted-foreground/50">·</span>}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {sel && (
            <Card title={`${pairLabel(sel.layer_pair)} — ${sel.status}`} subtitle={`${sel.left_object} ${sel.right_object ? `↔ ${sel.right_object}` : ""} · window ${sel.window_kind}: ${sel.window_note}`} testId="pair-detail">
              <div className="space-y-2">
                {sel.checks.filter((c) => !check || c.check_type === check).map((c) => (
                  <div key={`${c.check_type}-${c.rule_id}`} className="rounded-lg border border-border/60" data-testid="dataset-check" data-status={c.status}>
                    <div className="flex flex-wrap items-center gap-2 px-3 pt-2"><span className="text-ui-sm font-bold">{checkLabel(c.check_type)}</span><Badge value={c.status} /><Badge value={c.classification} /><span className="font-mono text-ui-2xs text-muted-foreground">{c.rule_id}</span></div>
                    <CheckDetail check={c} samples={d.samples.filter((s) => s.layer_pair === sel.layer_pair && s.check_type === c.check_type)} />
                  </div>
                ))}
                {check && <button type="button" className="text-ui-xs text-primary hover:underline" onClick={() => set("check", null)}>Show every check of this pair</button>}
              </div>
            </Card>
          )}

          <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
            <Card title="Column mapping across layers" icon={<Columns3 size={15} />} subtitle={`From the ${d.config_source} configuration — physical name · expected type · normalisation per layer.`} testId="mapping">
              <DataTable dense rows={d.config.columns} rowKey={(r) => String(r.canonical_name)} maxHeight={420} testId="mapping-table"
                columns={[
                  { key: "canonical_name", header: "Canonical", render: (r) => <span className="font-mono text-ui-xs font-semibold">{String(r.canonical_name)}{r.is_primary_key ? " 🔑" : ""}</span> },
                  { key: "canonical_type", header: "Type", mono: true },
                  ...(["src", "landing", "bronze", "silver"] as const).map((l) => ({
                    key: l, header: l === "src" ? "Source" : l[0].toUpperCase() + l.slice(1),
                    render: (r: ConfigRow) => r[`${l}_column`] ? (
                      <span className="block font-mono text-ui-2xs leading-tight">{String(r[`${l}_column`])}<span className="block text-muted-foreground">{String(r[`${l}_type`] ?? "")}{r[`${l}_transform`] ? ` · ${String(r[`${l}_transform`])}` : ""}</span></span>
                    ) : <span className="text-ui-2xs text-muted-foreground">— dropped</span>,
                  })),
                ]} />
            </Card>
            <div className="space-y-4">
              <Card title="Configuration" testId="dataset-config">
                <KeyVal items={[
                  ["Owner", String(ds?.owner_team ?? "—")], ["Load type", String(ds?.load_type ?? "—")],
                  ["Batch control", <span key="b" className="font-mono text-ui-2xs">{String(ds?.batch_control_object ?? "—")}</span>],
                  ["Hash buckets", String(ds?.hash_buckets ?? "—")], ["Retries", String(ds?.max_attempts ?? "—")],
                ]} />
                <div className="mt-3 text-ui-xs font-bold">Expected differences</div>
                <ul className="mt-1 space-y-1">
                  {d.config.expected.length === 0 && <li className="text-ui-xs text-muted-foreground">None configured.</li>}
                  {d.config.expected.map((e) => (
                    <li key={String(e.expected_id)} className="rounded border border-border/60 px-2 py-1 text-ui-xs"><span className="font-mono font-semibold">{String(e.expected_id)}</span> · {String(e.kind)} @ {String(e.layer_pair)} ({String(e.side).toLowerCase()}) — {String(e.description)}</li>
                  ))}
                </ul>
              </Card>
              <Card title="History" icon={<History size={15} />} subtitle="Status per layer pair in the retained runs." testId="dataset-history">
                <table className="w-full text-ui-2xs">
                  <thead><tr className="text-muted-foreground"><th className="text-left">Run</th>{PAIRS.map((p) => <th key={p.code}>{p.short}</th>)}</tr></thead>
                  <tbody>{history.map((h) => (
                    <tr key={h.run_id} className="border-t border-border/50"><td className="py-1 font-mono">{h.run_id.slice(-6)}<span className="block text-muted-foreground">{h.window}</span></td>
                      {PAIRS.map((p) => <td key={p.code} className="text-center"><span className={`inline-block rounded px-1 font-bold ${CELL[h.pairs[p.code]] ?? ""}`}>{h.pairs[p.code]?.slice(0, 4) ?? "·"}</span></td>)}</tr>
                  ))}</tbody>
                </table>
              </Card>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
