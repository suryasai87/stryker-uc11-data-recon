"""Delta table definitions for the framework schema (results, audit, watermarks, alerts and the published config).

One declaration per table drives: the CREATE TABLE DDL (with table + column COMMENTs, so Unity Catalog, Genie and
the app's ER explorer all read the same descriptions), the Spark row conversion used by the writers, and the views
the dashboards query. Pure Python — no Spark import.
"""
from __future__ import annotations

from typing import Any

from recon.config import ENTITIES, ENTITY_ORDER

# A field is (name, type, comment); type is a Spark type string or ("array", [fields]) / ("struct", [fields]).
FINDING = [
    ("column_name", "string", "Canonical or physical column the finding is about."),
    ("finding", "string", "CASE_ONLY | MISSING | ADDITIONAL | TYPE_MISMATCH | VALUE_MISMATCH | NULLS_INTRODUCED | NULLS | ..."),
    ("level", "string", "PASS | WARNING | FAIL | EXPECTED | INFO."),
    ("object_name", "string", "Layer object the finding was observed on."),
    ("left_value", "string", "Expected / left-hand value (name, type or value)."),
    ("right_value", "string", "Actual / right-hand value."),
    ("affected", "bigint", "Number of affected rows or cells."),
    ("detail", "string", "Pattern or explanation."),
]
CHECK = [
    ("check_type", "string", "Check from the rule catalogue."),
    ("rule_id", "string", "Resolved rule (dataset override or '*' default)."),
    ("severity", "string", "CRITICAL | HIGH | MEDIUM | LOW."),
    ("status", "string", "PASS | WARNING | FAIL | ERROR | SKIPPED."),
    ("classification", "string", "MATCH | EXPECTED_DIFFERENCE | DISCREPANCY | NOT_EVALUATED."),
    ("observed", "double", "Graded value (unexplained difference in rows or %)."),
    ("warn_threshold", "double", "WARNING above this value."),
    ("fail_threshold", "double", "FAIL above this value."),
    ("threshold_unit", "string", "ABS | PCT."),
    ("metrics_json", "string", "All metrics of the check as JSON."),
    ("root_cause", "string", "Suggested root cause (deterministic, explainable)."),
    ("duration_ms", "bigint", "Execution time of the check."),
    ("findings", ("array", FINDING), "Column-level findings."),
]
SAMPLE = [
    ("check_type", "string", "Check that produced the sample."),
    ("issue", "string", "MISSING_ON_RIGHT | EXTRA_ON_RIGHT | VALUE_MISMATCH | NULL_INTRODUCED | DUPLICATE | ..."),
    ("record_key", "string", "Primary-key values (k1|k2)."),
    ("column_name", "string", "Column (value-level samples)."),
    ("left_value", "string", "Left-hand value."),
    ("right_value", "string", "Right-hand value."),
    ("batch_id", "string", "Ingestion batch of the record, when known."),
]

