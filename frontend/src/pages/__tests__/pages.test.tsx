import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ENV, HEALTH, JOBS, ME_ADMIN, ME_VIEWER, OVERVIEW, UNIT } from "../../test/fixtures";
import { renderWithApp, stubFetch } from "../../test/render";
import Dashboard from "../dashboard/Dashboard";
import HowItWorks from "../how-it-works/HowItWorks";
import Results from "../results/Results";
import Triage from "../triage/Triage";
import Changes from "../config/Changes";

const base = { "/api/me": ME_ADMIN, "/api/health": HEALTH, "/api/jobs": JOBS };

describe("How It Works", () => {
  it("draws the flow, the steps and the Where-it-runs links (new tab)", async () => {
    stubFetch({ ...base, "/api/platform/resources": { groups: [{ title: "Databricks Workflows", items: [{ label: "Reconciliation workflow", value: "stryker-uc11-data-recon-run", url: "https://ws/jobs/1" }] }] } });
    renderWithApp(<HowItWorks />);
    expect(screen.getByText("Workflows engine")).toBeInTheDocument();
    expect(screen.getAllByTestId("step-card")).toHaveLength(4);
    const link = await screen.findByTestId("resource-link");
    expect(link).toHaveAttribute("target", "_blank");
  });
  it("renders nothing for Where-it-runs when the lookup fails", async () => {
    stubFetch({ ...base, "/api/platform/resources": { __status: 500, __body: { detail: "x" } } });
    renderWithApp(<HowItWorks />);
    await screen.findByText("Workflows engine");
    await waitFor(() => expect(screen.queryByTestId("where-it-runs")).not.toBeInTheDocument());
  });
});

describe("Dashboard", () => {
  it("shows the overall status, KPIs, the dataset × pair matrix, counts and failures", async () => {
    stubFetch({ ...base, "/api/overview": OVERVIEW });
    renderWithApp(<Dashboard />);
    expect(await screen.findByTestId("overall-status")).toHaveAttribute("data-status", "FAIL");
    expect(screen.getByTestId("kpi-fail")).toHaveTextContent("7");
    expect(screen.getByTestId("kpi-expected")).toHaveTextContent("9");
    const cells = screen.getAllByTestId("matrix-cell");
    expect(cells.map((c) => c.getAttribute("data-status"))).toEqual(["FAIL", "PASS"]);
    expect(screen.getByTestId("source-pill")).toHaveAttribute("data-source", "lakebase");
    expect(screen.getByTestId("aibi-link")).toHaveAttribute("href", HEALTH.dashboard_url);
    expect(screen.getByTestId("top-issues")).toHaveTextContent("2 keys missing in landing");
  });
  it("a viewer cannot trigger a run", async () => {
    stubFetch({ ...base, "/api/me": ME_VIEWER, "/api/overview": OVERVIEW });
    renderWithApp(<Dashboard />);
    await screen.findByTestId("overall-status");
    await waitFor(() => expect(screen.getByTestId("run-button")).toBeDisabled());
  });
  it("labels a degraded (synthetic) read", async () => {
    stubFetch({ ...base, "/api/overview": { ...OVERVIEW, source: "synthetic", degraded_reason: "warehouse down", has_runs: false } });
    renderWithApp(<Dashboard />);
    expect(await screen.findByText("No reconciliation run yet")).toBeInTheDocument();
    expect(screen.getByTestId("source-pill")).toHaveAttribute("data-source", "synthetic");
  });
});

