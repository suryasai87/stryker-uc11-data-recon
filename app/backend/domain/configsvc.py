"""Metadata authoring with approval: Lakebase working copy → change requests (DRAFT → SUBMITTED → APPROVED/REJECTED)
→ publish (validated, versioned) to the Delta ``cfg_*`` tables the engine reads.

* Reads go through the choke point: Lakebase (authoring copy + pending changes) → warehouse (published Delta copy)
  → synthetic (the sample configuration, labelled).
* Writes: 400 invalid row / reason, 503 store unavailable or kiosk, 403 role, 409 stale / duplicate / four-eyes.
* Four-eyes: the approver must not be the requester, unless an app admin records an override reason (audited).
* Publish takes an advisory lock, validates the whole configuration with ``recon.config.validate`` (the same gate
  the engine's prepare task applies), executes ``recon.publish.publish_sql`` on the warehouse and records the version.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from psycopg.types.json import Jsonb

from recon import config as cfgmod
from recon import publish as pubmod
from recon import seed_config, spec

from backend.core import lakebase, migrations, tiers, warehouse
from backend.core.config import get_settings
from backend.core.errors import Conflict, NotFound, StoreUnavailable, ValidationFailed, classify_store_error
from backend.domain.roles import Principal, require

log = logging.getLogger("recon.config")
_PUBLISH_LOCK = 7_411_261_210
MIN_REASON = 5
ENTITY_TABLE = {name: cfgmod.ENTITIES[name].table for name in cfgmod.ENTITY_ORDER}


def _guard_write() -> None:
    if get_settings().kiosk:
        raise StoreUnavailable("the app is in read-only kiosk mode (RECON_ALLOW_MUTATIONS=false)", code="kiosk")
    migrations.ensure()


def _cols(name: str) -> list[str]:
    return [c.name for c in cfgmod.ENTITIES[name].columns]


def _key_where(name: str) -> str:
    return " AND ".join(f"{k} = %({k})s" for k in cfgmod.ENTITIES[name].keys)


def entity_meta() -> dict[str, Any]:
    out = {}
    for name in cfgmod.ENTITY_ORDER:
        e = cfgmod.ENTITIES[name]
        out[name] = {"name": name, "table": e.table, "label": e.label, "comment": e.comment, "keys": list(e.keys),
                     "columns": [{"name": c.name, "type": c.type, "comment": c.comment, "required": c.required,
                                  "choices": list(c.choices)} for c in e.columns]}
    return out


# --------------------------------------------------------------------------------------------------------------------
# Seed + baseline publication (startup)
# --------------------------------------------------------------------------------------------------------------------


def seed_if_empty() -> dict:
    s = get_settings()
    rows = seed_config.seed_rows(s.catalog)
    inserted = 0
    with lakebase.connection() as conn:
        n = conn.execute("SELECT count(*) FROM cfg_source_system").fetchone()[0]
        if n == 0:
            with conn.transaction():
                for name in cfgmod.ENTITY_ORDER:
                    cols = _cols(name)
                    for r in rows[name]:
                        v = cfgmod.coerce(cfgmod.ENTITIES[name], r)
                        conn.execute(f"INSERT INTO {ENTITY_TABLE[name]} ({', '.join(cols)}, updated_by) VALUES "
                                     f"({', '.join('%s' for _ in cols)}, 'seed') ON CONFLICT DO NOTHING",
                                     [v[c] for c in cols])
                        inserted += 1
        pubs = conn.execute("SELECT count(*) FROM config_publication").fetchone()[0]
    adopted = None
    if pubs == 0:
        adopted = _baseline_publication()
    return {"seeded_rows": inserted, "baseline": adopted}


def _baseline_publication() -> dict:
    """Align the Lakebase publication log with the Delta copy: adopt an existing Delta version, or publish v1."""
    s = get_settings()
    try:
        rows = warehouse.query(f"SELECT config_version, published_by, checksum, row_counts FROM {s.uc('cfg_version')} "
                               f"ORDER BY config_version DESC LIMIT 1")
    except warehouse.WarehouseError as exc:
        if exc.kind != "not_found":
            raise
        rows = []
    if rows:
        v = int(rows[0]["config_version"])
        with lakebase.connection() as conn, conn.transaction():
            conn.execute("INSERT INTO config_publication (version, published_by, checksum, row_counts, notes, status) "
                         "VALUES (%s, %s, %s, %s, %s, 'ADOPTED') ON CONFLICT (version) DO NOTHING",
                         (v, rows[0]["published_by"] or "bootstrap", rows[0]["checksum"],
                          Jsonb(json.loads(rows[0]["row_counts"] or "{}")), "adopted from the Delta copy at first start"))
            for name in cfgmod.ENTITY_ORDER:
                conn.execute(f"UPDATE {ENTITY_TABLE[name]} SET published_version = %s WHERE published_version IS NULL", (v,))
        return {"adopted_version": v}
    result = _publish_rows(_active_rows(), "system (first start)", [], "sample configuration")
    return {"published_version": result["version"]}


# --------------------------------------------------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------------------------------------------------


def _active_rows(conn=None) -> dict[str, list[dict]]:
    def load(c) -> dict[str, list[dict]]:
        out = {}
        for name in cfgmod.ENTITY_ORDER:
            cols = _cols(name)
            out[name] = lakebase.fetch_all(c, f"SELECT {', '.join(cols)} FROM {ENTITY_TABLE[name]} "
                                              f"WHERE row_status = 'ACTIVE' ORDER BY {', '.join(cfgmod.ENTITIES[name].keys)}")
        return out
    if conn is not None:
        return load(conn)
    with lakebase.connection() as c:
        return load(c)


def _lb_config() -> dict:
    with lakebase.connection() as conn:
        rows: dict[str, list[dict]] = {}
        for name in cfgmod.ENTITY_ORDER:
            cols = _cols(name)
            rows[name] = lakebase.fetch_all(
                conn, f"SELECT {', '.join(cols)}, row_status, row_version, updated_by, updated_at, published_version "
                      f"FROM {ENTITY_TABLE[name]} ORDER BY {', '.join(cfgmod.ENTITIES[name].keys)}")
        pub = conn.execute("SELECT max(version) FROM config_publication WHERE status IN ('PUBLISHED','ADOPTED')").fetchone()[0]
        pend = lakebase.fetch_all(conn, "SELECT status, count(*) AS n FROM config_change "
                                        "WHERE status IN ('DRAFT','SUBMITTED','APPROVED') GROUP BY status")
    return {"entities": entity_meta(), "rows": rows, "published_version": pub,
            "pending": {r["status"]: int(r["n"]) for r in pend}, "authoring": True}


def _wh_config() -> dict:
    s = get_settings()
    rows = {}
    for name in cfgmod.ENTITY_ORDER:
        rows[name] = tiers.cached(f"cfg:{name}", 60, lambda n=name: warehouse.query(
            f"SELECT * FROM {s.uc(ENTITY_TABLE[n])} ORDER BY {', '.join(cfgmod.ENTITIES[n].keys)}"))
    ver = tiers.cached("cfg:version", 60, lambda: warehouse.query(f"SELECT max(config_version) AS v FROM {s.uc('cfg_version')}"))
    return {"entities": entity_meta(), "rows": rows, "published_version": ver[0]["v"] if ver else None,
            "pending": {}, "authoring": False}


def _syn_config() -> dict:
    return {"entities": entity_meta(), "rows": seed_config.seed_rows(get_settings().catalog), "published_version": None,
            "pending": {}, "authoring": False}


def read_config() -> dict:
    return tiers.read("config", lakebase=_lb_config if lakebase.configured() else None, warehouse=_wh_config,
                      synthetic=_syn_config)


def published_rows() -> dict[str, list[dict]]:
    """Active configuration (Lakebase when up, else the published Delta copy, else the sample)."""
    payload = read_config()
    return {k: [{c: r.get(c) for c in _cols(k)} for r in v if r.get("row_status", "ACTIVE") == "ACTIVE"]
            for k, v in payload["rows"].items()}


def list_changes(status: str | None = None) -> dict:
    def lb() -> dict:
        where = "WHERE status = %s" if status else ""
        with lakebase.connection() as conn:
            rows = lakebase.fetch_all(conn, f"SELECT * FROM config_change {where} ORDER BY change_id DESC LIMIT 200",
                                      (status,) if status else None)
            pubs = lakebase.fetch_all(conn, "SELECT * FROM config_publication ORDER BY version DESC LIMIT 50")
        return {"changes": rows, "publications": pubs}
    return tiers.read("config_changes", lakebase=lb if lakebase.configured() else None,
                      synthetic=lambda: {"changes": [], "publications": []})


# --------------------------------------------------------------------------------------------------------------------
# Change requests
# --------------------------------------------------------------------------------------------------------------------


def _reason(reason: str | None, what: str = "reason") -> str:
    r = (reason or "").strip()
    if len(r) < MIN_REASON:
        raise ValidationFailed(f"a {what} of at least {MIN_REASON} characters is required")
    return r[:1000]


def _fk_problems(conn, name: str, row: dict) -> list[str]:
    errs = []
    if name == "dataset":
        if not conn.execute("SELECT 1 FROM cfg_source_system WHERE system_id = %s", (row["system_id"],)).fetchone():
            open_sys = conn.execute("SELECT 1 FROM config_change WHERE entity = 'source_system' AND entity_key = %s "
                                    "AND status IN ('DRAFT','SUBMITTED','APPROVED')", (row["system_id"],)).fetchone()
            if not open_sys:
                errs.append(f"unknown source system {row['system_id']!r}")
    if name in ("layer_object", "column_map", "expected_rule") or (name == "rule" and row.get("dataset_id") not in ("*", None)):
        ds = row.get("dataset_id")
        if not conn.execute("SELECT 1 FROM cfg_dataset WHERE dataset_id = %s", (ds,)).fetchone():
            open_ds = conn.execute("SELECT 1 FROM config_change WHERE entity = 'dataset' AND entity_key = %s "
                                   "AND status IN ('DRAFT','SUBMITTED','APPROVED')", (ds,)).fetchone()
            if not open_ds:
                errs.append(f"unknown dataset {ds!r}")
    return errs


def create_change(p: Principal, entity: str, op: str, payload: dict, reason: str, *, submit: bool = False,
                  source: str = "MANUAL", source_ref: str | None = None, conn=None) -> dict:
    require(p, "config.draft")
    if entity not in cfgmod.ENTITIES:
        raise ValidationFailed(f"unknown entity {entity!r} (one of {', '.join(cfgmod.ENTITY_ORDER)})")
    op = (op or "UPSERT").upper()
    if op not in ("UPSERT", "RETIRE"):
        raise ValidationFailed("op must be UPSERT or RETIRE")
    reason = _reason(reason)
    e = cfgmod.ENTITIES[entity]
    if op == "UPSERT":
        problems = cfgmod.validate_row(entity, payload or {})
        if problems:
            raise ValidationFailed(f"{e.label}: " + "; ".join(problems), extra={"problems": problems})
        row = cfgmod.coerce(e, payload)
    else:
        row = {k: (payload or {}).get(k) for k in e.keys}
        if any(v in (None, "") for v in row.values()):
            raise ValidationFailed(f"RETIRE needs the key ({', '.join(e.keys)})")
    key = e.key_of(row)
    if conn is None:
        _guard_write()

    def work(c) -> dict:
        before_rows = lakebase.fetch_all(c, f"SELECT {', '.join(_cols(entity))}, row_version, row_status "
                                            f"FROM {ENTITY_TABLE[entity]} WHERE {_key_where(entity)}",
                                         {k: row[k] for k in e.keys})
        before = before_rows[0] if before_rows else None
        if op == "RETIRE" and (before is None or before["row_status"] == "RETIRED"):
            raise NotFound(f"{e.label} {key} is not active")
        if op == "UPSERT":
            fk = _fk_problems(c, entity, row)
            if fk:
                raise ValidationFailed("; ".join(fk))
            if before and all(_same(before.get(k), row.get(k)) for k in _cols(entity)) and before["row_status"] == "ACTIVE":
                raise ValidationFailed(f"{e.label} {key}: nothing changed")
        status = "SUBMITTED" if submit else "DRAFT"
        try:
            got = lakebase.fetch_all(
                c, "INSERT INTO config_change (entity, entity_key, op, payload, before, status, reason, requested_by, "
                   "submitted_at, base_row_version, source, source_ref) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, "
                   "CASE WHEN %s = 'SUBMITTED' THEN now() END, %s, %s, %s) RETURNING *",
                (entity, key, op, Jsonb(row), Jsonb(before) if before else None, status, reason, p.email, status,
                 before["row_version"] if before else None, source, source_ref))
        except Exception as exc:  # noqa: BLE001
            err = classify_store_error(exc)
            if err.code == "duplicate":
                raise Conflict(f"{e.label} {key} already has an open change request — finish or withdraw it first",
                               code="open_change") from exc
            raise err from exc
        return got[0]

    if conn is not None:
        return work(conn)
    try:
        with lakebase.connection() as c, c.transaction():
            return work(c)
    except (ValidationFailed, Conflict, NotFound):
        raise
    except Exception as exc:  # noqa: BLE001
        raise classify_store_error(exc) from exc


def _same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 1e-9
        except (TypeError, ValueError):
            return False
    return str(a) == str(b)


def _get_change(conn, change_id: int, lock: bool = True) -> dict:
    rows = lakebase.fetch_all(conn, f"SELECT * FROM config_change WHERE change_id = %s{' FOR UPDATE' if lock else ''}",
                              (change_id,))
    if not rows:
        raise NotFound(f"change request {change_id} does not exist")
    return rows[0]


def submit_change(p: Principal, change_id: int) -> dict:
    require(p, "config.draft")
    _guard_write()
    with lakebase.connection() as conn, conn.transaction():
        ch = _get_change(conn, change_id)
        if ch["status"] != "DRAFT":
            raise Conflict(f"change {change_id} is {ch['status']}, only DRAFT can be submitted", code="state")
        return lakebase.fetch_all(conn, "UPDATE config_change SET status = 'SUBMITTED', submitted_at = now() "
                                        "WHERE change_id = %s RETURNING *", (change_id,))[0]


def withdraw_change(p: Principal, change_id: int) -> dict:
    require(p, "config.draft")
    _guard_write()
    with lakebase.connection() as conn, conn.transaction():
        ch = _get_change(conn, change_id)
        if ch["status"] not in ("DRAFT", "SUBMITTED"):
            raise Conflict(f"change {change_id} is {ch['status']} and can no longer be withdrawn", code="state")
        if ch["requested_by"] != p.email and not p.is_admin:
            raise Conflict("only the requester (or an app admin) can withdraw a change", code="not_owner")
        return lakebase.fetch_all(conn, "UPDATE config_change SET status = 'WITHDRAWN', reviewed_at = now(), "
                                        "reviewed_by = %s WHERE change_id = %s RETURNING *", (p.email, change_id))[0]


def _four_eyes(p: Principal, requested_by: str, override_reason: str | None) -> str | None:
    if requested_by != p.email:
        return None
    if not p.is_admin or not (override_reason or "").strip():
        raise Conflict("four-eyes rule: you cannot approve your own request (an app admin may override with a reason)",
                       code="four_eyes")
    return _reason(override_reason, "override reason")


def _apply(conn, ch: dict, actor: str) -> None:
    entity, e = ch["entity"], cfgmod.ENTITIES[ch["entity"]]
    row = ch["payload"]
    keyvals = {k: row[k] for k in e.keys}
    current = lakebase.fetch_all(conn, f"SELECT row_version FROM {ENTITY_TABLE[entity]} WHERE {_key_where(entity)} FOR UPDATE",
                                 keyvals)
    cur_version = current[0]["row_version"] if current else None
    if cur_version != ch["base_row_version"]:
        raise Conflict(f"{e.label} {ch['entity_key']} changed since this request was raised (row version "
                       f"{cur_version} ≠ {ch['base_row_version']}) — raise a new request", code="stale")
    if ch["op"] == "RETIRE":
        conn.execute(f"UPDATE {ENTITY_TABLE[entity]} SET row_status = 'RETIRED', row_version = row_version + 1, "
                     f"updated_by = %(actor)s, updated_at = now() WHERE {_key_where(entity)}", {**keyvals, "actor": actor})
        return
    cols = _cols(entity)
    v = cfgmod.coerce(e, row)
    upd = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in e.keys)
    conn.execute(f"INSERT INTO {ENTITY_TABLE[entity]} ({', '.join(cols)}, updated_by) VALUES "
                 f"({', '.join('%s' for _ in cols)}, %s) ON CONFLICT ({', '.join(e.keys)}) DO UPDATE SET {upd}, "
                 f"row_status = 'ACTIVE', row_version = {ENTITY_TABLE[entity]}.row_version + 1, "
                 f"updated_by = EXCLUDED.updated_by, updated_at = now()", [v[c] for c in cols] + [actor])


def approve_change(p: Principal, change_id: int, reason: str, override_reason: str | None = None, conn=None) -> dict:
    require(p, "config.approve")
    reason = _reason(reason, "review reason")

    def work(c) -> dict:
        ch = _get_change(c, change_id)
        if ch["status"] not in ("SUBMITTED",):
            raise Conflict(f"change {change_id} is {ch['status']}, only SUBMITTED changes can be approved", code="state")
        override = _four_eyes(p, ch["requested_by"], override_reason)
        _apply(c, ch, p.email)
        return lakebase.fetch_all(c, "UPDATE config_change SET status = 'APPROVED', reviewed_by = %s, reviewed_at = now(), "
                                     "review_reason = %s, override_reason = %s, applied_at = now() WHERE change_id = %s "
                                     "RETURNING *", (p.email, reason, override, change_id))[0]
    if conn is not None:
        return work(conn)
    _guard_write()
    with lakebase.connection() as c, c.transaction():
        return work(c)


def reject_change(p: Principal, change_id: int, reason: str) -> dict:
    require(p, "config.approve")
    reason = _reason(reason, "rejection reason")
    _guard_write()
    with lakebase.connection() as conn, conn.transaction():
        ch = _get_change(conn, change_id)
        if ch["status"] not in ("SUBMITTED", "DRAFT"):
            raise Conflict(f"change {change_id} is {ch['status']} and cannot be rejected", code="state")
        return lakebase.fetch_all(conn, "UPDATE config_change SET status = 'REJECTED', reviewed_by = %s, "
                                        "reviewed_at = now(), review_reason = %s WHERE change_id = %s RETURNING *",
                                  (p.email, reason, change_id))[0]


# --------------------------------------------------------------------------------------------------------------------
# Publish
# --------------------------------------------------------------------------------------------------------------------


def preview_publish() -> dict:
    rows = _active_rows()
    problems = cfgmod.validate(rows)
    with lakebase.connection() as conn:
        approved = lakebase.fetch_all(conn, "SELECT change_id, entity, entity_key, op, requested_by, reviewed_by "
                                            "FROM config_change WHERE status = 'APPROVED' ORDER BY change_id")
        cur = conn.execute("SELECT max(version) FROM config_publication WHERE status IN ('PUBLISHED','ADOPTED')").fetchone()[0]
    return {"problems": problems, "approved_changes": approved, "current_version": cur,
            "next_version": int(cur or 0) + 1, "row_counts": {k: len(v) for k, v in rows.items()},
            "checksum": pubmod.checksum(rows)}


def _publish_rows(rows: dict[str, list[dict]], actor: str, change_ids: list[int], notes: str) -> dict:
    s = get_settings()
    problems = cfgmod.validate(rows)
    if problems:
        raise ValidationFailed("the configuration is not publishable: " + "; ".join(problems[:15]),
                               extra={"problems": problems})
    with lakebase.connection() as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_PUBLISH_LOCK,))
        try:
            cur = conn.execute("SELECT max(version) FROM config_publication").fetchone()[0]
            try:
                delta = warehouse.query(f"SELECT max(config_version) AS v FROM {s.uc('cfg_version')}")
                delta_v = int(delta[0]["v"] or 0) if delta else 0
            except warehouse.WarehouseError as exc:
                raise StoreUnavailable(f"cannot read the published config version: {exc}", code="warehouse") from exc
            version = max(int(cur or 0), delta_v) + 1
            try:
                for stmt in pubmod.publish_sql(s.fq, rows, version, actor, change_ids, notes):
                    warehouse.execute(stmt, timeout_s=120)
            except warehouse.WarehouseError as exc:
                raise StoreUnavailable(f"publishing v{version} to Delta failed: {exc}", code="publish_failed") from exc
            counts = {cfgmod.ENTITIES[k].table: len(v) for k, v in rows.items()}
            with conn.transaction():
                conn.execute("INSERT INTO config_publication (version, published_by, change_ids, checksum, row_counts, "
                             "notes, status) VALUES (%s, %s, %s, %s, %s, %s, 'PUBLISHED')",
                             (version, actor, change_ids, pubmod.checksum(rows), Jsonb(counts), notes))
                if change_ids:
                    conn.execute("UPDATE config_change SET status = 'PUBLISHED', published_version = %s "
                                 "WHERE change_id = ANY(%s) AND status = 'APPROVED'", (version, change_ids))
                for name in cfgmod.ENTITY_ORDER:
                    conn.execute(f"UPDATE {ENTITY_TABLE[name]} SET published_version = %s WHERE row_status = 'ACTIVE'",
                                 (version,))
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_PUBLISH_LOCK,))
    tiers.invalidate("cfg:")
    return {"version": version, "row_counts": counts, "change_ids": change_ids}


def publish(p: Principal, notes: str) -> dict:
    require(p, "config.publish")
    notes = _reason(notes, "publication note")
    _guard_write()
    with lakebase.connection() as conn:
        approved = [r["change_id"] for r in lakebase.fetch_all(
            conn, "SELECT change_id FROM config_change WHERE status = 'APPROVED' ORDER BY change_id")]
    if not approved:
        raise Conflict("there are no approved changes to publish", code="nothing_to_publish")
    return _publish_rows(_active_rows(), p.email, approved, notes)


def catalogue() -> dict:
    return spec.catalogue()