TABLES: dict[str, dict[str, Any]] = {
    "recon_run": {
        "comment": "One row per reconciliation run (Databricks Workflows job run): trigger, config version, timings and "
                   "the overall Pass/Warning/Fail outcome. Full history is kept for audit and trend analysis.",
        "cluster_by": ["run_date"],
        "fields": [
            ("run_id", "string", "Run identifier (the job run id)."),
            ("run_date", "date", "Execution date (UTC)."),
            ("job_id", "bigint", "Databricks job id."),
            ("job_run_id", "bigint", "Databricks job run id."),
            ("trigger_type", "string", "SCHEDULED | ON_DEMAND | MANUAL."),
            ("requested_by", "string", "User who triggered an on-demand run."),
            ("mode", "string", "auto (dataset load type) | full (force full comparison)."),
            ("dataset_filter", "string", "Comma list of datasets, or * for all."),
            ("config_version", "int", "Published configuration version the run executed."),
            ("started_at", "timestamp", "Run start."),
            ("ended_at", "timestamp", "Run end (null while running)."),
            ("status", "string", "RUNNING | SUCCEEDED | PARTIAL | FAILED (execution status of the framework)."),
            ("result", "string", "Overall reconciliation outcome: PASS | WARNING | FAIL (worst unit)."),
            ("datasets", "int", "Datasets reconciled."),
            ("units", "int", "Dataset × layer-pair units evaluated."),
            ("checks", "int", "Checks evaluated."),
            ("n_pass", "int", "Checks that passed."),
            ("n_warning", "int", "Checks with warnings."),
            ("n_fail", "int", "Checks that failed."),
            ("n_error", "int", "Checks that could not run."),
            ("n_skipped", "int", "Checks skipped (empty incremental window)."),
            ("n_expected", "int", "Checks whose difference was fully explained by expected rules."),
            ("message", "string", "Summary or framework error."),
            ("config_snapshot", "string", "The complete published configuration the run executed (JSON) — runs are "
                                          "reproducible even after later publishes."),
        ],
    },
    "recon_check_result": {
        "comment": "Reconciliation results at dataset × layer-pair grain (Source↔Landing, Landing↔Bronze, Bronze↔Silver, "
                   "Source↔Silver, Silver DQ) with the nested checks and their column-level findings. Retains the latest "
                   "runs (retention_runs); views v_check_result / v_findings flatten it.",
        "cluster_by": ["run_date", "dataset_id"],
        "fields": [
            ("run_id", "string", "Run (recon_run.run_id)."),
            ("run_date", "date", "Execution date."),
            ("dataset_id", "string", "Dataset (cfg_dataset.dataset_id)."),
            ("system_id", "string", "Source system."),
            ("layer_pair", "string", "SRC_LND | LND_BRZ | BRZ_SLV | SRC_SLV | SLV_DQ."),
            ("left_layer", "string", "Left layer."),
            ("right_layer", "string", "Right layer (null for SLV_DQ)."),
            ("left_object", "string", "Left object name."),
            ("right_object", "string", "Right object name."),
            ("window_kind", "string", "FULL | SNAPSHOT | INCREMENTAL | EMPTY."),
            ("window_batches", ("array", "string"), "Batches in the window."),
            ("window_note", "string", "How the window was chosen."),
            ("window_wm_to", "string", "Extraction watermark (cut-off) of the window, when known."),
            ("left_count", "bigint", "Left rows in the window."),
            ("right_count", "bigint", "Right rows in the window."),
            ("expected_right_count", "bigint", "Right rows expected after expected rules."),
            ("unexplained_diff", "bigint", "right − expected right."),
            ("left_total", "bigint", "Left rows in the whole object."),
            ("right_total", "bigint", "Right rows in the whole object."),
            ("status", "string", "Worst check status of the unit."),
            ("classification", "string", "MATCH | EXPECTED_DIFFERENCE | DISCREPANCY | NOT_EVALUATED."),
            ("n_checks", "int", "Checks evaluated."),
            ("n_pass", "int", "Passed."),
            ("n_warning", "int", "Warnings."),
            ("n_fail", "int", "Failed."),
            ("n_error", "int", "Errors."),
            ("root_cause", "string", "Headline root cause (worst check)."),
            ("checks", ("array", CHECK), "Per-check results."),
            ("attempts", "int", "Attempts used (retries)."),
            ("error", "string", "Exception when the unit could not run."),
            ("started_at", "timestamp", "Unit start."),
            ("ended_at", "timestamp", "Unit end."),
            ("task_key", "string", "Workflow task that evaluated the unit."),
        ],
    },
    "recon_failure_detail": {
        "comment": "Sample records behind failed / warning checks (record-level drill-down), one row per dataset × layer "
                   "pair × run, bounded by cfg_dataset.sample_limit per check.",
        "cluster_by": ["run_date", "dataset_id"],
        "fields": [
            ("run_id", "string", "Run."),
            ("run_date", "date", "Execution date."),
            ("dataset_id", "string", "Dataset."),
            ("layer_pair", "string", "Layer pair."),
            ("sample_count", "int", "Samples stored."),
            ("samples", ("array", SAMPLE), "Sample records."),
        ],
    },
    "recon_audit": {
        "comment": "Audit history of every workflow task execution: start/end, attempts, datasets processed, errors.",
        "cluster_by": ["run_id"],
        "fields": [
            ("run_id", "string", "Run."),
            ("task_key", "string", "prepare | src_vs_landing | ... | summarize_alert."),
            ("layer_pair", "string", "Layer pair (pair tasks)."),
            ("event", "string", "TASK_COMPLETED | TASK_FAILED | RUN_STARTED | RUN_FINALIZED | RETENTION."),
            ("status", "string", "OK | PARTIAL | FAILED."),
            ("started_at", "timestamp", "Start."),
            ("ended_at", "timestamp", "End."),
            ("datasets_ok", "int", "Datasets evaluated."),
            ("datasets_error", "int", "Datasets that errored after retries."),
            ("retries", "int", "Retries used across datasets."),
            ("message", "string", "Details / exception."),
        ],
    },
    "recon_watermark": {
        "comment": "Incremental state: the last batch each dataset × layer pair reconciled (the next incremental window "
                   "starts after it).",
        "cluster_by": [],
        "fields": [
            ("dataset_id", "string", "Dataset."),
            ("layer_pair", "string", "Layer pair."),
            ("last_batch_id", "string", "Newest batch reconciled."),
            ("last_watermark", "string", "Extraction watermark of that batch."),
            ("last_run_id", "string", "Run that advanced it."),
            ("updated_at", "timestamp", "When it advanced."),
        ],
    },
    "recon_alert": {
        "comment": "Alerts raised by failed critical/high checks and framework errors; the app's notification service "
                   "routes them (Teams / email adapters, simulated when not configured).",
        "cluster_by": [],
        "fields": [
            ("alert_id", "string", "Alert id (run|dataset|pair)."),
            ("run_id", "string", "Run."),
            ("dataset_id", "string", "Dataset (null for run-level alerts)."),
            ("layer_pair", "string", "Layer pair."),
            ("severity", "string", "CRITICAL | HIGH | MEDIUM."),
            ("title", "string", "Alert title."),
            ("message", "string", "Alert body (root cause)."),
            ("created_at", "timestamp", "Raised at."),
        ],
    },
}

