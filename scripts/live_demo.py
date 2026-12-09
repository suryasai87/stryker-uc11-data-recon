"""Drive the deployed app's API end to end (the acceptance workflow), as the signed-in deployer (OAuth bearer).

  .venv/bin/python scripts/live_demo.py config      # threshold change request → approve (four-eyes override) → (published with onboarding)
  .venv/bin/python scripts/live_demo.py onboard     # zero-code onboarding of ADLS.PRICE_LIST: discover → request → approve + publish
  .venv/bin/python scripts/live_demo.py estate day2 # simulate the next ingestion load
  .venv/bin/python scripts/live_demo.py run auto|full
  .venv/bin/python scripts/live_demo.py wait        # wait for active jobs, then ingest
  .venv/bin/python scripts/live_demo.py triage      # ack → assign → comment → root-cause decision on one item
  .venv/bin/python scripts/live_demo.py get /api/overview
Everything goes through the public API — no direct table writes.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

APP = os.environ.get("RECON_APP_URL", "https://stryker-uc11-data-recon-7474646946702553.aws.databricksapps.com")
OAUTH = os.environ.get("RECON_OAUTH_PROFILE", "fevm-serverless-stable-bico5u-oauth")
CATALOG = os.environ.get("RECON_CATALOG", "serverless_stable_bico5u_catalog")
_token: str | None = None


def token() -> str:
    global _token
    if _token is None:
        out = subprocess.run(["databricks", "auth", "token", "--profile", OAUTH, "-o", "json"], capture_output=True, text=True,
                             check=True).stdout
        _token = json.loads(out)["access_token"]
    return _token


def call(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(APP + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token()}", "Content-Type": "application/json",
                                          **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def ok(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
    code, out = call(method, path, body, headers)
    print(f"{method} {path} → {code}")
    if code >= 300:
        raise SystemExit(json.dumps(out, indent=1)[:2000])
    return out


ENGINEER = {"X-View-As-Role": "DATA_ENGINEER"}
STEWARD = {"X-View-As-Role": "DATA_STEWARD"}


def config_change() -> None:
    cfg = ok("GET", "/api/config")
    rej = next(r for r in cfg["rows"]["expected_rule"] if r["expected_id"] == "E-ADLS-REJ")
    params = json.loads(rej["params"])
    params["max_reject_pct"] = 8
    payload = {k: rej[k] for k in ("expected_id", "dataset_id", "layer_pair", "kind", "side", "is_active", "description")}
    payload["params"] = params
    ch = ok("POST", "/api/config/changes", {"entity": "expected_rule", "op": "UPSERT", "payload": payload, "submit": True,
                                            "reason": "Plant feed carries up to 2 test rows per daily file — reject tolerance agreed "
                                                      "with Plant Systems at 8%"}, ENGINEER)
    print(f"  change #{ch['change_id']} {ch['status']}")
    code, out = call("POST", f"/api/config/changes/{ch['change_id']}/approve", {"reason": "Agreed with the source owner"}, STEWARD)
    print(f"  approve without override → {code} {out.get('code')}: {out.get('detail')}")
    out = ok("POST", f"/api/config/changes/{ch['change_id']}/approve",
             {"reason": "Agreed with the source owner", "override_reason": "Demo workspace: single operator walks both personas"},
             STEWARD)
    print(f"  change #{out['change_id']} {out['status']} by {out['reviewed_by']} (override: {out['override_reason']})")


def onboard() -> None:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from recon.seed_config import price_list_onboarding

    req = price_list_onboarding(CATALOG)
    body = {"dataset_id": req["dataset_id"], "system_id": req["system_id"], "business_name": req["business_name"],
            "domain": req["domain"], "criticality": req["criticality"], "load_type": req["load_type"],
            "batch_control_object": req["batch_control_object"], "owner_team": req["owner_team"],
            "objects": req["objects"], "primary_key": req["primary_key"],
            "reason": "Pricing needs the list-price feed reconciled before the 2027 price release"}
    disc = ok("POST", "/api/onboarding/discover", body, ENGINEER)
    print("  discovered:", {k: len(v) for k, v in disc["schemas"].items()}, "→",
          [c["canonical_name"] for c in disc["proposal"]["columns"]])
    r = ok("POST", "/api/onboarding", {**body, "proposal": disc["proposal"], "submit": True}, ENGINEER)
    print(f"  onboarding request #{r['request_id']} {r['status']}")
    out = ok("POST", f"/api/onboarding/{r['request_id']}/approve",
             {"reason": "Mapping reviewed: 3-part key, list_price as decimal(12,2)", "publish": True,
              "override_reason": "Demo workspace: single operator walks both personas"}, STEWARD)
    print(f"  → {out}")


def wait() -> None:
    while True:
        j = ok("GET", "/api/jobs")
        active = [r for r in j["recon"] + j["estate"] if r["life_cycle_state"] in ("PENDING", "QUEUED", "RUNNING", "BLOCKED", "TERMINATING")]
        if not active:
            break
        print("  waiting:", [(r["run_id"], r["life_cycle_state"]) for r in active])
        time.sleep(20)
    last = j["recon"][0] if j["recon"] else None
    if last:
        print("  latest recon run:", last["run_id"], last["result_state"])
        print("  ingest:", ok("POST", f"/api/runs/{last['run_id']}/ingest"))


def triage() -> None:
    items = ok("GET", "/api/triage")["items"]
    it = next(i for i in items if i["dataset_id"] == "SAP.VBAP" and i["check_type"] == "KEY_RECON" and i["layer_pair"] == "SRC_LND")
    tid = it["triage_id"]
    if it["status"] != "OPEN":
        print(f"  item #{tid} already {it['status']} — showing history only")
        for e in ok("GET", f"/api/triage/{tid}")["events"]:
            print(f"    {e['at']} {e['actor']:<32} {e['event']:<12} {e['from_value']} → {e['to_value']} {e['comment'] or ''}"[:200])
        return
    ok("POST", f"/api/triage/{tid}/ack", {"row_version": it["row_version"], "comment": "SAP integration looking at the extractor"},
       {"X-View-As-Role": "SOURCE_OWNER"})
    it = ok("GET", f"/api/triage/{tid}")["item"]
    code, out = call("POST", f"/api/triage/{tid}/root_cause", {"decision": "APPROVED", "reason": "matches", "row_version": it["row_version"]},
                     {"X-View-As-Role": "SOURCE_OWNER"})
    print(f"  source owner deciding the root cause → {code} {out.get('code')}")
    ok("POST", f"/api/triage/{tid}/assign", {"owner": "sap.integration@stryker.example", "row_version": it["row_version"],
                                             "comment": "Owner of the ODP extractor"}, ENGINEER)
    it = ok("GET", f"/api/triage/{tid}")["item"]
    ok("POST", f"/api/triage/{tid}/comment", {"comment": "Root cause: ODP delta init skipped 2 lines; re-init planned"}, ENGINEER)
    code, out = call("POST", f"/api/triage/{tid}/root_cause", {"decision": "APPROVED", "reason": "stale version", "row_version": it["row_version"]}, STEWARD)
    print(f"  decision with a stale row_version → {code} {out.get('code')}")
    it = ok("GET", f"/api/triage/{tid}")["item"]
    ok("POST", f"/api/triage/{tid}/root_cause", {"decision": "APPROVED", "row_version": it["row_version"],
                                                 "reason": "Confirmed with SAP integration: delta init skipped the lines"}, STEWARD)
    it = ok("GET", f"/api/triage/{tid}")["item"]
    ok("POST", f"/api/triage/{tid}/status", {"status": "IN_PROGRESS", "row_version": it["row_version"],
                                             "comment": "Re-initialising the delta queue"}, ENGINEER)
    det = ok("GET", f"/api/triage/{tid}")
    print(f"  item #{tid}: {det['item']['status']}, owner {det['item']['owner']}, decision {det['item']['root_cause_decision']}")
    for e in det["events"]:
        print(f"    {e['at']} {e['actor']:<32} {e['event']:<12} {e['from_value']} → {e['to_value']} {e['comment'] or ''}"[:200])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "get"
    if cmd == "config":
        config_change()
    elif cmd == "onboard":
        onboard()
    elif cmd == "estate":
        print(ok("POST", "/api/estate", {"scenario": sys.argv[2]}))
    elif cmd == "run":
        print(ok("POST", "/api/runs", {"mode": sys.argv[2], "datasets": []}))
    elif cmd == "wait":
        wait()
    elif cmd == "triage":
        triage()
    else:
        print(json.dumps(ok("GET", sys.argv[2] if len(sys.argv) > 2 else "/api/health"), indent=1)[:4000])
