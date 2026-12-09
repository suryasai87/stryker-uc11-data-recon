import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import fixture from "./__fixtures__/data-model.json";
import { mockRaster } from "./__fixtures__/raster";
import { toErModel } from "./adapter";
import { ErExplorer } from "./ErExplorer";

const model = toErModel(fixture);
const SLOW = { timeout: 8000 };

async function canvasAt(level: string) {
  await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", level), SLOW);
  return screen.getByTestId("erd-canvas");
}

function setup() {
  render(<ErExplorer model={model} filePrefix="mapa-data-model" sourceSlot={<span data-testid="src">Bundled snapshot</span>} />);
  return userEvent.setup();
}

describe("ErExplorer — zoom levels", () => {
  it("switches between the four levels with the segmented control", async () => {
    const user = setup();
    let c = await canvasAt("architecture");
    expect(c).toHaveAttribute("data-arch", String(model.architecture.nodes.length));
    expect(screen.getByTestId("erd-arch-model_n")).toHaveTextContent("Model N");
    expect(screen.getByTestId("erd-arch-anaplan")).toHaveTextContent("Anaplan");
    expect(screen.getByTestId("src")).toBeInTheDocument();
    expect(screen.getByTestId("erd-zoom-out")).toBeDisabled();

    await user.click(screen.getByRole("radio", { name: "Domains" }));
    c = await canvasAt("domain");
    expect(c).toHaveAttribute("data-domains", "11");
    expect(screen.getByTestId("erd-domain-mapa")).toHaveTextContent("MAPA v2 deal record");
    for (const l of ["bronze", "silver", "gold", "ml", "lakebase"]) expect(screen.getByTestId(`erd-lane-${l}`)).toBeInTheDocument();
    expect(screen.getAllByTestId("erd-logo-lakebase").length).toBeGreaterThan(0);
    expect(screen.getByTestId("erd-ext-model_n")).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "Entities" }));
    c = await canvasAt("entity");
    expect(c).toHaveAttribute("data-tables", "63");
    expect(screen.getByTestId("erd-table-gold_decision.dim_scenario")).toHaveTextContent("Deal scenario");
    expect(screen.getByTestId("erd-table-gold_decision.dim_scenario")).not.toHaveTextContent("is_hero");

    await user.click(screen.getByRole("radio", { name: "Columns" }));
    c = await canvasAt("column");
    expect(within(screen.getByTestId("erd-table-gold_decision.dim_scenario")).getByText("is_hero")).toBeInTheDocument();
    expect(screen.getByTestId("erd-edges")).toHaveAttribute("data-count", c.getAttribute("data-edges"));
    expect(screen.getByTestId("erd-legend")).toHaveTextContent("Logical foreign key");
  });

  it("clicking zooms in (layer → domains → entities → columns) and the breadcrumb / Zoom out go back up", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(screen.getByTestId("erd-arch-gold"));
    await canvasAt("domain");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "gold");
    expect(screen.getByTestId("erd-breadcrumb")).toHaveTextContent("Architecture›Domains›Gold layer".replace(/›/g, ""));

    fireEvent.click(screen.getByTestId("erd-domain-deals"));
    await canvasAt("entity");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "deals");
    const crumbs = screen.getByTestId("erd-breadcrumb");
    expect(crumbs).toHaveTextContent("Deal scenarios & decisions");
    expect(screen.getByTestId("erd-focus-summary")).toHaveTextContent("One scenario_id from payer ask to signed position");

    fireEvent.click(screen.getByTestId("erd-table-gold_decision.dim_deal_slice"));
    await canvasAt("column");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "deals › gold_decision.dim_deal_slice");
    expect(screen.getByTestId("erd-breadcrumb")).toHaveTextContent("Deal slice");

    // breadcrumb: back to the domain's entities
    fireEvent.click(within(screen.getByTestId("erd-breadcrumb")).getByRole("button", { name: "Deal scenarios & decisions" }));
    await canvasAt("entity");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "deals");
    // Zoom out: entities → domains (the domain stays highlighted) → architecture
    fireEvent.click(screen.getByTestId("erd-zoom-out"));
    await canvasAt("domain");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "deals");
    fireEvent.click(within(screen.getByTestId("erd-breadcrumb")).getByRole("button", { name: "Domains" }));
    await waitFor(() => expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", ""));
    fireEvent.click(screen.getByTestId("erd-zoom-out"));
    await canvasAt("architecture");
    fireEvent.click(screen.getByTestId("erd-fit"));
  });

  it("a table at the Columns level opens the drawer with columns, types, keys, comments and relationships", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(screen.getByRole("radio", { name: "Columns" }));
    await canvasAt("column");
    fireEvent.click(screen.getByTestId("erd-table-gold_decision.fact_position_waterfall"));
    const dialog = await screen.findByTestId("erd-table-drawer");
    const cols = within(dialog).getByRole("table", { name: "Columns of fact_position_waterfall" });
    expect(cols).toHaveTextContent("step_order");
    expect(cols).toHaveTextContent("BIGINT");
    expect(cols).toHaveTextContent("FK → gold_decision.fact_deal_scenarios.scenario_id,position");
    expect(dialog).toHaveTextContent("scenario_id, position, step_order (declared)");
    expect(within(dialog).getByTestId("erd-drawer-relationships")).toHaveTextContent("GTN waterfall steps");
    // follow a relationship to the other table
    fireEvent.click(within(dialog).getByRole("button", { name: "fact_deal_scenarios.(scenario_id, position)" }));
    expect(await screen.findByRole("table", { name: "Columns of fact_deal_scenarios" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("erd-table-drawer")).not.toBeInTheDocument());
  });

  it("an outside system opens its details (role, what the app reads, write-back)", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(screen.getByTestId("erd-arch-model_n"));
    const dialog = await screen.findByTestId("erd-arch-drawer");
    expect(dialog).toHaveTextContent("Contract and rebate system of record");
    expect(dialog).toHaveTextContent("Write-back");
    expect(dialog).toHaveTextContent("bronze_notional.raw_contract_terms");
    expect(await canvasAt("architecture")).toBeInTheDocument(); // details, not a zoom
  });
});

