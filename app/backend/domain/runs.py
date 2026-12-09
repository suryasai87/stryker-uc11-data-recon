"""Workflow execution from the app: trigger the reconciliation / estate jobs (the app service principal holds
CAN_MANAGE_RUN), track them, and ingest every completed reconciliation run into Lakebase (run summary, triage items,
alert notifications). Ingestion is idempotent (keyed by run id) and runs in the background poller and on demand.
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from psycopg.types.json import Jsonb

from backend.core import lakebase, migrations, tiers, warehouse
from backend.core.config import get_settings, workspace_client
from backend.core.errors import Conflict, StoreUnavailable, ValidationFailed
from backend.core.jsonutil import clean, iso_ts
from backend.domain import notify, results, triage
from backend.domain.roles import Principal, require

log = logging.getLogger("recon.runs")
_ingest_lock = threading.Lock()
SCENARIOS = ("day1", "day2")


def _job_runs(job_id: int | None, limit: int = 10, active_only: bool = False) -> list[dict]:
    if not job_id:
        return []
    w = workspace_client()
    out = []
    for r in w.jobs.list_runs(job_id=job_id, limit=limit, active_only=active_only, expand_tasks=False):
        st = r.state
        out.append({"job_id": job_id, "run_id": r.run_id, "start_time": r.start_time, "end_time": r.end_time,
                    "life_cycle_state": getattr(getattr(st, "life_cycle_state", None), "value", None),
                    "result_state": getattr(getattr(st, "result_state", None), "value", None),
                    "state_message": getattr(st, "state_message", None),
                    "run_page_url": r.run_page_url,
                    "parameters": {p.name: p.value for p in (r.job_parameters or [])}})
        if len(out) >= limit:
            break
    return out


def _guard() -> None:
    if get_settings().kiosk:
        raise StoreUnavailable("the app is in read-only kiosk mode", code="kiosk")
    migrations.ensure()


def trigger_recon(p: Principal, mode: str = "auto", datasets: list[str] | None = None) -> dict:
    require(p, "run.trigger")
    s = get_settings()
    mode = (mode or "auto").lower()
    if mode not in ("auto", "full"):
        raise ValidationFailed("mode must be auto (dataset load type) or full")
    ds = sorted({d.strip() for d in (datasets or []) if d and d.strip()})
    if any(not d.replace(".", "").replace("_", "").isalnum() for d in ds):
        raise ValidationFailed("dataset ids may contain letters, digits, '.' and '_' only")
    if not s.recon_job_id:
        raise StoreUnavailable("RECON_JOB_ID is not configured for this deployment", code="not_configured")
    _guard()
    try:
        active = _job_runs(s.recon_job_id, 5, active_only=True)
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"the Jobs API is unavailable: {exc}", code="jobs_api") from exc
    if active:
        raise Conflict(f"a reconciliation run is already in progress (run {active[0]['run_id']})", code="run_active",
                       extra={"run": clean(active[0])})
    params = {"mode": mode, "datasets": ",".join(ds) if ds else "*", "trigger_type": "ON_DEMAND",
              "requested_by": p.email}
    w = workspace_client()
    try:
        waiter = w.jobs.run_now(job_id=s.recon_job_id, job_parameters=params)
        run_id = waiter.run_id if hasattr(waiter, "run_id") else waiter.response.run_id
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"could not start the job: {type(exc).__name__}: {str(exc)[:300]}", code="jobs_api") from exc
    with lakebase.connection() as conn:
        conn.execute("INSERT INTO run_request (job_kind, job_id, job_run_id, parameters, requested_by, life_cycle_state) "
                     "VALUES ('RECON', %s, %s, %s, %s, 'PENDING')", (s.recon_job_id, run_id, Jsonb(params), p.email))
    tiers.invalidate("runs:")
    return {"job_run_id": run_id, "parameters": params, "run_page_url": _run_url(s.recon_job_id, run_id)}


def trigger_estate(p: Principal, scenario: str) -> dict:
    require(p, "estate.simulate")
    s = get_settings()
    if scenario not in SCENARIOS:
        raise ValidationFailed(f"scenario must be one of {', '.join(SCENARIOS)}")
    if not s.estate_job_id:
        raise StoreUnavailable("RECON_ESTATE_JOB_ID is not configured", code="not_configured")
    _guard()
    if _job_runs(s.estate_job_id, 3, active_only=True) or _job_runs(s.recon_job_id, 3, active_only=True):
        raise Conflict("a job is already running — wait for it to finish before simulating the next load",
                       code="run_active")
    waiter = workspace_client().jobs.run_now(job_id=s.estate_job_id, job_parameters={"scenario": scenario})
    run_id = waiter.run_id if hasattr(waiter, "run_id") else waiter.response.run_id
    with lakebase.connection() as conn:
        conn.execute("INSERT INTO run_request (job_kind, job_id, job_run_id, parameters, requested_by, life_cycle_state) "
                     "VALUES ('ESTATE', %s, %s, %s, %s, 'PENDING')",
                     (s.estate_job_id, run_id, Jsonb({"scenario": scenario}), p.email))
    return {"job_run_id": run_id, "scenario": scenario, "run_page_url": _run_url(s.estate_job_id, run_id)}


def _run_url(job_id: int, run_id: int) -> str | None:
    from backend.core.config import workspace_host

    host = workspace_host()
    return f"{host}/jobs/{job_id}/runs/{run_id}" if host else None


def jobs_status() -> dict:
    """Live job state (Jobs API) + who triggered what (Lakebase). Never raises."""
    s = get_settings()
    out: dict[str, Any] = {"recon": [], "estate": [], "requests": [], "errors": []}
    try:
        out["recon"] = _job_runs(s.recon_job_id, 8)
        out["estate"] = _job_runs(s.estate_job_id, 5)
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"jobs api: {type(exc).__name__}: {str(exc)[:200]}")
    try:
        with lakebase.connection(timeout=5.0) as conn:
            out["requests"] = lakebase.fetch_all(conn, "SELECT * FROM run_request ORDER BY request_id DESC LIMIT 30")
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"lakebase: {getattr(exc, 'detail', exc)}")
    out["active"] = any(r["life_cycle_state"] in ("PENDING", "QUEUED", "RUNNING", "BLOCKED", "TERMINATING")
                        for r in out["recon"] + out["estate"])
    return clean(out)


def ingest_run(run_id: str) -> dict:
    """Mirror one completed run into Lakebase and create triage items + notifications. Idempotent."""
    tiers.invalidate()
    run = results.wh_run(run_id)
    if run is None or run.get("status") == "RUNNING":
        return {"run_id": run_id, "ingested": False, "reason": "run not finalized yet"}
    units = results.wh_units(run_id)
    samples = results.wh_samples(run_id)
    try:
        alerts = results.wh_alerts(run_id)
    except warehouse.WarehouseError:
        alerts = []
    summary = results.summarize(run, units)
    from backend.domain import configsvc

    try:
        crit = {d["dataset_id"]: d.get("criticality") for d in configsvc.published_rows().get("dataset", [])}
    except Exception:  # noqa: BLE001
        crit = {}
    with _ingest_lock, lakebase.connection() as conn, conn.transaction():
        done = conn.execute("SELECT 1 FROM run_summary WHERE run_id = %s", (str(run_id),)).fetchone()
        conn.execute(
            "INSERT INTO run_summary (run_id, job_run_id, started_at, ended_at, status, result, trigger_type, requested_by, "
            "mode, config_version, counts, summary) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (run_id) DO "
            "UPDATE SET status = EXCLUDED.status, result = EXCLUDED.result, ended_at = EXCLUDED.ended_at, "
            "counts = EXCLUDED.counts, summary = EXCLUDED.summary, ingested_at = now()",
            (str(run_id), run.get("job_run_id"), run.get("started_at"), run.get("ended_at"), run.get("status"),
             run.get("result"), run.get("trigger_type"), run.get("requested_by"), run.get("mode"),
             run.get("config_version"), Jsonb(summary["counts"]), Jsonb(summary)))
        sync = {"created": [], "reopened": [], "updated": 0, "rechecked": 0}
        sent = 0
        if not done:
            notify.seed_routes(conn)
            sync = triage.sync_from_run(conn, run, units, samples, crit)
            sent = triage.notify_new(conn, run, sync["created"] + sync["reopened"], alerts)
            c = summary["counts"]
            notify.enqueue(conn, kind="RUN_COMPLETE", severity=None, route_key="RUN",
                           subject=f"Reconciliation run {run_id} finished {run.get('status')} — result {run.get('result')}",
                           body=f"{c.get('checks')} checks: {c.get('n_pass')} pass, {c.get('n_warning')} warning, "
                                f"{c.get('n_fail')} fail, {c.get('n_error')} error; {c.get('n_expected')} expected "
                                f"difference(s). New triage items: {len(sync['created'])}, reopened: {len(sync['reopened'])}.",
                           payload={"run_id": run_id, "status": run.get("status")}, dedupe=f"run|{run_id}",
                           ref_type="run", ref_id=str(run_id))
        conn.execute("UPDATE run_request SET ingested_at = now(), life_cycle_state = 'TERMINATED', "
                     "result_state = coalesce(result_state, %s), finished_at = coalesce(finished_at, %s) "
                     "WHERE job_run_id = %s", ("SUCCESS" if run.get("status") == "SUCCEEDED" else run.get("status"),
                                                run.get("ended_at"), run.get("job_run_id")))
    notify.dispatch()
    return {"run_id": run_id, "ingested": True, "first_time": not done, "triage_created": len(sync["created"]),
            "triage_reopened": len(sync["reopened"]), "notifications": sent}


def poll() -> dict:
    """Background: refresh run_request states and ingest finished runs that are not mirrored yet. Never raises."""
    s = get_settings()
    out: dict[str, Any] = {"ingested": [], "errors": []}
    try:
        runs = _job_runs(s.recon_job_id, 10) + _job_runs(s.estate_job_id, 5)
    except Exception as exc:  # noqa: BLE001
        return {"errors": [f"jobs api: {exc}"]}
    try:
        with lakebase.connection(timeout=5.0) as conn:
            for r in runs:
                conn.execute("UPDATE run_request SET life_cycle_state = %s, result_state = %s, state_message = %s, "
                             "finished_at = CASE WHEN %s = 'TERMINATED' THEN coalesce(finished_at, now()) END "
                             "WHERE job_run_id = %s", (r["life_cycle_state"], r["result_state"], r["state_message"],
                                                       r["life_cycle_state"], r["run_id"]))
            mirrored = {row[0] for row in conn.execute("SELECT run_id FROM run_summary").fetchall()}
    except Exception as exc:  # noqa: BLE001
        return {"errors": [f"lakebase: {getattr(exc, 'detail', exc)}"]}
    for r in runs:
        if r["job_id"] != s.recon_job_id or r["life_cycle_state"] not in ("TERMINATED", "INTERNAL_ERROR"):
            continue
        if str(r["run_id"]) in mirrored:
            continue
        try:
            res = ingest_run(str(r["run_id"]))
            if res.get("ingested"):
                out["ingested"].append(res)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"ingest {r['run_id']}: {getattr(exc, 'detail', exc)}")
    return out


def overview() -> dict:
    """Dashboard payload: latest run summary + trend + last success (Lakebase mirror → warehouse → synthetic)."""
    def lb() -> dict:
        with lakebase.connection() as conn:
            rows = lakebase.fetch_all(conn, "SELECT run_id, job_run_id, started_at, ended_at, status, result, trigger_type, "
                                            "requested_by, mode, config_version, counts FROM run_summary "
                                            "ORDER BY started_at DESC LIMIT 60")
            if not rows:
                raise StoreUnavailable("no run has been mirrored to Lakebase yet", code="empty")
            latest = lakebase.fetch_all(conn, "SELECT summary FROM run_summary WHERE run_id = %s", (rows[0]["run_id"],))
        last_ok = next((r["ended_at"] for r in rows if r["status"] == "SUCCEEDED"), None)
        return {"latest": latest[0]["summary"], "trend": [_trend_row(r) for r in reversed(rows)],
                "last_success": {"run": iso_ts(last_ok) if last_ok else None, "datasets": {}}, "has_runs": True}

    def wh() -> dict:
        runs = results.wh_runs(60)
        if not runs:
            raise StoreUnavailable("no reconciliation run exists yet", code="empty")
        latest = runs[0]
        units = results.wh_units(latest["run_id"])
        ls = results.wh_last_success()
        trend = [_trend_row({**r, "counts": {k: r.get(k) for k in ("checks", "n_pass", "n_warning", "n_fail",
                                                                     "n_error", "n_skipped", "n_expected")}})
                 for r in reversed(runs)]
        return {"latest": results.summarize(latest, units), "trend": trend, "last_success": ls, "has_runs": True}

    payload = tiers.read("overview", lakebase=lb if lakebase.configured() else None, warehouse=wh,
                         synthetic=results.synthetic_overview)
    if payload.get("source") == "lakebase":
        try:
            payload["last_success"] = results.wh_last_success()
        except Exception:  # noqa: BLE001 — per-dataset last clean pass is optional enrichment
            pass
    return payload


def _trend_row(r: dict) -> dict:
    c = r.get("counts") or {}
    checks = int(c.get("checks") or 0) - int(c.get("n_skipped") or 0)
    return {"run_id": str(r.get("run_id")), "started_at": r.get("started_at"), "ended_at": r.get("ended_at"),
            "status": r.get("status"), "result": r.get("result"), "trigger_type": r.get("trigger_type"),
            "mode": r.get("mode"), "config_version": r.get("config_version"),
            "n_pass": int(c.get("n_pass") or 0), "n_warning": int(c.get("n_warning") or 0),
            "n_fail": int(c.get("n_fail") or 0), "n_error": int(c.get("n_error") or 0),
            "n_skipped": int(c.get("n_skipped") or 0), "n_expected": int(c.get("n_expected") or 0),
            "pass_rate": round(100.0 * int(c.get("n_pass") or 0) / checks, 1) if checks else None}
