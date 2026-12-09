"""Generate the AI/BI (Lakeview) reconciliation dashboard: dashboards/recon.lvdash.json (deployed by the bundle).

Every dataset uses bare table / view names; the bundle sets dataset_catalog / dataset_schema, so the same JSON
works in any workspace. Run: python dashboards/build_dashboard.py  (also prints each dataset SQL for testing).
"""
from __future__ import annotations

import json
import os
import sys

LATEST = "(SELECT run_id FROM recon_run WHERE status <> 'RUNNING' ORDER BY started_at DESC LIMIT 1)"
DATASETS = {
    "ds_runs": ("Run history",
                "SELECT run_id, started_at, ended_at, status, result, trigger_type, mode, config_version, checks, "
                "n_pass, n_warning, n_fail, n_error, n_expected, pass_rate_pct / 100.0 AS pass_rate FROM v_run_trend "
                "WHERE status <> 'RUNNING' ORDER BY started_at"),
    "ds_latest": ("Latest run — checks",
                  f"SELECT c.run_id, c.dataset_id, c.system_id, c.layer_pair, c.check_type, c.status, c.severity, "
                  f"c.classification, c.observed, c.root_cause, c.left_count, c.right_count, c.unexplained_diff, "
                  f"CASE WHEN c.status = 'FAIL' THEN 1 ELSE 0 END AS is_fail, "
                  f"CASE WHEN c.status = 'WARNING' THEN 1 ELSE 0 END AS is_warning, "
                  f"CASE WHEN c.status = 'PASS' THEN 1 ELSE 0 END AS is_pass, "
                  f"CASE WHEN c.classification = 'EXPECTED_DIFFERENCE' THEN 1 ELSE 0 END AS is_expected "
                  f"FROM v_check_result c WHERE c.run_id = {LATEST}"),
    "ds_counts": ("Layer record counts (latest run)",
                  f"SELECT dataset_id, system_id, layer, layer_order, rows FROM (SELECT dataset_id, system_id, "
                  f"stack(4, '1 Source', 1, source_rows, '2 Landing', 2, landing_rows, '3 Bronze', 3, bronze_rows, "
                  f"'4 Silver', 4, silver_rows) AS (layer, layer_order, rows) FROM v_layer_counts WHERE run_id = {LATEST}) "
                  f"ORDER BY dataset_id, layer_order"),
    "ds_count_table": ("Count reconciliation (latest run)",
                       f"SELECT dataset_id, system_id, window_kind, source_rows, landing_rows, bronze_rows, silver_rows, "
                       f"src_lnd_unexplained, lnd_brz_unexplained, brz_slv_unexplained, src_slv_unexplained "
                       f"FROM v_layer_counts WHERE run_id = {LATEST} ORDER BY dataset_id"),
    "ds_findings": ("Schema & data-type differences (latest run)",
                    f"SELECT dataset_id, system_id, layer_pair, check_type, column_name, finding, level, object_name, "
                    f"left_value AS expected, right_value AS actual, detail FROM v_findings WHERE run_id = {LATEST} "
                    f"AND check_type IN ('SCHEMA', 'DATA_TYPE') AND level IN ('WARNING', 'FAIL', 'EXPECTED') "
                    f"ORDER BY dataset_id, layer_pair"),
    "ds_dupes": ("Silver duplicates (latest run)",
                 f"SELECT dataset_id, system_id, check_type, rule_id, status, "
                 f"get_json_object(metrics_json, '$.key_type') AS key_type, "
                 f"CAST(get_json_object(metrics_json, '$.duplicate_groups') AS INT) AS duplicate_groups, "
                 f"CAST(get_json_object(metrics_json, '$.surplus_rows') AS INT) AS surplus_rows, root_cause "
                 f"FROM v_check_result WHERE run_id = {LATEST} AND check_type IN ('DUPLICATE_EXACT', 'DUPLICATE_KEY') "
                 f"ORDER BY surplus_rows DESC, dataset_id"),
    "ds_records": ("Missing & mismatched records (latest run)",
                   f"SELECT dataset_id, system_id, layer_pair, check_type, status, "
                   f"CAST(coalesce(get_json_object(metrics_json, '$.missing_count'), '0') AS INT) AS missing, "
                   f"CAST(coalesce(get_json_object(metrics_json, '$.extra_count'), '0') AS INT) AS additional, "
                   f"CAST(coalesce(get_json_object(metrics_json, '$.rejected_count'), '0') AS INT) AS rejected, "
                   f"CAST(coalesce(get_json_object(metrics_json, '$.mismatched_rows'), '0') AS INT) AS mismatched "
                   f"FROM v_check_result WHERE run_id = {LATEST} AND check_type IN ('KEY_RECON', 'COLUMN_VALUE', "
                   f"'HASH_RECON') ORDER BY dataset_id, layer_pair, check_type"),
    "ds_failures": ("Failed validations & exceptions (latest run)",
                    f"SELECT dataset_id, system_id, layer_pair, check_type, status, severity, observed, root_cause "
                    f"FROM v_check_result WHERE run_id = {LATEST} AND status IN ('FAIL', 'ERROR', 'WARNING') "
                    f"ORDER BY CASE status WHEN 'ERROR' THEN 0 WHEN 'FAIL' THEN 1 ELSE 2 END, dataset_id, layer_pair"),
    "ds_samples": ("Record-level samples (latest run)",
                   f"SELECT dataset_id, layer_pair, check_type, issue, record_key, column_name, left_value, right_value, "
                   f"batch_id FROM v_failure_samples WHERE run_id = {LATEST} ORDER BY dataset_id, layer_pair, check_type"),
    "ds_last_success": ("Last successful reconciliation",
                        "SELECT CASE WHEN scope = 'RUN' THEN 'All datasets (last completed run)' ELSE dataset_id END "
                        "AS scope, last_success_at FROM v_last_success ORDER BY scope"),
}