SPARK_TYPE = {"str": "string", "int": "int", "float": "double", "bool": "boolean", "json": "string"}


def config_tables() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name in ENTITY_ORDER:
        e = ENTITIES[name]
        out[e.table] = {
            "comment": f"Published reconciliation metadata — {e.label}: {e.comment} Authored and approved in the app "
                       f"(Lakebase), published here with a config_version; the engine reads only this copy.",
            "cluster_by": [],
            "fields": [(c.name, SPARK_TYPE[c.type], c.comment) for c in e.columns]
                      + [("config_version", "int", "Published configuration version.")],
        }
    out["cfg_version"] = {
        "comment": "Commit marker of each published configuration version (written last by the publisher; the engine "
                   "executes the newest version whose rows are all present).",
        "cluster_by": [],
        "fields": [
            ("config_version", "int", "Version."),
            ("published_at", "timestamp", "When."),
            ("published_by", "string", "Publisher."),
            ("change_ids", "string", "Approved change requests included."),
            ("row_counts", "string", "Rows per config table (JSON)."),
            ("checksum", "string", "SHA-256 of the published rows."),
            ("notes", "string", "Publisher's note."),
        ],
    }
    return out


def _type_sql(t: Any) -> str:
    if isinstance(t, tuple):
        kind, inner = t
        if kind == "array":
            if isinstance(inner, str):
                return f"array<{inner}>"
            return "array<struct<" + ", ".join(f"{n}: {_type_sql(tt)}" for n, tt, _ in inner) + ">>"
        return "struct<" + ", ".join(f"{n}: {_type_sql(tt)}" for n, tt, _ in inner) + ">"
    return t


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def create_sql(fq_table: str, spec_: dict[str, Any]) -> str:
    cols = ",\n  ".join(f"`{n}` {_type_sql(t)} COMMENT '{_esc(c)}'" for n, t, c in spec_["fields"])
    cluster = f"\nCLUSTER BY ({', '.join(spec_['cluster_by'])})" if spec_.get("cluster_by") else ""
    return (f"CREATE TABLE IF NOT EXISTS {fq_table} (\n  {cols}\n) USING DELTA{cluster}\n"
            f"COMMENT '{_esc(spec_['comment'])}'\n"
            "TBLPROPERTIES ('delta.enableChangeDataFeed' = 'true')")


def ddl_schema(spec_: dict[str, Any]) -> str:
    return ", ".join(f"`{n}` {_type_sql(t)}" for n, t, _ in spec_["fields"])


def to_row(fields: list, value: dict) -> tuple:
    """Dict → tuple in field order (recursively for nested structs/arrays) for spark.createDataFrame."""
    out = []
    for name, t, _ in fields:
        v = value.get(name)
        if isinstance(t, tuple) and v is not None:
            kind, inner = t
            if kind == "array" and not isinstance(inner, str):
                v = [to_row(inner, x) for x in v]
            elif kind == "struct":
                v = to_row(inner, v)
        out.append(v)
    return tuple(out)


