"""HTTP API. Reads answer 200 with {source, as_of, degraded_reason, ...} (never 5xx); writes answer 2xx or a typed
error {detail, code} with 400 / 403 / 404 / 409 / 503."""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, Field

from recon import spec

from backend import __version__
from backend.core import lakebase, migrations, tiers, warehouse
from backend.core.breakers import BREAKERS
from backend.core.config import get_settings, workspace_host
from backend.core.errors import NotFound
from backend.domain import configsvc, notify, onboarding, platform, results, roles, runs, triage
from backend.domain.roles import Principal

router = APIRouter(prefix="/api")
P = Depends(roles.current)


# --------------------------------------------------------------------------------------------------------------------
# Platform
# --------------------------------------------------------------------------------------------------------------------


@router.get("/health")
def health() -> dict:
    from backend import background

    s = get_settings()
    host = workspace_host()
    lb: dict[str, Any] = {"configured": lakebase.configured()}
    if lakebase.configured():
        try:
            lb.update(ok=True, latency_ms=round(lakebase.ping(), 1))
        except Exception as exc:  # noqa: BLE001
            lb.update(ok=False, error=str(getattr(exc, "detail", exc))[:200])
    mig = migrations.state()
    tier = "lakebase" if lb.get("ok") else ("warehouse" if s.warehouse_id and not BREAKERS["warehouse"].is_open() else "synthetic")
    status = "ok" if lb.get("ok") and mig.get("status") == "ok" else "degraded"
    return {"status": status, "version": __version__, "tier": tier, "lakebase": lb,
            "warehouse": {"configured": bool(s.warehouse_id), **BREAKERS["warehouse"].state()},
            "migrations": {"status": mig.get("status"), "error": mig.get("error")},
            "background": {k: v for k, v in background.state().items() if k != "last_poll_result"},
            "channels": notify.channels(), "kiosk": s.kiosk, "app_name": s.app_name,
            "jobs": {"recon": s.recon_job_id, "estate": s.estate_job_id}, "dashboard_id": s.dashboard_id,
            "workspace_host": host or None,
            "dashboard_url": f"{host}/dashboardsv3/{s.dashboard_id}/published" if host and s.dashboard_id else None}


@router.get("/me")
def me(p: Principal = P) -> dict:
    return p.as_dict()


@router.get("/platform/resources")
def platform_resources() -> dict:
    try:
        return platform.resources()
    except Exception:  # noqa: BLE001 — the panel renders nothing rather than failing
        return {"groups": []}


@router.get("/data-model")
def data_model() -> dict:
    return platform.data_model()


# --------------------------------------------------------------------------------------------------------------------
# Results & runs
# --------------------------------------------------------------------------------------------------------------------


@router.get("/overview")
def overview() -> dict:
    return runs.overview()


@router.get("/runs")
def list_runs() -> dict:
    payload = tiers.read("runs", warehouse=lambda: {"runs": results.wh_runs(100)}, synthetic=lambda: {"runs": []})
    payload["jobs"] = runs.jobs_status()
    return payload


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> dict:
    def wh() -> dict:
        run = results.wh_run(run_id)
        if run is None:
            return {"run": None, "units": [], "audit": [], "alerts": []}
        return {"run": run, "units": results.wh_units(run_id), "audit": results.wh_audit(run_id),
                "alerts": results.wh_alerts(run_id)}
    return tiers.read("run_detail", warehouse=wh, synthetic=lambda: {"run": None, "units": [], "audit": [], "alerts": []})


@router.get("/results")
def results_view(run_id: str | None = None) -> dict:
    def wh() -> dict:
        all_runs = results.wh_runs(100)
        if not all_runs:
            return {"runs": [], "run_id": None, "units": [], "retained": []}
        retained = tiers.cached("retained", 45, lambda: [r["run_id"] for r in warehouse.query(
            f"SELECT DISTINCT run_id FROM {get_settings().uc('recon_check_result')}")])
        rid = run_id or next((r["run_id"] for r in all_runs if r["run_id"] in retained), all_runs[0]["run_id"])
        return {"runs": all_runs, "run_id": rid, "units": results.wh_units(rid), "retained": retained}
    return tiers.read("results", warehouse=wh,
                      synthetic=lambda: {"runs": [], "run_id": None, "units": [], "retained": []})