COLORS = {"PASS": "#3FB68B", "WARNING": "#F2B33D", "FAIL": "#E5534B", "ERROR": "#9B59B6", "SKIPPED": "#8C959F"}


def q(name: str, fields: list[tuple[str, str]], ds: str, disagg: bool = False) -> list[dict]:
    return [{"name": name, "query": {"datasetName": ds, "fields": [{"name": n, "expression": e} for n, e in fields],
                                     "disaggregated": disagg}}]


def text(name: str, lines: list[str], x: int, y: int, w: int, h: int) -> dict:
    return {"widget": {"name": name, "multilineTextboxSpec": {"lines": lines}}, "position": {"x": x, "y": y, "width": w, "height": h}}


def counter(name: str, title: str, ds: str, expr: str, field: str, x: int, y: int, w: int = 3, h: int = 3,
            fmt: dict | None = None, desc: str | None = None) -> dict:
    enc = {"value": {"fieldName": field, "displayName": title}}
    if fmt:
        enc["value"]["format"] = fmt
    frame = {"showTitle": True, "title": title}
    if desc:
        frame.update(description=desc, showDescription=True)
    return {"widget": {"name": name, "queries": q("main_query", [(field, expr)], ds),
                       "spec": {"version": 2, "widgetType": "counter", "encodings": enc, "frame": frame}},
            "position": {"x": x, "y": y, "width": w, "height": h}}


def table(name: str, title: str, ds: str, cols: list[tuple[str, str]], x: int, y: int, w: int = 12, h: int = 6) -> dict:
    return {"widget": {"name": name, "queries": q("main_query", [(c, f"`{c}`") for c, _ in cols], ds, True),
                       "spec": {"version": 2, "widgetType": "table",
                                "encodings": {"columns": [{"fieldName": c, "displayName": d} for c, d in cols]},
                                "frame": {"showTitle": True, "title": title}}},
            "position": {"x": x, "y": y, "width": w, "height": h}}


def bar(name: str, title: str, ds: str, x_field: tuple[str, str, str], y_field: tuple[str, str, str],
        color: tuple[str, str, str] | None, pos: tuple[int, int, int, int], status_colors: bool = False,
        layout: str | None = None, x_type: str = "categorical") -> dict:
    fields = [(x_field[0], x_field[1]), (y_field[0], y_field[1])] + ([(color[0], color[1])] if color else [])
    enc: dict = {"x": {"fieldName": x_field[0], "scale": {"type": x_type}, "displayName": x_field[2]},
                 "y": {"fieldName": y_field[0], "scale": {"type": "quantitative"}, "displayName": y_field[2]}}
    if color:
        sc: dict = {"type": "categorical"}
        if status_colors:
            sc["mappings"] = [{"value": k, "color": v} for k, v in COLORS.items()]
        enc["color"] = {"fieldName": color[0], "scale": sc, "displayName": color[2]}
    spec = {"version": 3, "widgetType": "bar", "encodings": enc, "frame": {"showTitle": True, "title": title}}
    if layout:
        spec["mark"] = {"layout": layout}
    return {"widget": {"name": name, "queries": q("main_query", fields, ds), "spec": spec},
            "position": dict(zip(("x", "y", "width", "height"), pos))}