describe("Results explorer", () => {
  it("drills source → dataset → pair → check → detail and filters by status", async () => {
    stubFetch({ ...base, "/api/results": { ...ENV, runs: [{ run_id: "r2", started_at: "2026-12-09T09:00:00Z", mode: "auto", result: "FAIL", status: "SUCCEEDED", message: "m", config_version: 2 }], run_id: "r2", units: [UNIT], retained: ["r2"] },
      "/api/samples": { ...ENV, samples: [{ dataset_id: "SAP.VBAP", layer_pair: "SRC_LND", check_type: "KEY_RECON", issue: "MISSING_ON_RIGHT", record_key: "0000710007|20", column_name: null, left_value: null, right_value: null, batch_id: "B1" }] } });
    renderWithApp(<Results />, { route: "/results" });
    expect(await screen.findByTestId("dataset-group")).toHaveTextContent("SAP.VBAP");
    const rows = screen.getAllByTestId("check-row");
    expect(rows).toHaveLength(2);
    fireEvent.click(screen.getByTestId("status-filter-FAIL"));
    await waitFor(() => expect(screen.getAllByTestId("check-row")).toHaveLength(1));
    fireEvent.click(screen.getAllByTestId("check-row")[0].querySelector("button")!);
    expect(await screen.findByTestId("samples-table")).toHaveTextContent("0000710007|20");
  });
});

describe("Failure triage", () => {
  it("lists open items and opens the drawer with the engine root cause and history", async () => {
    const item = { triage_id: 7, fingerprint: "f", dataset_id: "SAP.VBAP", system_id: "SAP", layer_pair: "SRC_LND", check_type: "KEY_RECON", rule_id: "R-SL-KEYS",
      severity: "CRITICAL", status: "OPEN", owner: null, first_seen_run: "r1", last_seen_run: "r2", last_check_status: "FAIL", occurrences: 2,
      engine_root_cause: "2 keys missing", root_cause_decision: "PENDING", final_root_cause: null, resolution: null, sla_due_at: "2026-12-09T13:00:00Z",
      acknowledged_at: null, resolved_at: null, recheck: null, reminder_level: 0, created_at: "2026-12-09T09:00:00Z", updated_at: "2026-12-09T09:00:00Z", row_version: 1, overdue: true };
    const { calls } = stubFetch({ ...base, "/api/triage/7": { ...ENV, item, events: [{ id: 1, triage_id: 7, at: "2026-12-09T09:00:00Z", actor: "engine", event: "CREATED", from_value: null, to_value: "OPEN", comment: "run r1" }] },
      "/api/triage": { ...ENV, items: [item] }, "POST /api/triage/7/ack": { item: { ...item, status: "ACKNOWLEDGED" } } });
    renderWithApp(<Triage />);
    fireEvent.click((await screen.findAllByText("SAP.VBAP"))[0]);
    expect(await screen.findByTestId("engine-root-cause")).toHaveTextContent("2 keys missing");
    expect(screen.getByTestId("triage-history")).toHaveTextContent("CREATED");
    fireEvent.click(screen.getByTestId("ack"));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/triage/7/ack"))).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toMatchObject({ row_version: 1 });
  });
});

describe("Change requests", () => {
  it("shows the four-eyes override field when approving your own request and surfaces a 409", async () => {
    const change = { change_id: 3, entity: "rule", entity_key: "R-X", op: "UPSERT", payload: { rule_id: "R-X" }, before: null, status: "SUBMITTED", reason: "tighten",
      requested_by: ME_ADMIN.email, requested_at: "2026-12-09T09:00:00Z", reviewed_by: null, reviewed_at: null, review_reason: null, override_reason: null, published_version: null, source: "MANUAL", source_ref: null };
    stubFetch({ ...base, "/api/config/changes": { ...ENV, changes: [change], publications: [] }, "/api/config/publish/preview": { ...ENV, problems: [], approved_changes: [], current_version: 1, next_version: 2, row_counts: {}, checksum: null },
      "POST /api/config/changes/3/approve": { __status: 409, __body: { detail: "four-eyes rule: you cannot approve your own request", code: "four_eyes" } } });
    renderWithApp(<Changes />);
    fireEvent.click(await screen.findByTestId("approve-change"));
    expect(await screen.findByTestId("override-reason")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("review-reason"), { target: { value: "looks right" } });
    fireEvent.click(screen.getByTestId("change-action-confirm"));
    expect(await screen.findByTestId("change-error")).toHaveTextContent("four-eyes");
    expect(screen.getByTestId("publish-button")).toBeDisabled();
  });
});
