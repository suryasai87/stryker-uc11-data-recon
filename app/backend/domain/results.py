"""Reconciliation results — read from the Delta results tables through the SQL warehouse (TTL-cached), summarised for
the dashboard, and mirrored into Lakebase (run_summary) after every run for instant first paint.

``summarize(run, units)`` is pure: the same function builds the Lakebase mirror at ingestion time and the warehouse
tier's payload on the fly, so both tiers return identical shapes.
"""
from __future__ import annotations

from typing import Any

from recon import spec

from backend.core import tiers, warehouse
from backend.core.config import get_settings
from backend.core.jsonutil import clean, loads

TTL = 45.0
RUN_COLS = ("run_id, run_date, job_id, job_run_id, trigger_type, requested_by, mode, dataset_filter, config_version, "
            "started_at, ended_at, status, result, datasets, units, checks, n_pass, n_warning, n_fail, n_error, "
            "n_skipped, n_expected, message")
UNIT_COLS = ("run_id, run_date, dataset_id, system_id, layer_pair, left_layer, right_layer, left_object, right_object, "
             "window_kind, window_batches, window_note, left_count, right_count, expected_right_count, unexplained_diff, "
             "left_total, right_total, status, classification, n_checks, n_pass, n_warning, n_fail, n_error, root_cause, "
             "to_json(checks) AS checks_json, attempts, error, started_at, ended_at, task_key")
SEV_RANK = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}


def _q(sql: str, params: dict | None = None, key: str | None = None, ttl: float = TTL) -> list[dict]:
    if key is None:
        return warehouse.query(sql, params)
    return tiers.cached(key, ttl, lambda: warehouse.query(sql, params))


# --------------------------------------------------------------------------------------------------------------------
# Warehouse reads
# --------------------------------------------------------------------------------------------------------------------


def wh_runs(limit: int = 100) -> list[dict]:
    s = get_settings()
    return _q(f"SELECT {RUN_COLS} FROM {s.uc('recon_run')} ORDER BY started_at DESC LIMIT {int(limit)}",
              key=f"runs:{limit}")


def wh_run(run_id: str) -> dict | None:
    s = get_settings()
    rows = _q(f"SELECT {RUN_COLS} FROM {s.uc('recon_run')} WHERE run_id = :run_id", {"run_id": run_id},
              key=f"run:{run_id}")
    return rows[0] if rows else None


def _parse_unit(u: dict) -> dict:
    checks = loads(u.pop("checks_json", None), []) or []
    for c in checks:
        c["metrics"] = loads(c.pop("metrics_json", None), {}) or {}
        c["label"] = spec.check_label(c.get("check_type"))
    u["checks"] = checks
    if isinstance(u.get("window_batches"), str):
        u["window_batches"] = loads(u["window_batches"], [])
    u["pair_label"] = spec.PAIRS[u["layer_pair"]].label if u.get("layer_pair") in spec.PAIRS else u.get("layer_pair")
    return u


def wh_units(run_id: str, dataset_id: str | None = None) -> list[dict]:
    s = get_settings()
    where = "run_id = :run_id" + (" AND dataset_id = :dataset_id" if dataset_id else "")
    params = {"run_id": run_id, **({"dataset_id": dataset_id} if dataset_id else {})}
    rows = _q(f"SELECT {UNIT_COLS} FROM {s.uc('recon_check_result')} WHERE {where} ORDER BY dataset_id, layer_pair",
              params, key=f"units:{run_id}:{dataset_id}")
    return [_parse_unit(dict(r)) for r in rows]


def wh_samples(run_id: str, dataset_id: str | None = None, pair: str | None = None) -> list[dict]:
    s = get_settings()
    where, params = ["run_id = :run_id"], {"run_id": run_id}
    if dataset_id:
        where.append("dataset_id = :dataset_id")
        params["dataset_id"] = dataset_id
    if pair:
        where.append("layer_pair = :pair")
        params["pair"] = pair
    return _q(f"SELECT run_id, dataset_id, layer_pair, check_type, issue, record_key, column_name, left_value, "
              f"right_value, batch_id FROM {s.uc('v_failure_samples')} WHERE {' AND '.join(where)} "
              f"ORDER BY dataset_id, layer_pair, check_type, record_key LIMIT 500", params,
              key=f"samples:{run_id}:{dataset_id}:{pair}")


