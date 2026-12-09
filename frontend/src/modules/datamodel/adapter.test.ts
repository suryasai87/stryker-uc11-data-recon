import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/data-model.json";
import { humanize, inferPrimaryKey, parseEnd, toErModel } from "./adapter";

/** The real GET /api/data-model `data` without the additive ER fields (what an older backend returns). */
function v1Payload(): unknown {
  const d = JSON.parse(JSON.stringify(fixture)) as Record<string, unknown>;
  delete d.domains;
  delete d.relationships;
  delete d.architecture;
  const strip = (t: Record<string, unknown>) => { delete t.domain; delete t.primary_key_source; if (!("store" in t)) delete t.primary_key; };
  for (const s of d.schemas as { tables: Record<string, unknown>[] }[]) s.tables.forEach(strip);
  (d.tables as Record<string, unknown>[]).forEach(strip);
  (d.lakebase as { tables: Record<string, unknown>[] }).tables.forEach(strip);
  return d;
}

const MINIMAL = {
  catalog: "demo",
  schemas: [
    { name: "gold_decision", comment: "Decision layer under one scenario_id.", tables: [
      { name: "fact_deal_scenarios", row_count: 48, columns: [{ name: "scenario_id", type: "STRING", comment: "Scenario" }, { name: "net_revenue", type: "DOUBLE" }] },
      { name: "dim_scenario", row_count: 12, columns: [{ name: "scenario_id", type: "STRING" }, { name: "payer_id", type: "STRING" }] },
    ] },
    { name: "bronze_notional", comment: "Raw notional feeds.", tables: [
      { name: "raw_claims_trx_monthly", row_count: 4680, columns: [{ name: "month", type: "DATE" }, { name: "plan_id", type: "STRING" }] },
    ] },
  ],
  lakebase: { schema: "gtn_ops", tables: [{ name: "slice_approval", row_count: 30, primary_key: ["scenario_id", "slice_id", "gate"],
    columns: [{ name: "scenario_id", type: "VARCHAR(64)", nullable: false }, { name: "slice_id", type: "VARCHAR(64)", nullable: false }, { name: "gate", type: "VARCHAR(8)", nullable: false }] }] },
};

describe("toErModel — full payload", () => {
  const m = toErModel(fixture);

  it("reads every Unity Catalog and Lakebase table with lanes, keys and plain names", () => {
    expect(m.tables).toHaveLength(63);
    expect(m.tables.filter((t) => t.store === "lakebase")).toHaveLength(12);
    expect(m.lanes.map((l) => l.id)).toEqual(["bronze", "silver", "gold", "ml", "lakebase"]);
    const scn = m.tables.find((t) => t.id === "gold_decision.dim_scenario")!;
    expect(scn).toMatchObject({ name: "dim_scenario", label: "Deal scenario", lane: "gold", store: "uc", domain: "deals", primaryKey: ["scenario_id"], pkSource: "inferred" });
    expect(scn.columns[0]).toMatchObject({ name: "scenario_id", pk: true });
    expect(m.tables.find((t) => t.id === "gold_decision.fact_deal_scenarios")!.primaryKey).toEqual(["scenario_id", "position"]);
    const sa = m.tables.find((t) => t.id === "gtn_ops.slice_approval")!;
    expect(sa).toMatchObject({ lane: "lakebase", store: "lakebase", pkSource: "api", domain: "ops" });
    expect(sa.columns.find((c) => c.name === "gate")!.nullable).toBe(false);
    expect(m.lanes.find((l) => l.id === "bronze")!.meaning).toMatch(/^Raw notional feeds as landed/);
  });

  it("takes the declared domains, relationships and architecture as-is (nothing derived)", () => {
    expect(m.derived).toEqual({ domains: false, relationships: false, architecture: false, primaryKeys: false });
    expect(m.domains.map((d) => d.id)).toEqual(["payer", "contracts", "claims", "pricing", "deals", "postdeal", "delivery", "ml", "mapa", "ops", "audit"]);
    const all = m.domains.flatMap((d) => d.tables);
    expect(all).toHaveLength(63);
    expect(new Set(all).size).toBe(63);
    expect(m.relationships).toHaveLength(62);
    const wf = m.relationships.find((r) => r.from.table === "gold_decision.fact_position_waterfall")!;
    expect(wf).toMatchObject({ to: { table: "gold_decision.fact_deal_scenarios", columns: ["scenario_id", "position"] }, label: "GTN waterfall steps" });
    expect(m.architecture.nodes.map((n) => n.id)).toEqual(expect.arrayContaining(["snowflake", "model_n", "anaplan", "bronze", "gold", "lakebase", "app", "genie"]));
    expect(m.architecture.edges.length).toBeGreaterThanOrEqual(12);
    const mn = m.architecture.nodes.find((n) => n.id === "model_n")!;
    expect(mn).toMatchObject({ zone: "outside", col: 0, mono: "MN" });
    expect(mn.targets).toContain("bronze_notional.raw_contract_terms");
    expect(m.architecture.nodes.find((n) => n.id === "gold")!.lane).toBe("gold");
  });
});