describe("ErExplorer — export", () => {
  it("Export SVG and Download PNG save the current level", async () => {
    mockRaster();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    const saved: { name: string; blob: Blob }[] = [];
    let last: Blob | null = null;
    Object.assign(URL, { createObjectURL: vi.fn((b: Blob) => { last = b; return "blob:x"; }), revokeObjectURL: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push({ name: this.download, blob: last! }); });
    const user = setup();
    await canvasAt("architecture");
    await user.click(screen.getByRole("radio", { name: "Entities" }));
    await canvasAt("entity");

    await user.click(screen.getByTestId("erd-export-svg"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded mapa-data-model-entities.svg"), SLOW);
    const svg = await saved[0].blob.text();
    expect(saved[0].name).toBe("mapa-data-model-entities.svg");
    for (const t of ["dim_scenario", "mapa_deal_context", "slice_approval", "raw_claims_trx_monthly", "model_cards"]) expect(svg).toContain(t);

    await user.click(screen.getByTestId("erd-export-png"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded mapa-data-model-entities.png"), SLOW);
    expect(saved[1].name).toBe("mapa-data-model-entities.png");
    expect(saved[1].blob.type).toBe("image/png");
  });

  it("a failing export says so and the explorer keeps working", async () => {
    vi.stubGlobal("Image", class { onerror: (() => void) | null = null; set src(_v: string) { setTimeout(() => this.onerror?.(), 0); } });
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });
    const user = setup();
    await canvasAt("architecture");
    await user.click(screen.getByTestId("erd-export-png"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Export failed: The SVG could not be rasterised"), SLOW);
    expect(screen.getByTestId("erd-export-png")).not.toBeDisabled();
  });
});
