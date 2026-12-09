"""API contract with fakes: reads never 5xx (they degrade to a labelled tier), writes fail loudly with 400/403/409/503."""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("RECON_BACKGROUND", "false")
    monkeypatch.setenv("RECON_WAREHOUSE_ID", "wh-test")
    monkeypatch.setenv("RECON_PLATFORM_ADMINS", "admin@example.com")
    monkeypatch.setenv("RECON_LOCAL_USER", "admin@example.com")
    monkeypatch.delenv("RECON_LAKEBASE_PROJECT", raising=False)
    monkeypatch.delenv("RECON_JOB_ID", raising=False)
    from backend.core import breakers, config, tiers, warehouse

    config.reset_settings()
    tiers.invalidate()
    for b in breakers.BREAKERS.values():
        b.reset()

    def boom(*a, **k):
        raise warehouse.WarehouseError("warehouse down (test)", kind="failed")
    monkeypatch.setattr(warehouse, "query", boom)
    import app as app_module

    importlib.reload(app_module)
    yield TestClient(app_module.app)
    config.reset_settings()


READS = ["/api/health", "/api/me", "/api/overview", "/api/runs", "/api/runs/123", "/api/results", "/api/samples?run_id=1",
         "/api/datasets", "/api/datasets/SAP.VBAP", "/api/planted", "/api/watermarks", "/api/jobs", "/api/config",
         "/api/config/catalogue", "/api/config/changes", "/api/config/publish/preview", "/api/onboarding", "/api/triage",
         "/api/triage/1", "/api/notifications", "/api/data-model", "/api/platform/resources", "/api/admin/access"]


@pytest.mark.parametrize("path", READS)
def test_reads_never_5xx(client, path):
    r = client.get(path)
    assert r.status_code == 200, (path, r.status_code, r.text[:300])
    body = r.json()
    if path not in ("/api/health", "/api/me", "/api/jobs", "/api/platform/resources", "/api/config/catalogue"):
        assert body.get("source") == "synthetic", (path, body.get("source"))
        assert body.get("degraded_reason")


def test_synthetic_overview_is_labelled(client):
    body = client.get("/api/overview").json()
    assert body["source"] == "synthetic" and body["has_runs"] is False
    assert body["latest"]["by_dataset"]


def test_config_read_falls_back_to_the_sample(client):
    body = client.get("/api/config").json()
    assert body["source"] == "synthetic" and len(body["rows"]["dataset"]) == 5 and body["authoring"] is False


def test_writes_fail_loudly(client):
    assert client.post("/api/runs", json={"mode": "auto"}).status_code == 503            # no job configured
    assert client.post("/api/runs", json={"mode": "sideways"}).status_code == 400
    assert client.post("/api/config/changes", json={"entity": "nope", "payload": {}, "reason": "valid reason"}).status_code == 400
    bad = client.post("/api/config/changes", json={"entity": "rule", "payload": {"rule_id": "R1"}, "reason": "valid reason"})
    assert bad.status_code == 400 and "required" in bad.json()["detail"]
    ok_payload = {"rule_id": "R-X", "dataset_id": "*", "layer_pair": "SRC_LND", "check_type": "ROW_COUNT", "severity": "HIGH",
                  "warn_threshold": 0, "fail_threshold": 1, "threshold_unit": "ABS", "is_active": True}
    assert client.post("/api/config/changes", json={"entity": "rule", "payload": ok_payload, "reason": "x"}).status_code == 400
    assert client.post("/api/config/changes", json={"entity": "rule", "payload": ok_payload, "reason": "valid reason"}).status_code == 503
    assert client.post("/api/triage/1/comment", json={"comment": "hello"}).status_code == 503
    assert client.post("/api/config/publish", json={"notes": "publish"}).status_code == 503
    assert client.post("/api/estate", json={"scenario": "day9"}).status_code == 400
    assert client.post("/api/nope").status_code == 404


def test_viewer_gets_403(client):
    hdr = {"X-Forwarded-Email": "someone@example.com"}
    assert client.get("/api/me", headers=hdr).json()["effective_role"] == "VIEWER"
    assert client.post("/api/runs", json={"mode": "auto"}, headers=hdr).status_code == 403
    assert client.post("/api/estate", json={"scenario": "day2"}, headers=hdr).status_code == 403
    assert client.post("/api/admin/roles", json={"email": "a@b.co", "role": "VIEWER", "reason": "test reason"}, headers=hdr).status_code == 403
    assert client.get("/api/admin/access", headers=hdr).status_code == 403


def test_view_as_is_admin_only(client):
    me = client.get("/api/me", headers={"X-View-As-Role": "VIEWER"}).json()
    assert me["is_admin"] and me["viewing_as"] == "VIEWER" and me["permissions"] == []
    assert client.post("/api/runs", json={"mode": "auto"}, headers={"X-View-As-Role": "SOURCE_OWNER"}).status_code == 403
    other = client.get("/api/me", headers={"X-Forwarded-Email": "x@example.com", "X-View-As-Role": "DATA_STEWARD"}).json()
    assert other["viewing_as"] is None and other["effective_role"] == "VIEWER"


def test_kiosk_mode_blocks_writes(client, monkeypatch):
    monkeypatch.setenv("RECON_ALLOW_MUTATIONS", "false")
    monkeypatch.setenv("RECON_JOB_ID", "1")
    from backend.core import config

    config.reset_settings()
    ok_payload = {"rule_id": "R-X", "dataset_id": "*", "layer_pair": "SRC_LND", "check_type": "ROW_COUNT", "severity": "HIGH",
                  "warn_threshold": 0, "fail_threshold": 1, "threshold_unit": "ABS", "is_active": True}
    r = client.post("/api/config/changes", json={"entity": "rule", "payload": ok_payload, "reason": "valid reason"})
    assert r.status_code == 503 and r.json()["code"] == "kiosk"