describe("toErModel — degraded payloads never crash", () => {
  it("v1 payload (no domains / relationships / architecture / keys): derives them and says so", () => {
    const m = toErModel(v1Payload());
    expect(m.tables).toHaveLength(63);
    expect(m.derived).toEqual({ domains: true, relationships: true, architecture: true, primaryKeys: true });
    expect(m.domains.map((d) => d.id)).toEqual(["layer:bronze", "layer:silver", "layer:gold", "layer:ml", "layer:lakebase"]);
    expect(m.domains.flatMap((d) => d.tables).sort()).toEqual(m.tables.map((t) => t.id).sort());
    // FKs by key names: a *_id column that is another table's single-column key
    expect(m.relationships.some((r) => r.from.table === "gold_decision.dim_deal_slice" && r.to.table === "gold_decision.dim_scenario")).toBe(true);
    expect(m.architecture.nodes.map((n) => n.id)).toEqual(["bronze", "silver", "gold", "ml", "lakebase"]);
    expect(m.architecture.edges.map((e) => `${e.from}>${e.to}`)).toEqual(["bronze>silver", "silver>gold", "gold>ml", "lakebase>gold"]);
  });

  it("minimal payload: lanes, derived domains, inferred keys and the derived FKs", () => {
    const m = toErModel(MINIMAL);
    expect(m.tables.map((t) => t.id)).toEqual(["gold_decision.fact_deal_scenarios", "gold_decision.dim_scenario", "bronze_notional.raw_claims_trx_monthly", "gtn_ops.slice_approval"]);
    expect(m.lanes.map((l) => l.id)).toEqual(["bronze", "gold", "lakebase"]);
    expect(m.tables.find((t) => t.name === "dim_scenario")!.primaryKey).toEqual(["scenario_id"]);
    expect(m.tables.find((t) => t.name === "raw_claims_trx_monthly")!.primaryKey).toEqual([]);
    expect(m.relationships.map((r) => `${r.from.table}.${r.from.columns} → ${r.to.table}`)).toEqual([
      "gold_decision.fact_deal_scenarios.scenario_id → gold_decision.dim_scenario", "gtn_ops.slice_approval.scenario_id → gold_decision.dim_scenario"]);
    expect(m.domains.map((d) => d.name)).toEqual(["Gold · gold_decision", "Bronze · bronze_notional", "Lakebase · gtn_ops"]);
  });

  it("garbage, envelopes and the flat spec shape", () => {
    for (const bad of [null, undefined, "x", 42, [], { schemas: 5 }, { lakebase: "nope" }]) {
      const m = toErModel(bad);
      expect(m.tables).toEqual([]);
      expect(m.domains).toEqual([]);
    }
    expect(toErModel({ data: MINIMAL, source: "bundled" }).tables).toHaveLength(4);
    const flat = toErModel({ schemas: { silver_contracting: "Conformed." }, tables: { "silver_contracting.dim_product": { comment: "Products", columns: [{ name: "product_id", type: "STRING" }] } } });
    expect(flat.tables[0]).toMatchObject({ id: "silver_contracting.dim_product", lane: "silver", primaryKey: ["product_id"] });
    // relationships naming unknown tables or columns are dropped, not drawn
    const r = toErModel({ ...MINIMAL, relationships: [{ from: "gold_decision.dim_scenario.nope", to: "gold_decision.fact_deal_scenarios.scenario_id", label: "x" },
      ["gold_decision.dim_scenario.scenario_id", "missing.table.id", "y"]] });
    expect(r.relationships).toEqual([]);
    expect(r.derived.relationships).toBe(false);
  });
});

describe("adapter helpers", () => {
  it("parses ends, infers keys and humanizes names", () => {
    expect(parseEnd("gtn_ops.mapa_event.(module, target)")).toEqual({ table: "gtn_ops.mapa_event", columns: ["module", "target"] });
    expect(parseEnd("gold_decision.dim_scenario.scenario_id")).toEqual({ table: "gold_decision.dim_scenario", columns: ["scenario_id"] });
    expect(parseEnd("dim_scenario.scenario_id", new Set(["gold_decision.dim_scenario"]))).toEqual({ table: "gold_decision.dim_scenario", columns: ["scenario_id"] });
    expect(inferPrimaryKey([{ name: "deal_id" }, { name: "payer" }])).toEqual(["deal_id"]);
    expect(inferPrimaryKey([{ name: "month" }, { name: "plan_id" }])).toEqual([]);
    expect(humanize("fact_variance_bridge")).toBe("Variance bridge");
    expect(humanize("mapa_alerts")).toBe("Alerts");
  });
});
