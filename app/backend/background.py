"""Startup + background work (never blocks or crashes startup; a store outage only degrades):

1. migrations (the app service principal creates and owns the Postgres schema) → seed config / alert routes if empty
   → baseline publication (adopt the Delta config version, or publish v1);
2. every RECON_POLL_INTERVAL_S: refresh triggered job runs, ingest finished reconciliation runs (run summary,
   triage items, alert notifications), sweep SLAs (reminders / escalations), dispatch the outbox.
"""
from __future__ import annotations

import logging
import threading
import time

from backend.core import lakebase, migrations
from backend.core.config import get_settings

log = logging.getLogger("recon.background")
_state: dict = {"startup": None, "last_poll": None, "last_poll_result": None, "started": False}
_stop = threading.Event()


def startup() -> dict:
    from backend.domain import configsvc, notify, pgschema  # noqa: F401 — registers migrations

    out: dict = {}
    if not lakebase.configured():
        out["lakebase"] = "not configured"
        _state["startup"] = out
        return out
    out["migrations"] = migrations.run_all().get("status")
    if migrations.state()["status"] == "ok":
        try:
            out["seed"] = configsvc.seed_if_empty()
        except Exception as exc:  # noqa: BLE001
            out["seed_error"] = str(getattr(exc, "detail", exc))[:300]
        try:
            from backend.domain import triage

            with lakebase.connection() as conn:
                out["routes"] = notify.seed_routes(conn)
                out["settings"] = triage.seed_settings(conn)
        except Exception as exc:  # noqa: BLE001
            out["routes_error"] = str(getattr(exc, "detail", exc))[:300]
    _state["startup"] = out
    log.info("startup: %s", out)
    return out


def poll_once() -> dict:
    from backend.domain import notify, onboarding, runs, triage

    res = {"runs": runs.poll(), "sla": triage.sweep(), "dispatch": notify.dispatch()}
    try:
        onboarding.mark_onboarded_on_publish()
    except Exception as exc:  # noqa: BLE001
        res["onboarding_error"] = str(getattr(exc, "detail", exc))[:200]
    _state.update(last_poll=time.time(), last_poll_result=res)
    return res


def _loop() -> None:
    try:
        startup()
    except Exception:  # noqa: BLE001
        log.exception("startup failed")
    interval = get_settings().poll_interval_s
    while not _stop.wait(5 if _state["last_poll"] is None else interval):
        try:
            poll_once()
        except Exception:  # noqa: BLE001
            log.exception("background poll failed")


def start() -> None:
    if _state["started"]:
        return
    _state["started"] = True
    threading.Thread(target=_loop, name="recon-background", daemon=True).start()


def stop() -> None:
    _stop.set()


def state() -> dict:
    return dict(_state)
