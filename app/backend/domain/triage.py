"""Failure triage: every FAILED/ERRORed check becomes a triage item (one per dataset × pair × check × rule), owned,
SLA-tracked, commented and closed by people; the engine's root cause is a suggestion a steward approves, overrides
or rejects (governed-but-editable). Every action is a ``triage_event`` row.

* Sync (after each run): new failure → OPEN item (+ alert notification); a RESOLVED item failing again → REOPENED;
  a check that now passes on a FULL comparison records "passed in run …" on the item (a human still resolves it).
* SLA by severity (hours, overridable in app_setting): CRITICAL 4, HIGH 24, MEDIUM 72, LOW 120. The sweep sends a
  REMINDER at the due time and an ESCALATION at twice the SLA — computed from the item's age, never hard-coded.
* "Accept as expected" raises a config change request for an expected-difference rule (the steward approves and
  publishes it; the next run then classifies the difference as EXPECTED).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from psycopg.types.json import Jsonb

from recon import spec

from backend.core import lakebase, migrations, tiers
from backend.core.config import get_settings
from backend.core.errors import Conflict, NotFound, StoreUnavailable, ValidationFailed
from backend.domain import notify
from backend.domain.roles import Principal, require

log = logging.getLogger("recon.triage")
SLA_HOURS = {"CRITICAL": 4, "HIGH": 24, "MEDIUM": 72, "LOW": 120}
STATUSES = ("OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED", "ACCEPTED_EXPECTED")
OPEN_STATUSES = ("OPEN", "ACKNOWLEDGED", "IN_PROGRESS")
TRANSITIONS = {"OPEN": {"ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED"}, "ACKNOWLEDGED": {"IN_PROGRESS", "RESOLVED", "OPEN"},
               "IN_PROGRESS": {"RESOLVED", "ACKNOWLEDGED"}, "RESOLVED": {"OPEN"}, "ACCEPTED_EXPECTED": {"OPEN"}}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def seed_settings(conn) -> int:
    """Default SLA hours per severity (editable rows in app_setting; the sweep reads them on every pass)."""
    n = 0
    for sev, hours in SLA_HOURS.items():
        cur = conn.execute("INSERT INTO app_setting (key, value, updated_by) VALUES (%s, %s, 'system') "
                           "ON CONFLICT (key) DO NOTHING", (f"sla_hours.{sev}", str(hours)))
        n += cur.rowcount
    return n


def sla_hours(conn, severity: str) -> int:
    row = conn.execute("SELECT value FROM app_setting WHERE key = %s", (f"sla_hours.{severity}",)).fetchone()
    try:
        return int(row[0]) if row else SLA_HOURS.get(severity, 72)
    except (TypeError, ValueError):
        return SLA_HOURS.get(severity, 72)


def _event(conn, triage_id: int, actor: str, event: str, frm: Any = None, to: Any = None, comment: str | None = None) -> None:
    conn.execute("INSERT INTO triage_event (triage_id, actor, event, from_value, to_value, comment) VALUES "
                 "(%s, %s, %s, %s, %s, %s)", (triage_id, actor, event, None if frm is None else str(frm)[:500],
                                              None if to is None else str(to)[:500], comment))


def fingerprint(dataset_id: str, pair: str, check: dict) -> str:
    return f"{dataset_id}|{pair}|{check['check_type']}|{check.get('rule_id') or ''}"


def sync_from_run(conn, run: dict, units: list[dict], samples: list[dict], criticality: dict[str, str]) -> dict:
    """Create / update triage items from one ingested run (inside the caller's transaction)."""
    run_id = str(run["run_id"])
    created, reopened, updated, rechecked = [], [], 0, 0
    by_fp: dict[str, dict] = {}
    for u in units:
        for c in u.get("checks") or []:
            by_fp[fingerprint(u["dataset_id"], u["layer_pair"], c)] = {"unit": u, "check": c}
    existing = {r["fingerprint"]: r for r in lakebase.fetch_all(conn, "SELECT * FROM triage_item")}
    for fp, x in by_fp.items():
        u, c = x["unit"], x["check"]
        item = existing.get(fp)
        failing = c["status"] in ("FAIL", "ERROR")
        if failing:
            sev = c.get("severity") or "MEDIUM"
            if criticality.get(u["dataset_id"]) == "CRITICAL" and sev == "HIGH":
                sev = "CRITICAL"          # a HIGH check on a CRITICAL dataset is triaged as CRITICAL
            smp = [s for s in samples if s["dataset_id"] == u["dataset_id"] and s["layer_pair"] == u["layer_pair"]
                   and s["check_type"] == c["check_type"]][:10]
            metrics = c.get("metrics") or {}
            if item is None:
                due = _now() + dt.timedelta(hours=sla_hours(conn, sev))
                row = lakebase.fetch_all(conn, """
                    INSERT INTO triage_item (fingerprint, dataset_id, system_id, layer_pair, check_type, rule_id, severity,
                      status, first_seen_run, last_seen_run, last_check_status, engine_root_cause, metrics, samples,
                      sla_due_at) VALUES (%s,%s,%s,%s,%s,%s,%s,'OPEN',%s,%s,%s,%s,%s,%s,%s) RETURNING triage_id""",
                    (fp, u["dataset_id"], u.get("system_id"), u["layer_pair"], c["check_type"], c.get("rule_id"), sev,
                     run_id, run_id, c["status"], c.get("root_cause"), Jsonb(metrics), Jsonb(smp), due))
                tid = row[0]["triage_id"]
                _event(conn, tid, "engine", "CREATED", None, "OPEN", f"run {run_id}: {c.get('root_cause') or ''}"[:1000])
                created.append({"triage_id": tid, "unit": u, "check": c, "severity": sev})
            else:
                tid = item["triage_id"]
                if item["status"] == "RESOLVED":
                    conn.execute("UPDATE triage_item SET status = 'OPEN', resolved_at = NULL, sla_due_at = %s, "
                                 "reminder_level = 0 WHERE triage_id = %s",
                                 (_now() + dt.timedelta(hours=sla_hours(conn, item["severity"] or sev)), tid))
                    _event(conn, tid, "engine", "REOPENED", "RESOLVED", "OPEN", f"failed again in run {run_id}")
                    reopened.append({"triage_id": tid, "unit": u, "check": c, "severity": item["severity"] or sev})
                elif item.get("last_check_status") not in ("FAIL", "ERROR"):
                    _event(conn, tid, "engine", "RECHECK", item.get("last_check_status"), c["status"],
                           f"failing again in run {run_id}")
                conn.execute("UPDATE triage_item SET last_seen_run = %s, last_check_status = %s, occurrences = occurrences + 1, "
                             "engine_root_cause = %s, metrics = %s, samples = %s, recheck = NULL, updated_at = now(), "
                             "row_version = row_version + 1 WHERE triage_id = %s",
                             (run_id, c["status"], c.get("root_cause"), Jsonb(metrics), Jsonb(smp), tid))
                updated += 1
        elif item is not None and item["status"] in OPEN_STATUSES and c["status"] in ("PASS", "WARNING"):
            if item.get("last_check_status") != c["status"]:
                window = u.get("window_kind")
                note = f"{c['status']} in run {run_id} ({window} window)"
                conn.execute("UPDATE triage_item SET last_check_status = %s, recheck = %s, last_seen_run = %s, "
                             "updated_at = now() WHERE triage_id = %s", (c["status"], note, run_id, item["triage_id"]))
                _event(conn, item["triage_id"], "engine", "RECHECK", item.get("last_check_status"), c["status"],
                       note + (" — verify and resolve" if window == "FULL" else " — incremental window, older batches "
                                                                                "not re-compared"))
                rechecked += 1
    return {"created": created, "reopened": reopened, "updated": updated, "rechecked": rechecked}


def notify_new(conn, run: dict, fresh: list[dict], alerts: list[dict]) -> int:
    """Alert notifications for new / reopened failures only (repeat failures stay on the open item, no alert storm)."""
    alerts_by_unit = {(a.get("dataset_id"), a.get("layer_pair")): a for a in alerts}
    sent = 0
    seen: set[tuple] = set()
    for f in fresh:
        u = f["unit"]
        key = (u["dataset_id"], u["layer_pair"])
        if key in seen:
            continue
        seen.add(key)
        a = alerts_by_unit.get(key)
        sev = (a or {}).get("severity") or f["severity"]
        if sev not in ("CRITICAL", "HIGH", "MEDIUM"):
            continue
        checks = sorted({x["check"]["check_type"] for x in fresh if (x["unit"]["dataset_id"], x["unit"]["layer_pair"]) == key})
        subject = (a or {}).get("title") or f"{u['dataset_id']} · {spec.PAIRS[u['layer_pair']].label}: {', '.join(checks)} failed"
        body = (a or {}).get("message") or f["check"].get("root_cause") or ""
        sent += notify.enqueue(conn, kind="ALERT", severity=sev, route_key=sev, subject=subject, body=body,
                               payload={"run_id": run["run_id"], "dataset_id": u["dataset_id"],
                                        "layer_pair": u["layer_pair"], "severity": sev, "checks": ", ".join(checks)},
                               dedupe=f"alert|{run['run_id']}|{key[0]}|{key[1]}", ref_type="triage",
                               ref_id=str(f["triage_id"]))
    return sent


def sweep(now: dt.datetime | None = None) -> dict:
    """SLA reminders (at due) and escalations (at 2× SLA) for open items. Never raises."""
    now = now or _now()
    out = {"reminders": 0, "escalations": 0}
    try:
        with lakebase.connection() as conn, conn.transaction():
            items = lakebase.fetch_all(conn, "SELECT * FROM triage_item WHERE status = ANY(%s) AND sla_due_at IS NOT NULL "
                                             "FOR UPDATE SKIP LOCKED", (list(OPEN_STATUSES),))
            for it in items:
                due = it["sla_due_at"]
                sla = dt.timedelta(hours=sla_hours(conn, it["severity"] or "MEDIUM"))
                level = it["reminder_level"] or 0
                title = f"{it['dataset_id']} · {spec.PAIRS[it['layer_pair']].label} · {spec.check_label(it['check_type'])}"
                if level < 2 and now >= due + sla:
                    notify.enqueue(conn, kind="ESCALATION", severity=it["severity"], route_key="ESCALATION",
                                   subject=f"ESCALATION — {title} is {_age(now - due + sla)} old and still {it['status']}",
                                   body=f"Owner: {it['owner'] or 'unassigned'}. SLA {int(sla.total_seconds() // 3600)} h "
                                        f"breached twice. {it['engine_root_cause'] or ''}",
                                   payload={"dataset_id": it["dataset_id"], "layer_pair": it["layer_pair"],
                                            "severity": it["severity"], "status": it["status"]},
                                   dedupe=f"escalation|{it['triage_id']}|{it['first_seen_run']}", ref_type="triage",
                                   ref_id=str(it["triage_id"]))
                    conn.execute("UPDATE triage_item SET reminder_level = 2 WHERE triage_id = %s", (it["triage_id"],))
                    _event(conn, it["triage_id"], "sla", "ESCALATION", level, 2, "2× SLA breached — escalated to stewards")
                    out["escalations"] += 1
                elif level < 1 and now >= due:
                    notify.enqueue(conn, kind="REMINDER", severity=it["severity"], route_key="REMINDER",
                                   subject=f"Reminder — {title} is past its {int(sla.total_seconds() // 3600)} h SLA",
                                   body=f"Status {it['status']}, owner {it['owner'] or 'unassigned'}. "
                                        f"{it['engine_root_cause'] or ''}",
                                   payload={"dataset_id": it["dataset_id"], "layer_pair": it["layer_pair"],
                                            "severity": it["severity"], "status": it["status"]},
                                   dedupe=f"reminder|{it['triage_id']}|{it['first_seen_run']}", ref_type="triage",
                                   ref_id=str(it["triage_id"]), owner=it["owner"])
                    conn.execute("UPDATE triage_item SET reminder_level = 1 WHERE triage_id = %s", (it["triage_id"],))
                    _event(conn, it["triage_id"], "sla", "REMINDER", level, 1, "SLA due — reminder sent")
                    out["reminders"] += 1
    except Exception as exc:  # noqa: BLE001
        log.info("sla sweep skipped: %s", getattr(exc, "detail", exc))
        out["error"] = str(getattr(exc, "detail", exc))
    return out


def _age(td: dt.timedelta) -> str:
    h = int(td.total_seconds() // 3600)
    return f"{h // 24} d {h % 24} h" if h >= 24 else f"{h} h"


# --------------------------------------------------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------------------------------------------------


def list_items() -> dict:
    def lb() -> dict:
        with lakebase.connection() as conn:
            items = lakebase.fetch_all(conn, "SELECT triage_id, fingerprint, dataset_id, system_id, layer_pair, check_type, "
                                             "rule_id, severity, status, owner, first_seen_run, last_seen_run, "
                                             "last_check_status, occurrences, engine_root_cause, root_cause_decision, "
                                             "final_root_cause, resolution, sla_due_at, acknowledged_at, resolved_at, "
                                             "recheck, reminder_level, created_at, updated_at, row_version "
                                             "FROM triage_item ORDER BY CASE status WHEN 'OPEN' THEN 0 WHEN 'ACKNOWLEDGED' "
                                             "THEN 1 WHEN 'IN_PROGRESS' THEN 2 ELSE 3 END, sla_due_at NULLS LAST")
        now = _now()
        for it in items:
            it["overdue"] = bool(it["status"] in OPEN_STATUSES and it["sla_due_at"] and it["sla_due_at"] < now)
        return {"items": items}
    return tiers.read("triage", lakebase=lb if lakebase.configured() else None, synthetic=lambda: {"items": []})


def get_item(triage_id: int) -> dict:
    def lb() -> dict:
        with lakebase.connection() as conn:
            rows = lakebase.fetch_all(conn, "SELECT * FROM triage_item WHERE triage_id = %s", (triage_id,))
            if not rows:
                return {"item": None, "events": []}
            events = lakebase.fetch_all(conn, "SELECT * FROM triage_event WHERE triage_id = %s ORDER BY at, id",
                                        (triage_id,))
        return {"item": rows[0], "events": events}
    return tiers.read("triage_item", lakebase=lb if lakebase.configured() else None,
                      synthetic=lambda: {"item": None, "events": []})


# --------------------------------------------------------------------------------------------------------------------
# Writes
# --------------------------------------------------------------------------------------------------------------------


def _guard() -> None:
    if get_settings().kiosk:
        raise StoreUnavailable("the app is in read-only kiosk mode", code="kiosk")
    migrations.ensure()


def _load(conn, triage_id: int, version: int | None) -> dict:
    rows = lakebase.fetch_all(conn, "SELECT * FROM triage_item WHERE triage_id = %s FOR UPDATE", (triage_id,))
    if not rows:
        raise NotFound(f"triage item {triage_id} does not exist")
    it = rows[0]
    if version is not None and int(version) != int(it["row_version"]):
        raise Conflict(f"triage item {triage_id} was changed by someone else (version {it['row_version']}) — reload",
                       code="stale")
    return it


def _text(v: str | None, what: str, min_len: int = 5) -> str:
    t = (v or "").strip()
    if len(t) < min_len:
        raise ValidationFailed(f"{what} must be at least {min_len} characters")
    return t[:2000]


def act(p: Principal, triage_id: int, action: str, body: dict) -> dict:
    """action: ack | assign | status | comment | root_cause"""
    _guard()
    version = body.get("row_version")
    with lakebase.connection() as conn, conn.transaction():
        it = _load(conn, triage_id, version)
        if action == "comment":
            require(p, "triage.comment")
            _event(conn, triage_id, p.email, "COMMENT", comment=_text(body.get("comment"), "comment", 2))
        elif action == "ack":
            require(p, "triage.ack")
            if it["status"] != "OPEN":
                raise Conflict(f"only OPEN items can be acknowledged (this one is {it['status']})", code="state")
            conn.execute("UPDATE triage_item SET status = 'ACKNOWLEDGED', acknowledged_at = now(), owner = coalesce(owner, %s) "
                         "WHERE triage_id = %s", (p.email, triage_id))
            _event(conn, triage_id, p.email, "STATUS", "OPEN", "ACKNOWLEDGED", (body.get("comment") or "").strip() or None)
        elif action == "assign":
            require(p, "triage.manage")
            owner = (body.get("owner") or "").strip().lower()
            if "@" not in owner:
                raise ValidationFailed("owner must be an email address")
            conn.execute("UPDATE triage_item SET owner = %s WHERE triage_id = %s", (owner, triage_id))
            _event(conn, triage_id, p.email, "ASSIGN", it["owner"], owner, (body.get("comment") or "").strip() or None)
        elif action == "status":
            require(p, "triage.manage")
            to = (body.get("status") or "").upper()
            if to not in STATUSES or to == "ACCEPTED_EXPECTED":
                raise ValidationFailed("status must be OPEN, ACKNOWLEDGED, IN_PROGRESS or RESOLVED "
                                       "(use 'accept as expected' for legitimate differences)")
            if to not in TRANSITIONS.get(it["status"], set()):
                raise Conflict(f"cannot move from {it['status']} to {to}", code="transition")
            comment = _text(body.get("comment"), "a resolution note" if to == "RESOLVED" else "a comment")
            conn.execute("UPDATE triage_item SET status = %s, resolution = CASE WHEN %s = 'RESOLVED' THEN %s ELSE resolution END, "
                         "resolved_at = CASE WHEN %s = 'RESOLVED' THEN now() ELSE NULL END WHERE triage_id = %s",
                         (to, to, comment, to, triage_id))
            _event(conn, triage_id, p.email, "STATUS", it["status"], to, comment)
        elif action == "root_cause":
            require(p, "triage.decide")
            decision = (body.get("decision") or "").upper()
            if decision not in ("APPROVED", "OVERRIDDEN", "REJECTED"):
                raise ValidationFailed("decision must be APPROVED, OVERRIDDEN or REJECTED")
            reason = _text(body.get("reason"), "a reason")
            final = it["engine_root_cause"] if decision == "APPROVED" else (
                _text(body.get("root_cause"), "the corrected root cause", 10) if decision == "OVERRIDDEN" else None)
            conn.execute("UPDATE triage_item SET root_cause_decision = %s, final_root_cause = %s WHERE triage_id = %s",
                         (decision, final, triage_id))
            _event(conn, triage_id, p.email, "ROOT_CAUSE", it["root_cause_decision"], decision,
                   f"{reason}" + (f" — corrected: {final}" if decision == "OVERRIDDEN" else ""))
        else:
            raise ValidationFailed(f"unknown action {action!r}")
        conn.execute("UPDATE triage_item SET updated_at = now(), row_version = row_version + 1 WHERE triage_id = %s",
                     (triage_id,))
        out = lakebase.fetch_all(conn, "SELECT * FROM triage_item WHERE triage_id = %s", (triage_id,))[0]
    return {"item": out}


def accept_expected(p: Principal, triage_id: int, body: dict) -> dict:
    """Steward decision: the difference is legitimate → raise an expected-difference change request and mark the
    item ACCEPTED_EXPECTED (the rule takes effect once approved and published)."""
    from backend.domain import configsvc

    require(p, "triage.decide")
    _guard()
    kind = (body.get("kind") or "").upper()
    if kind not in spec.EXPECTED_KINDS:
        raise ValidationFailed(f"kind must be one of {', '.join(spec.EXPECTED_KINDS)}")
    params = body.get("params") or {}
    if isinstance(params, str):
        try:
            params = json.loads(params)
        except ValueError as exc:
            raise ValidationFailed("params must be a JSON object") from exc
    reason = _text(body.get("reason"), "a business justification", 10)
    with lakebase.connection() as conn, conn.transaction():
        it = _load(conn, triage_id, body.get("row_version"))
        if it["status"] not in OPEN_STATUSES:
            raise Conflict(f"item is {it['status']}", code="state")
        eid = f"E-T{triage_id}-{kind[:6]}"
        change = configsvc.create_change(p, "expected_rule", "UPSERT", {
            "expected_id": eid, "dataset_id": it["dataset_id"], "layer_pair": body.get("layer_pair") or it["layer_pair"],
            "kind": kind, "side": (body.get("side") or "LEFT").upper(), "params": params, "is_active": True,
            "description": reason}, f"Accepted as expected from triage #{triage_id}: {reason}", submit=True,
            source="TRIAGE", source_ref=str(triage_id), conn=conn)
        conn.execute("UPDATE triage_item SET status = 'ACCEPTED_EXPECTED', resolution = %s, resolved_at = now(), "
                     "updated_at = now(), row_version = row_version + 1 WHERE triage_id = %s",
                     (f"Accepted as expected — change request #{change['change_id']} ({kind})", triage_id))
        _event(conn, triage_id, p.email, "ACCEPTED_EXPECTED", it["status"], "ACCEPTED_EXPECTED",
               f"{reason} — change request #{change['change_id']}")
    return {"change": change}
