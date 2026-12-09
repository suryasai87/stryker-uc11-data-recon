import { motion } from "framer-motion";
import {
  Bell, BookCheck, Boxes, ClipboardCheck, Cloud, Database, FileCog, FileSpreadsheet, GitCompareArrows, Layers, LayoutDashboard,
  ServerCog, ShieldCheck, Sparkles, Workflow,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Card } from "../../components/Card";
import FlowDiagram, { FlowEdge, FlowNode } from "../../components/FlowDiagram";
import { PageHeader } from "../../components/PageHeader";
import { WhereItRuns } from "./WhereItRuns";

const DATA = "hsl(var(--primary))";
const ENGINE = "hsl(var(--db-orange))";
const LAVA = "hsl(var(--db-lava))";
const OPS = "hsl(var(--db-teal))";
const IC = { size: 15 };
const COL = (c: number) => 16 + c * 224;
const ROW = [20, 205, 390];
const W = 176;

// Lane A (data): sources → landing → bronze → silver. Lane B (engine): metadata → workflow → results → dashboards.
// Lane C (people): Lakebase authoring/approval → triage → notifications, looping back into the metadata.
const NODES: FlowNode[] = [
  { id: "src", x: COL(0), y: ROW[0], w: W, step: 1, title: "Source systems", subtitle: "SAP · Salesforce · Oracle · JDE · ADLS", icon: <Cloud {...IC} />, accent: DATA },
  { id: "lnd", x: COL(1), y: ROW[0], w: W, step: 2, title: "Landing / Raw", subtitle: "as extracted · batch-tagged", icon: <FileSpreadsheet {...IC} />, accent: DATA },
  { id: "brz", x: COL(2), y: ROW[0], w: W, step: 3, title: "Bronze", subtitle: "typed append-only history", icon: <Layers {...IC} />, accent: DATA },
  { id: "slv", x: COL(3), y: ROW[0], w: W, step: 4, title: "Silver", subtitle: "conformed · deduped · CDC", icon: <Boxes {...IC} />, accent: DATA },
  { id: "cfg", x: COL(0), y: ROW[1], w: W, step: 5, title: "Published metadata", subtitle: "systems · mappings · rules · expected", icon: <FileCog {...IC} />, accent: ENGINE },
  { id: "wf", x: COL(1), y: ROW[1], w: W, step: 6, title: "Workflows engine", subtitle: "5 parallel layer-pair tasks", icon: <ServerCog {...IC} />, accent: ENGINE },
  { id: "res", x: COL(2), y: ROW[1], w: W, step: 7, title: "Results in Delta", subtitle: "runs · checks · samples · audit", icon: <Database {...IC} />, accent: ENGINE },
  { id: "dash", x: COL(3), y: ROW[1], w: W, step: 8, title: "Dashboards", subtitle: "this app · AI/BI dashboard", icon: <LayoutDashboard {...IC} />, accent: ENGINE },
  { id: "lb", x: COL(0), y: ROW[2], w: W, step: 9, title: "Lakebase authoring", subtitle: "draft → approve → publish", icon: <ShieldCheck {...IC} />, accent: OPS },
  { id: "triage", x: COL(1), y: ROW[2], w: W, step: 10, title: "Failure triage", subtitle: "owner · SLA · root cause", icon: <ClipboardCheck {...IC} />, accent: OPS },
  { id: "notify", x: COL(2), y: ROW[2], w: W, step: 11, title: "Alerts & outbox", subtitle: "Teams · email · in-app", icon: <Bell {...IC} />, accent: LAVA },
  { id: "people", x: COL(3), y: ROW[2], w: W, step: 12, title: "Stewards & engineers", subtitle: "approve · fix · accept expected", icon: <Sparkles {...IC} />, accent: OPS },
];