@router.get("/samples")
def samples(run_id: str, dataset_id: str | None = None, pair: str | None = None) -> dict:
    return tiers.read("samples", warehouse=lambda: {"samples": results.wh_samples(run_id, dataset_id, pair)},
                      synthetic=lambda: {"samples": []})


@router.get("/datasets")
def datasets() -> dict:
    cfg = configsvc.read_config()
    rows = cfg["rows"]
    out = []
    for d in rows.get("dataset", []):
        if d.get("row_status", "ACTIVE") != "ACTIVE":
            continue
        layers = {lo["layer"]: lo["object_name"] for lo in rows.get("layer_object", [])
                  if lo["dataset_id"] == d["dataset_id"] and lo.get("row_status", "ACTIVE") == "ACTIVE"}
        out.append({**{k: d.get(k) for k in ("dataset_id", "system_id", "business_name", "domain", "criticality",
                                             "load_type", "owner_team", "is_active")}, "layers": layers,
                    "columns": sum(1 for c in rows.get("column_map", []) if c["dataset_id"] == d["dataset_id"])})
    return {"datasets": out, "source": cfg["source"], "as_of": cfg["as_of"], "degraded_reason": cfg["degraded_reason"]}


@router.get("/datasets/{dataset_id}")
def dataset_detail(dataset_id: str, run_id: str | None = None) -> dict:
    cfg = configsvc.read_config()
    rows = cfg["rows"]
    ds = next((d for d in rows.get("dataset", []) if d["dataset_id"] == dataset_id), None)
    config = {"dataset": ds,
              "layers": [r for r in rows.get("layer_object", []) if r["dataset_id"] == dataset_id],
              "columns": sorted([r for r in rows.get("column_map", []) if r["dataset_id"] == dataset_id],
                                key=lambda r: r.get("ordinal") or 0),
              "rules": [r for r in rows.get("rule", []) if r["dataset_id"] in (dataset_id, "*")],
              "expected": [r for r in rows.get("expected_rule", []) if r["dataset_id"] == dataset_id]}

    def wh() -> dict:
        all_runs = results.wh_runs(100)
        hist = results.wh_dataset_history(dataset_id)
        evaluated = [h["run_id"] for h in reversed(hist)]
        rid = run_id or (evaluated[0] if evaluated else None)
        units = results.wh_units(rid, dataset_id) if rid else []
        smp = results.wh_samples(rid, dataset_id) if rid else []
        return {"run_id": rid, "units": units, "samples": smp, "history": hist,
                "runs": [r for r in all_runs if r["run_id"] in set(evaluated)]}
    payload = tiers.read("dataset", warehouse=wh, synthetic=lambda: {"run_id": None, "units": [], "samples": [],
                                                                       "history": [], "runs": []})
    payload["config"] = config
    payload["config_source"] = cfg["source"]
    return payload


@router.get("/planted")
def planted() -> dict:
    def wh() -> dict:
        defects = results.wh_planted()
        s = get_settings()
        rows = tiers.cached("planted:actual", 45, lambda: warehouse.query(
            f"SELECT run_id, dataset_id, layer_pair, check_type, status, window_kind, started_at "
            f"FROM {s.uc('v_check_result')}"))
        out = []
        for d in defects:
            cand = [r for r in rows if r["dataset_id"] == d["dataset_id"] and r["layer_pair"] == d["layer_pair"]
                    and r["check_type"] == d["check_type"]]
            full = [r for r in cand if r["window_kind"] in ("FULL", "SNAPSHOT")] or cand
            actual, run = None, None
            if full:
                # day-1 defects are judged on the first full comparison (the day-1 estate); later scenarios
                # (day-2 batch, onboarding) on the latest one — later loads / config changes legitimately fix some.
                pick = min if d.get("scenario") == "day1" else max
                chosen = pick(full, key=lambda r: str(r["started_at"]))["run_id"]
                actual = spec.worst([r["status"] for r in full if r["run_id"] == chosen])
                run = chosen
            out.append({**d, "actual_status": actual, "evidence_run": run,
                        "result": "NOT_EXERCISED" if actual is None else ("DETECTED" if actual == d["expected_status"]
                                                                          else "MISMATCH")})
        return {"defects": out, "detected": sum(1 for o in out if o["result"] == "DETECTED"), "total": len(out)}
    return tiers.read("planted", warehouse=wh, synthetic=lambda: {"defects": [], "detected": 0, "total": 0})