def view_sql(fq: str) -> list[str]:
    """Views over the results (fq = `catalog`.`schema`). Dashboards and the app query these."""
    return [
        f"""CREATE OR REPLACE VIEW {fq}.v_check_result
COMMENT 'One row per check: run × dataset × layer pair × check, flattened from recon_check_result.'
AS SELECT r.run_id, r.run_date, r.dataset_id, r.system_id, r.layer_pair, r.left_layer, r.right_layer,
  r.left_object, r.right_object, r.window_kind, r.left_count, r.right_count, r.expected_right_count,
  r.unexplained_diff, r.status AS unit_status, c.check_type, c.rule_id, c.severity, c.status, c.classification,
  c.observed, c.warn_threshold, c.fail_threshold, c.threshold_unit, c.root_cause, c.metrics_json, c.duration_ms,
  size(c.findings) AS n_findings, r.started_at, r.ended_at
FROM {fq}.recon_check_result r LATERAL VIEW explode(r.checks) x AS c""",
        f"""CREATE OR REPLACE VIEW {fq}.v_findings
COMMENT 'Column-level findings (schema, data type, nulls, value mismatches) flattened from the checks.'
AS SELECT r.run_id, r.run_date, r.dataset_id, r.system_id, r.layer_pair, c.check_type, c.status AS check_status,
  f.column_name, f.finding, f.level, f.object_name, f.left_value, f.right_value, f.affected, f.detail
FROM {fq}.recon_check_result r LATERAL VIEW explode(r.checks) x AS c LATERAL VIEW explode(c.findings) y AS f""",
        f"""CREATE OR REPLACE VIEW {fq}.v_failure_samples
COMMENT 'Record-level samples behind failed or warning checks.'
AS SELECT d.run_id, d.run_date, d.dataset_id, d.layer_pair, s.check_type, s.issue, s.record_key, s.column_name,
  s.left_value, s.right_value, s.batch_id
FROM {fq}.recon_failure_detail d LATERAL VIEW explode(d.samples) x AS s""",
        f"""CREATE OR REPLACE VIEW {fq}.v_layer_counts
COMMENT 'Record counts per run and dataset across Source, Landing, Bronze and Silver (window and whole object).'
AS SELECT run_id, run_date, dataset_id, system_id,
  max(CASE WHEN layer_pair = 'SRC_LND' THEN left_count END) AS source_rows,
  max(CASE WHEN layer_pair = 'SRC_LND' THEN right_count END) AS landing_rows,
  max(CASE WHEN layer_pair = 'LND_BRZ' THEN right_count END) AS bronze_rows,
  max(CASE WHEN layer_pair = 'BRZ_SLV' THEN right_count END) AS silver_rows,
  max(CASE WHEN layer_pair = 'SRC_LND' THEN left_total END) AS source_total,
  max(CASE WHEN layer_pair = 'SRC_LND' THEN right_total END) AS landing_total,
  max(CASE WHEN layer_pair = 'LND_BRZ' THEN right_total END) AS bronze_total,
  max(CASE WHEN layer_pair = 'BRZ_SLV' THEN right_total END) AS silver_total,
  max(CASE WHEN layer_pair = 'SRC_LND' THEN unexplained_diff END) AS src_lnd_unexplained,
  max(CASE WHEN layer_pair = 'LND_BRZ' THEN unexplained_diff END) AS lnd_brz_unexplained,
  max(CASE WHEN layer_pair = 'BRZ_SLV' THEN unexplained_diff END) AS brz_slv_unexplained,
  max(CASE WHEN layer_pair = 'SRC_SLV' THEN unexplained_diff END) AS src_slv_unexplained,
  max(window_kind) AS window_kind
FROM {fq}.recon_check_result GROUP BY run_id, run_date, dataset_id, system_id""",
        f"""CREATE OR REPLACE VIEW {fq}.v_run_trend
COMMENT 'Run history for trend analysis (all runs).'
AS SELECT run_id, run_date, started_at, ended_at, trigger_type, mode, config_version, status, result, datasets, units,
  checks, n_pass, n_warning, n_fail, n_error, n_skipped, n_expected,
  round(100.0 * n_pass / nullif(checks - n_skipped, 0), 1) AS pass_rate_pct
FROM {fq}.recon_run""",
        f"""CREATE OR REPLACE VIEW {fq}.v_latest_unit
COMMENT 'Latest result of every dataset × layer pair (drives the current-status dashboard tiles).'
AS SELECT * FROM (SELECT r.*, row_number() OVER (PARTITION BY dataset_id, layer_pair ORDER BY started_at DESC) AS rn
  FROM {fq}.recon_check_result r) WHERE rn = 1""",
        f"""CREATE OR REPLACE VIEW {fq}.v_last_success
COMMENT 'Last successful reconciliation: newest run that completed, and per dataset the newest run with no FAIL/ERROR.'
AS SELECT 'RUN' AS scope, CAST(NULL AS string) AS dataset_id, max(ended_at) AS last_success_at
  FROM {fq}.recon_run WHERE status IN ('SUCCEEDED')
UNION ALL
SELECT 'DATASET', dataset_id, max(ended_at) FROM (
  SELECT run_id, dataset_id, max(ended_at) AS ended_at,
         max(CASE WHEN status IN ('FAIL', 'ERROR') THEN 1 ELSE 0 END) AS bad
  FROM {fq}.recon_check_result GROUP BY run_id, dataset_id) WHERE bad = 0 GROUP BY dataset_id""",
    ]