def line_multi(name: str, title: str, ds: str, x: tuple[str, str], ys: list[tuple[str, str, str]],
               pos: tuple[int, int, int, int]) -> dict:
    fields = [x] + [(n, e) for n, e, _ in ys]
    return {"widget": {"name": name, "queries": q("main_query", fields, ds),
                       "spec": {"version": 3, "widgetType": "bar",
                                "encodings": {"x": {"fieldName": x[0], "scale": {"type": "categorical"},
                                                    "displayName": "Run started"},
                                              "y": {"scale": {"type": "quantitative"},
                                                    "fields": [{"fieldName": n, "displayName": d} for n, _, d in ys]}},
                                "frame": {"showTitle": True, "title": title}}},
            "position": dict(zip(("x", "y", "width", "height"), pos))}


def system_filter(name: str, datasets: list[str], pos: tuple[int, int, int, int]) -> dict:
    queries = [{"name": f"f_{d}", "query": {"datasetName": d, "fields": [{"name": "system_id", "expression": "`system_id`"}],
                                             "disaggregated": False}} for d in datasets]
    return {"widget": {"name": name, "queries": queries,
                       "spec": {"version": 2, "widgetType": "filter-multi-select",
                                "encodings": {"fields": [{"fieldName": "system_id", "displayName": "Source system",
                                                          "queryName": f"f_{d}"} for d in datasets]},
                                "frame": {"showTitle": True, "title": "Source system"}}},
            "position": dict(zip(("x", "y", "width", "height"), pos))}