@router.get("/watermarks")
def watermarks() -> dict:
    return tiers.read("watermarks", warehouse=lambda: {"watermarks": results.wh_watermarks()},
                      synthetic=lambda: {"watermarks": []})


@router.get("/jobs")
def jobs() -> dict:
    return runs.jobs_status()


class RunIn(BaseModel):
    mode: str = "auto"
    datasets: list[str] = Field(default_factory=list)


@router.post("/runs")
def trigger_run(body: RunIn, p: Principal = P) -> dict:
    return runs.trigger_recon(p, body.mode, body.datasets)


class EstateIn(BaseModel):
    scenario: str


@router.post("/estate")
def trigger_estate(body: EstateIn, p: Principal = P) -> dict:
    return runs.trigger_estate(p, body.scenario)


@router.post("/runs/{run_id}/ingest")
def ingest(run_id: str, p: Principal = P) -> dict:
    roles.require(p, "notifications.retry")
    return runs.ingest_run(run_id)


# --------------------------------------------------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------------------------------------------------


@router.get("/config")
def config_read() -> dict:
    return configsvc.read_config()


@router.get("/config/catalogue")
def config_catalogue() -> dict:
    return {**spec.catalogue(), "source": "lakebase", "as_of": None, "degraded_reason": None}


@router.get("/config/changes")
def config_changes(status: str | None = None) -> dict:
    return configsvc.list_changes(status)


@router.get("/config/publish/preview")
def publish_preview() -> dict:
    return tiers.read("publish_preview", lakebase=configsvc.preview_publish if lakebase.configured() else None,
                      synthetic=lambda: {"problems": [], "approved_changes": [], "current_version": None,
                                         "next_version": None, "row_counts": {}, "checksum": None})


class ChangeIn(BaseModel):
    entity: str
    op: str = "UPSERT"
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""
    submit: bool = False


@router.post("/config/changes")
def config_change_create(body: ChangeIn, p: Principal = P) -> dict:
    return configsvc.create_change(p, body.entity, body.op, body.payload, body.reason, submit=body.submit)


class ReviewIn(BaseModel):
    reason: str = ""
    override_reason: str | None = None


@router.post("/config/changes/{change_id}/{action}")
def config_change_action(change_id: int, action: str, body: ReviewIn = Body(default_factory=ReviewIn),
                         p: Principal = P) -> dict:
    if action == "submit":
        return configsvc.submit_change(p, change_id)
    if action == "approve":
        return configsvc.approve_change(p, change_id, body.reason, body.override_reason)
    if action == "reject":
        return configsvc.reject_change(p, change_id, body.reason)
    if action == "withdraw":
        return configsvc.withdraw_change(p, change_id)
    raise NotFound(f"unknown action {action!r}")


class PublishIn(BaseModel):
    notes: str = ""


@router.post("/config/publish")
def config_publish(body: PublishIn, p: Principal = P) -> dict:
    out = configsvc.publish(p, body.notes)
    try:
        onboarding.mark_onboarded_on_publish()
    except Exception:  # noqa: BLE001 — status catch-up also runs in the background poller
        pass
    return out


# --------------------------------------------------------------------------------------------------------------------
# Onboarding
# --------------------------------------------------------------------------------------------------------------------


@router.get("/onboarding")
def onboarding_list() -> dict:
    return onboarding.list_requests()