const EDGES: FlowEdge[] = [
  { from: "src", to: "lnd", color: DATA, dots: 2 },
  { from: "lnd", to: "brz", color: DATA, dots: 2 },
  { from: "brz", to: "slv", color: DATA, dots: 2 },
  { from: "cfg", to: "wf", color: ENGINE, dots: 2 },
  { from: "wf", to: "src", fromSide: "top", toSide: "bottom", color: ENGINE, dots: 2, dashed: true },
  { from: "wf", to: "slv", fromSide: "top", toSide: "bottom", color: ENGINE, dots: 3, label: "compare 4 pairs" },
  { from: "wf", to: "res", color: ENGINE, dots: 2 },
  { from: "res", to: "dash", color: ENGINE, dots: 2 },
  { from: "res", to: "triage", fromSide: "bottom", toSide: "top", color: LAVA, dots: 3, label: "failures" },
  { from: "triage", to: "notify", color: LAVA, dots: 2 },
  { from: "notify", to: "people", color: LAVA, dots: 2 },
  { from: "people", to: "lb", fromSide: "bottom", toSide: "bottom", color: OPS, dots: 2, dashed: true, label: "rules & fixes" },
  { from: "lb", to: "cfg", fromSide: "top", toSide: "bottom", color: OPS, dots: 3, label: "publish" },
];

const STEPS: [string, string, string][] = [
  ["1–4", "The medallion flow being reconciled", "Five simulated sources (SAP VBAP, Salesforce Account, Oracle AR via CDC, JDE F4211, ADLS CSV/Parquet drops) travel Source → Landing → Bronze → Silver with deliberate, labelled discrepancies."],
  ["5–7", "Metadata in, results out", "The engine reads only the published config (column mappings per layer, keys, rules, thresholds, expected differences) and writes nested check results, failure samples and audit rows to Delta. No source-specific code."],
  ["8", "See it", "This app and the AI/BI dashboard show overall Pass/Warning/Fail, counts per layer, schema/type drift, Silver duplicates, missing/mismatched records, trends and the last successful run, with drill-down to the record."],
  ["9–12", "Govern it", "Failures become triage items with SLA, owner and an engine root cause a steward approves or overrides. Legitimate differences become expected-difference rules through an approved, versioned config change."],
];

const CHECKS: [string, string][] = [
  ["Counts", "per window, after filters / dedupe / CDC deletes / rejects"],
  ["Schema", "missing, additional and case-only column names"],
  ["Data types", "widening vs incompatible drift per layer"],
  ["Keys", "missing / additional / rejected records (anti-joins)"],
  ["Values", "column-level compare after normalisation"],
  ["Hash", "SHA-256 in xxhash64 buckets, drill only into differing buckets"],
  ["Nulls", "values that became NULL between layers"],
  ["Duplicates", "exact and primary / business key in Silver"],
];

export default function HowItWorks() {
  return (
    <div className="space-y-5">
      <PageHeader eyebrow="Overview" title="How It Works" icon={<Workflow size={18} />}
        why="A generic, metadata-driven reconciliation framework: one PySpark engine reconciles every configured source across Source ↔ Landing ↔ Bronze ↔ Silver, separates expected transformations from real discrepancies and explains every failure." />
      <Card className="!p-3" testId="flow-card">
        <FlowDiagram nodes={NODES} edges={EDGES} width={890} height={500} />
      </Card>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {STEPS.map(([n, t, d], i) => (
          <motion.div key={n} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: "easeOut", delay: i * 0.06 }}
            className="glass rounded-xl p-4" data-testid="step-card">
            <div className="font-mono text-ui-xs text-primary">{n}</div>
            <div className="text-ui-sm font-bold">{t}</div>
            <div className="mt-1 text-ui-xs leading-relaxed text-muted-foreground">{d}</div>
          </motion.div>
        ))}
      </div>
      <Card title="What every run validates" icon={<GitCompareArrows size={15} />}
        subtitle="Each layer pair is one reconciliation unit with nested checks; thresholds and severities come from the rule catalogue.">
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
          {CHECKS.map(([t, d]) => (
            <div key={t} className="rounded-lg border border-border/70 bg-background/30 p-2.5">
              <div className="flex items-center gap-1.5 text-ui-sm font-bold"><BookCheck size={13} className="text-primary" />{t}</div>
              <div className="text-ui-xs text-muted-foreground">{d}</div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-ui-xs text-muted-foreground">
          Start at the <Link className="text-primary hover:underline" to="/">dashboard</Link>, drill into <Link className="text-primary hover:underline" to="/results">results</Link>,
          or onboard a new table in <Link className="text-primary hover:underline" to="/onboarding">Onboard a Table</Link> — configuration rows only, no code.
        </p>
      </Card>
      <WhereItRuns />
    </div>
  );
}
