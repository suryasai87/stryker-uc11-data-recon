import type { Me, Overview, Unit } from "../lib/types";

export const ENV = { source: "lakebase" as const, as_of: "2026-12-09T09:00:00Z", degraded_reason: null };

export const ME_ADMIN: Me = {
  email: "admin@example.com", display_name: "Ada Admin", is_admin: true, admin_source: "deployer", roles: ["RECON_ADMIN"],
  effective_role: "RECON_ADMIN", effective_role_label: "Recon admin", viewing_as: null,
  permissions: ["admin.roles", "config.approve", "config.draft", "config.publish", "estate.simulate", "notifications.retry", "onboarding.approve",
    "onboarding.request", "run.trigger", "settings.edit", "triage.ack", "triage.comment", "triage.decide", "triage.manage"],
  all_roles: [{ role: "RECON_ADMIN", label: "Recon admin", help: "" }, { role: "DATA_STEWARD", label: "Data steward", help: "" },
    { role: "DATA_ENGINEER", label: "Data engineer", help: "" }, { role: "SOURCE_OWNER", label: "Source owner", help: "" }, { role: "VIEWER", label: "Viewer", help: "" }],
};
export const ME_VIEWER: Me = { ...ME_ADMIN, email: "viewer@example.com", is_admin: false, admin_source: null, roles: ["VIEWER"], effective_role: "VIEWER", effective_role_label: "Viewer", permissions: [] };

export const UNIT: Unit = {
  run_id: "r2", dataset_id: "SAP.VBAP", system_id: "SAP", layer_pair: "SRC_LND", pair_label: "Source ↔ Landing", left_layer: "SOURCE", right_layer: "LANDING",
  left_object: "cat.stryker_uc11_src_sap.vbap", right_object: "cat.stryker_uc11_landing.sap_vbap", window_kind: "FULL", window_batches: ["B20261208_0600"],
  window_note: "first reconciliation of this pair", left_count: 39, right_count: 37, expected_right_count: 39, unexplained_diff: -2, left_total: 40, right_total: 38,
  status: "FAIL", classification: "DISCREPANCY", n_checks: 2, n_pass: 1, n_warning: 0, n_fail: 1, n_error: 0, root_cause: "2 keys missing",
  checks: [
    { check_type: "KEY_RECON", rule_id: "R-SL-KEYS", severity: "CRITICAL", status: "FAIL", classification: "DISCREPANCY", observed: 2, warn_threshold: 0, fail_threshold: 0,
      threshold_unit: "ABS", metrics: { missing_count: 2, extra_count: 0 }, root_cause: "SAP.VBAP Source ↔ Landing: 2 key(s) present on the left are missing on the right", duration_ms: 812, findings: [] },
    { check_type: "SCHEMA", rule_id: "R-SL-SCHEMA", severity: "HIGH", status: "PASS", classification: "MATCH", observed: 0, warn_threshold: null, fail_threshold: null,
      threshold_unit: "ABS", metrics: {}, root_cause: "physical columns match the mapping.", duration_ms: 40, findings: [] },
  ],
  attempts: 1, error: null, started_at: "2026-12-09T09:00:00Z", ended_at: "2026-12-09T09:01:00Z", task_key: "src_vs_landing",
};

export const OVERVIEW: Overview = {
  ...ENV, has_runs: true, last_success: { run: "2026-12-09T09:02:00Z", datasets: {} },
  trend: [{ run_id: "r1", started_at: "2026-12-09T08:00:00Z", status: "SUCCEEDED", result: "FAIL", trigger_type: "ON_DEMAND", mode: "auto", config_version: 1, n_pass: 84, n_warning: 7, n_fail: 19, n_error: 0, n_skipped: 0, n_expected: 8, pass_rate: 76.4 },
    { run_id: "r2", started_at: "2026-12-09T09:00:00Z", status: "SUCCEEDED", result: "FAIL", trigger_type: "ON_DEMAND", mode: "auto", config_version: 2, n_pass: 100, n_warning: 3, n_fail: 7, n_error: 0, n_skipped: 0, n_expected: 9, pass_rate: 90.9 }],
  latest: {
    run: { run_id: "r2", status: "SUCCEEDED", result: "FAIL", trigger_type: "ON_DEMAND", mode: "auto", config_version: 2, ended_at: "2026-12-09T09:02:00Z", message: "110 checks" },
    counts: { checks: 110, n_pass: 100, n_warning: 3, n_fail: 7, n_error: 0, n_skipped: 0, n_expected: 9, units: 25, datasets: 5 },
    by_dataset: [{ dataset_id: "SAP.VBAP", system_id: "SAP", status: "FAIL", n_pass: 10, n_warning: 0, n_fail: 2, n_error: 0, n_checks: 12,
      pairs: { SRC_LND: { status: "FAIL", classification: "DISCREPANCY", left_count: 39, right_count: 37, unexplained_diff: -2, window_kind: "FULL" },
        BRZ_SLV: { status: "PASS", classification: "EXPECTED_DIFFERENCE", left_count: 48, right_count: 44, unexplained_diff: 0, window_kind: "FULL" } } }],
    by_source: [{ system_id: "SAP", status: "FAIL", datasets: 1, n_pass: 10, n_warning: 0, n_fail: 2, n_error: 0 }],
    layer_counts: [{ dataset_id: "SAP.VBAP", system_id: "SAP", source: 39, landing: 37, bronze: 37, silver: 37, unexplained: { SRC_LND: -2, LND_BRZ: 0, BRZ_SLV: 0, SRC_SLV: -2 }, window_kind: "FULL" }],
    top_issues: [{ dataset_id: "SAP.VBAP", system_id: "SAP", layer_pair: "SRC_LND", check_type: "KEY_RECON", status: "FAIL", severity: "CRITICAL", observed: 2, classification: "DISCREPANCY", root_cause: "2 keys missing in landing" }],
    schema_diffs: [], duplicates: [], record_issues: [{ dataset_id: "SAP.VBAP", layer_pair: "SRC_LND", check_type: "KEY_RECON", status: "FAIL", missing: 2, extra: 0, rejected: 0, mismatched: 0, per_column: {} }],
  },
};

export const HEALTH = { status: "ok", version: "1.0.0", tier: "lakebase", lakebase: { configured: true, ok: true, latency_ms: 5 }, warehouse: { configured: true, open: false, last_error: null },
  migrations: { status: "ok", error: null }, channels: { teams: "simulated", email: "simulated", in_app: "enabled" }, kiosk: false, app_name: "stryker-uc11-data-recon",
  jobs: { recon: 1, estate: 2 }, dashboard_id: "d1", dashboard_url: "https://ws.example.com/dashboardsv3/d1/published", workspace_host: "https://ws.example.com" };
export const JOBS = { recon: [], estate: [], requests: [], errors: [], active: false };