def wh_last_success() -> dict:
    s = get_settings()
    rows = _q(f"SELECT scope, dataset_id, last_success_at FROM {s.uc('v_last_success')}", key="last_success")
    run_level = next((r["last_success_at"] for r in rows if r["scope"] == "RUN"), None)
    return {"run": run_level, "datasets": {r["dataset_id"]: r["last_success_at"] for r in rows if r["scope"] == "DATASET"}}


def wh_audit(run_id: str) -> list[dict]:
    s = get_settings()
    return _q(f"SELECT run_id, task_key, layer_pair, event, status, started_at, ended_at, datasets_ok, datasets_error, "
              f"retries, message FROM {s.uc('recon_audit')} WHERE run_id = :run_id ORDER BY started_at",
              {"run_id": run_id}, key=f"audit:{run_id}")


def wh_alerts(run_id: str | None = None) -> list[dict]:
    s = get_settings()
    if run_id:
        return _q(f"SELECT * FROM {s.uc('recon_alert')} WHERE run_id = :run_id ORDER BY severity, alert_id",
                  {"run_id": run_id}, key=f"alerts:{run_id}")
    return _q(f"SELECT * FROM {s.uc('recon_alert')} ORDER BY created_at DESC LIMIT 100", key="alerts:all")


def wh_dataset_history(dataset_id: str) -> list[dict]:
    s = get_settings()
    return _q(f"SELECT r.run_id, r.layer_pair, r.status, r.n_pass, r.n_warning, r.n_fail, r.n_error, r.left_count, "
              f"r.right_count, r.unexplained_diff, r.window_kind, r.started_at FROM {s.uc('recon_check_result')} r "
              f"WHERE r.dataset_id = :d ORDER BY r.started_at", {"d": dataset_id}, key=f"history:{dataset_id}")


def wh_planted() -> list[dict]:
    s = get_settings()
    return _q(f"SELECT defect_id, dataset_id, layer_pair, check_type, expected_status, scenario, description "
              f"FROM {s.uc('demo_planted_defect')} ORDER BY defect_id", key="planted", ttl=600)


def wh_watermarks() -> list[dict]:
    s = get_settings()
    return _q(f"SELECT dataset_id, layer_pair, last_batch_id, last_watermark, last_run_id, updated_at "
              f"FROM {s.uc('recon_watermark')} ORDER BY dataset_id, layer_pair", key="watermarks")


# --------------------------------------------------------------------------------------------------------------------
# Pure summary (shared by the Lakebase mirror and the warehouse tier)
# --------------------------------------------------------------------------------------------------------------------