def build() -> dict:
    pct = {"type": "number-percent", "decimalPlaces": {"type": "max", "places": 1}}
    overview = [
        text("title", ["## Stryker UC11 · Data reconciliation\n", "\n",
                       "Source → Landing → Bronze → Silver for SAP, Salesforce, Oracle EBS, JD Edwards and ADLS files. "
                       "Counters and tables show the **latest completed run**; the trend covers every run."], 0, 0, 9, 2),
        system_filter("filter_system", ["ds_latest", "ds_counts", "ds_count_table", "ds_failures"], (9, 0, 3, 2)),
        counter("kpi_fail", "Failed checks", "ds_latest", "SUM(`is_fail`)", "sum(is_fail)", 0, 2,
                desc="Latest run"),
        counter("kpi_warn", "Warnings", "ds_latest", "SUM(`is_warning`)", "sum(is_warning)", 3, 2, desc="Latest run"),
        counter("kpi_pass", "Passed checks", "ds_latest", "SUM(`is_pass`)", "sum(is_pass)", 6, 2, desc="Latest run"),
        counter("kpi_expected", "Expected differences", "ds_latest", "SUM(`is_expected`)", "sum(is_expected)", 9, 2,
                desc="Legitimate differences explained by rules"),
        bar("status_by_source", "Check status by source system", "ds_latest",
            ("system_id", "`system_id`", "Source system"), ("count(check_type)", "COUNT(`check_type`)", "Checks"),
            ("status", "`status`", "Status"), (0, 5, 6, 6), status_colors=True),
        bar("status_by_pair", "Check status by layer pair", "ds_latest",
            ("layer_pair", "`layer_pair`", "Layer pair"), ("count(check_type)", "COUNT(`check_type`)", "Checks"),
            ("status", "`status`", "Status"), (6, 5, 6, 6), status_colors=True),
        bar("layer_counts", "Record counts across Source, Landing, Bronze, Silver", "ds_counts",
            ("dataset_id", "`dataset_id`", "Dataset"), ("sum(rows)", "SUM(`rows`)", "Rows"),
            ("layer", "`layer`", "Layer"), (0, 11, 12, 6), layout="group"),
        table("count_table", "Count mismatches between layers (unexplained = actual − expected after rules)",
              "ds_count_table", [("dataset_id", "Dataset"), ("window_kind", "Window"), ("source_rows", "Source"),
                                 ("landing_rows", "Landing"), ("bronze_rows", "Bronze"), ("silver_rows", "Silver"),
                                 ("src_lnd_unexplained", "Src↔Lnd"), ("lnd_brz_unexplained", "Lnd↔Brz"),
                                 ("brz_slv_unexplained", "Brz↔Slv"), ("src_slv_unexplained", "Src↔Slv")], 0, 17, 12, 5),
        line_multi("trend", "Historical reconciliation trend (checks per run)", "ds_runs",
                   ("started_at", "`started_at`"),
                   [("sum(n_pass)", "SUM(`n_pass`)", "Pass"), ("sum(n_warning)", "SUM(`n_warning`)", "Warning"),
                    ("sum(n_fail)", "SUM(`n_fail`)", "Fail"), ("sum(n_error)", "SUM(`n_error`)", "Error")],
                   (0, 22, 8, 6)),
        table("last_success", "Last successful reconciliation", "ds_last_success",
              [("scope", "Scope"), ("last_success_at", "Last success (UTC)")], 8, 22, 4, 6),
        table("failures", "Failed validations & exception details", "ds_failures",
              [("dataset_id", "Dataset"), ("layer_pair", "Pair"), ("check_type", "Check"), ("status", "Status"),
               ("severity", "Severity"), ("observed", "Observed"), ("root_cause", "Root cause")], 0, 28, 12, 8),
    ]
    drill = [
        text("drill_title", ["## Drill-down\n", "\n", "Schema/type differences (column level), Silver duplicates, "
                                                    "missing and mismatched records, and record-level samples."], 0, 0, 12, 2),
        table("findings", "Schema & data-type mismatches (column level)", "ds_findings",
              [("dataset_id", "Dataset"), ("layer_pair", "Pair"), ("check_type", "Check"), ("column_name", "Column"),
               ("finding", "Finding"), ("level", "Level"), ("expected", "Expected"), ("actual", "Actual"),
               ("object_name", "Object")], 0, 2, 12, 6),
        table("dupes", "Duplicate records in Silver", "ds_dupes",
              [("dataset_id", "Dataset"), ("check_type", "Check"), ("key_type", "Key"), ("status", "Status"),
               ("duplicate_groups", "Groups"), ("surplus_rows", "Surplus rows"), ("root_cause", "Root cause")], 0, 8, 12, 6),
        bar("records_bar", "Missing / additional / rejected / mismatched records", "ds_records",
            ("dataset_id", "`dataset_id`", "Dataset"), ("sum(missing)", "SUM(`missing`)", "Missing"), None,
            (0, 14, 6, 6)),
        table("records", "Missing and mismatched records by check", "ds_records",
              [("dataset_id", "Dataset"), ("layer_pair", "Pair"), ("check_type", "Check"), ("status", "Status"),
               ("missing", "Missing"), ("additional", "Additional"), ("rejected", "Rejected"),
               ("mismatched", "Mismatched")], 6, 14, 6, 6),
        table("samples", "Record-level samples", "ds_samples",
              [("dataset_id", "Dataset"), ("layer_pair", "Pair"), ("check_type", "Check"), ("issue", "Issue"),
               ("record_key", "Record key"), ("column_name", "Column"), ("left_value", "Left"),
               ("right_value", "Right"), ("batch_id", "Batch")], 0, 20, 12, 8),
    ]
    # records_bar: show all four measures
    rb = drill[3]["widget"]
    rb["queries"][0]["query"]["fields"] = [{"name": "dataset_id", "expression": "`dataset_id`"},
                                           {"name": "sum(missing)", "expression": "SUM(`missing`)"},
                                           {"name": "sum(additional)", "expression": "SUM(`additional`)"},
                                           {"name": "sum(rejected)", "expression": "SUM(`rejected`)"},
                                           {"name": "sum(mismatched)", "expression": "SUM(`mismatched`)"}]
    rb["spec"]["encodings"]["y"] = {"scale": {"type": "quantitative"}, "fields": [
        {"fieldName": "sum(missing)", "displayName": "Missing"}, {"fieldName": "sum(additional)", "displayName": "Additional"},
        {"fieldName": "sum(rejected)", "displayName": "Rejected"}, {"fieldName": "sum(mismatched)", "displayName": "Mismatched"}]}
    _ = pct
    return {
        "datasets": [{"name": k, "displayName": v[0], "queryLines": [v[1] + " "]} for k, v in DATASETS.items()],
        "pages": [
            {"name": "overview", "displayName": "Overview", "pageType": "PAGE_TYPE_CANVAS", "layoutVersion": "GRID_V1",
             "layout": overview},
            {"name": "drilldown", "displayName": "Drill-down", "pageType": "PAGE_TYPE_CANVAS",
             "layoutVersion": "GRID_V1", "layout": drill},
        ],
        "uiSettings": {"theme": {
            "canvasBackgroundColor": {"light": "#F7F8FA", "dark": "#0B1722"},
            "widgetBackgroundColor": {"light": "#FFFFFF", "dark": "#10202E"},
            "widgetBorderColor": {"light": "#FFFFFF", "dark": "#10202E"},
            "fontColor": {"light": "#11171C", "dark": "#E8ECF0"},
            "selectionColor": {"light": "#2272B4", "dark": "#8ACAFF"},
            "visualizationColors": ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#56B4E9", "#F0E442"],
            "widgetHeaderAlignment": "LEFT"}},
    }


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recon.lvdash.json")
    with open(out, "w") as fh:
        json.dump(build(), fh, indent=1)
    if "--print-sql" in sys.argv:
        for k, v in DATASETS.items():
            print(f"-- {k}\n{v[1]};")
    print(f"wrote {out}")