@router.post("/onboarding/discover")
def onboarding_discover(body: dict[str, Any] = Body(...), p: Principal = P) -> dict:
    return onboarding.discover(p, body)


@router.post("/onboarding")
def onboarding_create(body: dict[str, Any] = Body(...), p: Principal = P) -> dict:
    return onboarding.create_request(p, body)


class OnbReviewIn(BaseModel):
    reason: str = ""
    override_reason: str | None = None
    publish: bool = True


@router.post("/onboarding/{request_id}/{action}")
def onboarding_action(request_id: int, action: str, body: OnbReviewIn = Body(default_factory=OnbReviewIn),
                      p: Principal = P) -> dict:
    if action == "approve":
        return onboarding.approve(p, request_id, body.reason, body.override_reason, body.publish)
    if action == "reject":
        return onboarding.reject(p, request_id, body.reason)
    raise NotFound(f"unknown action {action!r}")


# --------------------------------------------------------------------------------------------------------------------
# Triage
# --------------------------------------------------------------------------------------------------------------------


@router.get("/triage")
def triage_list() -> dict:
    return triage.list_items()


@router.get("/triage/{triage_id}")
def triage_get(triage_id: int) -> dict:
    return triage.get_item(triage_id)


@router.post("/triage/{triage_id}/accept-expected")
def triage_accept(triage_id: int, body: dict[str, Any] = Body(...), p: Principal = P) -> dict:
    return triage.accept_expected(p, triage_id, body)


@router.post("/triage/{triage_id}/{action}")
def triage_action(triage_id: int, action: str, body: dict[str, Any] = Body(default_factory=dict),
                  p: Principal = P) -> dict:
    if action not in ("ack", "assign", "status", "comment", "root_cause"):
        raise NotFound(f"unknown action {action!r}")
    return triage.act(p, triage_id, action, body)


# --------------------------------------------------------------------------------------------------------------------
# Notifications
# --------------------------------------------------------------------------------------------------------------------


@router.get("/notifications")
def notifications(limit: int = Query(100, ge=1, le=200)) -> dict:
    def lb() -> dict:
        with lakebase.connection() as conn:
            msgs = lakebase.fetch_all(conn, "SELECT * FROM notification_outbox ORDER BY id DESC LIMIT %s", (limit,))
            routes = lakebase.fetch_all(conn, "SELECT * FROM alert_route ORDER BY route_id")
        return {"messages": msgs, "routes": routes, "channels": notify.channels()}
    return tiers.read("notifications", lakebase=lb if lakebase.configured() else None,
                      synthetic=lambda: {"messages": [], "routes": [], "channels": notify.channels()})


@router.post("/notifications/{message_id}/retry")
def notification_retry(message_id: int, p: Principal = P) -> dict:
    roles.require(p, "notifications.retry")
    return notify.retry(message_id)


@router.post("/notifications/dispatch")
def notification_dispatch(p: Principal = P) -> dict:
    roles.require(p, "notifications.retry")
    t0 = time.time()
    out = {"dispatch": notify.dispatch(), "sla": triage.sweep()}
    out["ms"] = round((time.time() - t0) * 1000)
    return out


# --------------------------------------------------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------------------------------------------------


@router.get("/admin/access")
def admin_access(p: Principal = P) -> dict:
    roles.require(p, "admin.roles")
    payload = tiers.read("access", lakebase=roles.list_access if lakebase.configured() else None,
                         synthetic=lambda: {"bootstrap_admins": [], "admins": [], "roles": [], "audit": [],
                                            "role_catalog": []})
    return payload


class RoleIn(BaseModel):
    email: str
    role: str
    reason: str = ""


@router.post("/admin/roles")
def admin_grant(body: RoleIn, p: Principal = P) -> dict:
    return roles.grant_role(p, body.email, body.role, body.reason)


@router.post("/admin/roles/revoke")
def admin_revoke(body: RoleIn, p: Principal = P) -> dict:
    return roles.revoke_role(p, body.email, body.role, body.reason)