def summarize(run: dict, units: list[dict]) -> dict:
    by_ds: dict[str, dict] = {}
    for u in units:
        d = by_ds.setdefault(u["dataset_id"], {"dataset_id": u["dataset_id"], "system_id": u.get("system_id"),
                                                "pairs": {}, "n_pass": 0, "n_warning": 0, "n_fail": 0, "n_error": 0,
                                                "n_checks": 0, "statuses": []})
        d["pairs"][u["layer_pair"]] = {"status": u["status"], "classification": u.get("classification"),
                                       "left_count": u.get("left_count"), "right_count": u.get("right_count"),
                                       "unexplained_diff": u.get("unexplained_diff"), "window_kind": u.get("window_kind")}
        for k in ("n_pass", "n_warning", "n_fail", "n_error", "n_checks"):
            d[k] += int(u.get(k) or 0)
        d["statuses"].append(u["status"])
    datasets = []
    for d in by_ds.values():
        d["status"] = spec.worst(d.pop("statuses"))
        datasets.append(d)
    datasets.sort(key=lambda d: (-spec.status_rank(d["status"]), d["dataset_id"]))
    sources: dict[str, dict] = {}
    for d in datasets:
        s = sources.setdefault(d["system_id"] or "?", {"system_id": d["system_id"], "datasets": 0, "statuses": [],
                                                       "n_pass": 0, "n_warning": 0, "n_fail": 0, "n_error": 0})
        s["datasets"] += 1
        s["statuses"].append(d["status"])
        for k in ("n_pass", "n_warning", "n_fail", "n_error"):
            s[k] += d[k]
    by_source = []
    for s in sources.values():
        s["status"] = spec.worst(s.pop("statuses"))
        by_source.append(s)
    by_source.sort(key=lambda s: s["system_id"] or "")
    layer_counts = []
    for d in datasets:
        p = d["pairs"]
        layer_counts.append({
            "dataset_id": d["dataset_id"], "system_id": d["system_id"],
            "source": (p.get("SRC_LND") or {}).get("left_count"), "landing": (p.get("SRC_LND") or {}).get("right_count"),
            "bronze": (p.get("LND_BRZ") or {}).get("right_count"), "silver": (p.get("BRZ_SLV") or {}).get("right_count"),
            "unexplained": {k: (p.get(k) or {}).get("unexplained_diff") for k in ("SRC_LND", "LND_BRZ", "BRZ_SLV", "SRC_SLV")},
            "window_kind": (p.get("SRC_LND") or {}).get("window_kind")})
    issues, schema_diffs, duplicates, record_issues = [], [], [], []
    for u in units:
        for c in u.get("checks") or []:
            m = c.get("metrics") or {}
            if c["status"] in ("FAIL", "WARNING", "ERROR"):
                issues.append({"dataset_id": u["dataset_id"], "system_id": u.get("system_id"),
                               "layer_pair": u["layer_pair"], "check_type": c["check_type"], "status": c["status"],
                               "severity": c.get("severity"), "observed": c.get("observed"),
                               "classification": c.get("classification"), "root_cause": c.get("root_cause")})
            if c["check_type"] in ("SCHEMA", "DATA_TYPE"):
                for f in c.get("findings") or []:
                    if f.get("level") in ("WARNING", "FAIL", "EXPECTED"):
                        schema_diffs.append({"dataset_id": u["dataset_id"], "layer_pair": u["layer_pair"],
                                             "check_type": c["check_type"], **{k: f.get(k) for k in (
                                                 "column_name", "finding", "level", "object_name", "left_value",
                                                 "right_value", "detail")}})
            if c["check_type"] in ("DUPLICATE_EXACT", "DUPLICATE_KEY"):
                duplicates.append({"dataset_id": u["dataset_id"], "check_type": c["check_type"],
                                   "key_type": m.get("key_type"), "key_columns": m.get("key_columns"),
                                   "groups": m.get("duplicate_groups", 0), "surplus_rows": m.get("surplus_rows", 0),
                                   "status": c["status"], "samples": m.get("samples") or []})
            if c["check_type"] in ("KEY_RECON", "COLUMN_VALUE"):
                record_issues.append({"dataset_id": u["dataset_id"], "layer_pair": u["layer_pair"],
                                      "check_type": c["check_type"], "status": c["status"],
                                      "missing": m.get("missing_count", 0), "extra": m.get("extra_count", 0),
                                      "rejected": m.get("rejected_count", 0), "mismatched": m.get("mismatched_rows", 0),
                                      "per_column": m.get("per_column") or {}})
    issues.sort(key=lambda i: (-spec.status_rank(i["status"]), -SEV_RANK.get(i.get("severity") or "LOW", 0),
                               i["dataset_id"], spec.PAIR_ORDER.index(i["layer_pair"]) if i["layer_pair"] in spec.PAIR_ORDER else 9))
    counts = {k: int(run.get(k) or 0) for k in ("checks", "n_pass", "n_warning", "n_fail", "n_error", "n_skipped",
                                                "n_expected", "units", "datasets")}
    return clean({"run": {k: run.get(k) for k in ("run_id", "job_run_id", "started_at", "ended_at", "status", "result",
                                                  "trigger_type", "requested_by", "mode", "config_version", "message")},
                  "counts": counts, "by_dataset": datasets, "by_source": by_source, "layer_counts": layer_counts,
                  "top_issues": issues[:40], "schema_diffs": schema_diffs, "duplicates": duplicates,
                  "record_issues": [r for r in record_issues if r["status"] != "PASS" or r["rejected"]]})


# --------------------------------------------------------------------------------------------------------------------
# Synthetic fallback (labelled; shown only when neither Lakebase nor the warehouse answers)
# --------------------------------------------------------------------------------------------------------------------


def synthetic_overview() -> dict:
    from recon import seed_config

    units = []
    for d in seed_config.DATASETS:
        for pair in spec.PAIR_ORDER:
            units.append({"dataset_id": d["dataset_id"], "system_id": d["system_id"], "layer_pair": pair,
                          "status": "SKIPPED", "classification": "NOT_EVALUATED", "left_count": None,
                          "right_count": None, "unexplained_diff": None, "n_checks": 0, "checks": []})
    run = {"run_id": "synthetic", "status": "NOT_RUN", "result": "PASS",
           "message": "Synthetic placeholder — no live results could be read", "datasets": len(seed_config.DATASETS)}
    return {"latest": summarize(run, units), "trend": [], "last_success": {"run": None, "datasets": {}},
            "has_runs": False}

