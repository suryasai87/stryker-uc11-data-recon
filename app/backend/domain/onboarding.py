"""Zero-code onboarding of a new table: discover the four layer objects' physical schemas, propose the column
mapping automatically, let an engineer adjust it, and on steward approval generate the configuration rows
(dataset + 4 layer objects + column maps) as approved change requests — optionally publishing immediately.
No engine code changes: the next run reconciles the new dataset.

Discovery reads ``information_schema.columns`` for tables and ``DESCRIBE QUERY SELECT * FROM read_files(...)`` for
volume files, through the SQL warehouse (the app service principal needs SELECT / READ VOLUME on those objects).
"""
from __future__ import annotations

import re
from typing import Any

from psycopg.types.json import Jsonb

from recon import config as cfgmod
from recon import spec

from backend.core import lakebase, tiers, warehouse
from backend.core.config import get_settings
from backend.core.errors import Conflict, NotFound, StoreUnavailable, ValidationFailed
from backend.domain import configsvc
from backend.domain.roles import Principal, require

_TABLE3 = re.compile(r"^[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+$")
_VOLUME = re.compile(r"^/Volumes/[A-Za-z0-9_\-]+/[A-Za-z0-9_\-]+/[A-Za-z0-9_\-]+(/[A-Za-z0-9_.=\-]+)*/?$")
TECH = re.compile(r"^_")


def snake(name: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.strip())
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    return s if re.match(r"^[a-z]", s) else f"c_{s}"


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def describe(obj: dict) -> list[dict]:
    """Physical columns [{name, type}] of one layer object (raises ValidationFailed / StoreUnavailable)."""
    kind = (obj.get("object_type") or "TABLE").upper()
    name = (obj.get("object_name") or "").strip()
    if kind == "TABLE":
        if not _TABLE3.match(name):
            raise ValidationFailed(f"{name!r} is not a catalog.schema.table name")
        cat, sch, tbl = name.split(".")
        sql = (f"SELECT column_name AS name, full_data_type AS type FROM `{cat}`.information_schema.columns "
               f"WHERE table_schema = :s AND table_name = :t ORDER BY ordinal_position")
        try:
            rows = warehouse.query(sql, {"s": sch, "t": tbl})
        except warehouse.WarehouseError as exc:
            raise StoreUnavailable(f"cannot describe {name}: {exc}", code="warehouse") from exc
        if not rows:
            raise ValidationFailed(f"{name} does not exist or is not readable by the app")
        return [{"name": r["name"], "type": spec.norm_type(r["type"])} for r in rows]
    fmt = (obj.get("file_format") or "").lower()
    if fmt not in spec.FILE_FORMATS:
        raise ValidationFailed(f"file_format must be one of {', '.join(spec.FILE_FORMATS)}")
    if not _VOLUME.match(name):
        raise ValidationFailed(f"{name!r} is not a /Volumes/<catalog>/<schema>/<volume>/... path")
    opts = ", header => true" if fmt == "csv" else ""
    try:
        rows = warehouse.query(f"DESCRIBE QUERY SELECT * FROM read_files('{name}', format => '{fmt}'{opts})")
    except warehouse.WarehouseError as exc:
        raise StoreUnavailable(f"cannot read files under {name}: {exc}", code="warehouse") from exc
    return [{"name": r["col_name"], "type": spec.norm_type(r["data_type"])} for r in rows
            if r.get("col_name") and not str(r["col_name"]).startswith("#") and r["col_name"] != "_rescued_data"]


def propose(objects: dict[str, dict], primary_key: list[str] | None, schemas: dict[str, list[dict]]) -> dict:
    """Auto-map columns across layers by normalised name (case / underscore insensitive). Pure."""
    def usable(layer: str, cols: list[dict]) -> list[dict]:
        role = {str(objects[layer].get(k) or "").lower() for k in ("batch_column", "watermark_column", "cdc_op_column",
                                                                  "order_column")}
        return [c for c in cols if not TECH.search(c["name"]) and c["name"].lower() not in role]
    by_layer = {lyr: {norm(c["name"]): c for c in usable(lyr, schemas.get(lyr, []))} for lyr in spec.LAYERS}
    anchor = "SOURCE" if by_layer["SOURCE"] else "SILVER"
    order = list(by_layer[anchor].keys()) + [k for lyr in spec.LAYERS for k in by_layer[lyr] if k not in by_layer[anchor]]
    seen: list[str] = []
    for k in order:
        if k not in seen:
            seen.append(k)
    pk = {norm(x) for x in (primary_key or [])}
    columns, unmatched = [], {lyr: [] for lyr in spec.LAYERS}
    for i, k in enumerate(seen, start=1):
        cols = {lyr: by_layer[lyr].get(k) for lyr in spec.LAYERS}
        present = [lyr for lyr in spec.LAYERS if cols[lyr]]
        if len(present) == 1 and present[0] != anchor:
            unmatched[present[0]].append(cols[present[0]]["name"])
            continue
        typed = cols.get("SILVER") or cols.get("BRONZE") or cols.get("SOURCE") or cols.get("LANDING")
        ctype = typed["type"]
        base_name = (cols.get("SILVER") or typed)["name"]
        row: dict[str, Any] = {"canonical_name": snake(base_name), "ordinal": i, "canonical_type": ctype,
                               "is_primary_key": k in pk, "is_business_key": k in pk, "nullable": k not in pk,
                               "compare_values": k not in pk, "tolerance": None, "description": None}
        for lyr, prefix in (("SOURCE", "src"), ("LANDING", "landing"), ("BRONZE", "bronze"), ("SILVER", "silver")):
            c = cols.get(lyr)
            row[f"{prefix}_column"] = c["name"] if c else None
            row[f"{prefix}_type"] = c["type"] if c else None
            tr = None
            if c and c["type"] == "string" and ctype == "date":
                tr = "TO_DATE"
            elif c and c["type"] == "string" and ctype == "timestamp":
                tr = "TO_TIMESTAMP"
            elif c and c["type"] == "string" and ctype.startswith("decimal"):
                tr = "TO_DECIMAL_2" if ctype.endswith(",2)") else None
            row[f"{prefix}_transform"] = tr
        columns.append(row)
    if pk and not any(c["is_primary_key"] for c in columns):
        raise ValidationFailed("none of the primary-key columns was found in the discovered schemas")
    return {"columns": columns, "unmatched": unmatched,
            "notes": [f"{len(columns)} canonical columns proposed from {anchor}",
                      *[f"{lyr}: {', '.join(v)} not matched in other layers" for lyr, v in unmatched.items() if v]]}


def _clean_objects(raw: dict) -> dict[str, dict]:
    out = {}
    for lyr in spec.LAYERS:
        o = dict((raw or {}).get(lyr) or {})
        if not o.get("object_name"):
            raise ValidationFailed(f"{lyr} object_name is required")
        o["object_type"] = (o.get("object_type") or "TABLE").upper()
        out[lyr] = o
    return out


def discover(p: Principal, body: dict) -> dict:
    require(p, "onboarding.request")
    objects = _clean_objects(body.get("objects") or {})
    schemas = {lyr: describe(o) for lyr, o in objects.items()}
    prop = propose(objects, body.get("primary_key"), schemas)
    return {"schemas": schemas, "proposal": prop}


def _payload_rows(req: dict) -> dict[str, list[dict]]:
    """The config rows an onboarding request generates."""
    pay, prop = req["payload"], req["proposal"] or {}
    ds_id = req["dataset_id"]
    dataset = {"dataset_id": ds_id, "system_id": req["system_id"], "business_name": req.get("business_name") or ds_id,
               "domain": pay.get("domain"), "criticality": pay.get("criticality") or "MEDIUM",
               "load_type": pay.get("load_type") or "FULL", "batch_control_object": pay.get("batch_control_object"),
               "hash_buckets": int(pay.get("hash_buckets") or 8), "sample_limit": int(pay.get("sample_limit") or 5),
               "max_attempts": int(pay.get("max_attempts") or 2), "owner_team": pay.get("owner_team"),
               "description": pay.get("description") or f"Onboarded through the app (request #{req['request_id']}).",
               "is_active": True}
    layers = []
    for lyr, o in (pay.get("objects") or {}).items():
        layers.append({"dataset_id": ds_id, "layer": lyr, "object_type": o.get("object_type") or "TABLE",
                       "object_name": o["object_name"], "file_format": o.get("file_format"),
                       "file_options": o.get("file_options"), "batch_column": o.get("batch_column"),
                       "watermark_column": o.get("watermark_column"), "watermark_transform": o.get("watermark_transform"),
                       "cdc_op_column": o.get("cdc_op_column"), "order_column": o.get("order_column"),
                       "row_filter": o.get("row_filter"), "technical_columns": o.get("technical_columns") or "^_",
                       "cluster_columns": o.get("cluster_columns"), "description": o.get("description")})
    cols = [{"dataset_id": ds_id, **c} for c in prop.get("columns") or []]
    return {"dataset": [dataset], "layer_object": layers, "column_map": cols}


def create_request(p: Principal, body: dict) -> dict:
    require(p, "onboarding.request")
    ds_id = (body.get("dataset_id") or "").strip()
    system_id = (body.get("system_id") or "").strip()
    if not re.match(r"^[A-Z][A-Z0-9_]*\.[A-Z][A-Z0-9_]*$", ds_id):
        raise ValidationFailed("dataset_id must look like SYSTEM.TABLE (upper-case)")
    if not ds_id.startswith(system_id + "."):
        raise ValidationFailed("dataset_id must start with the system id")
    reason = configsvc._reason(body.get("reason"), "business reason")
    objects = _clean_objects(body.get("objects") or {})
    proposal = body.get("proposal")
    if not proposal:
        proposal = discover(p, body)["proposal"]
    if not any(c.get("is_primary_key") for c in proposal.get("columns") or []):
        raise ValidationFailed("the mapping needs at least one primary-key column")
    payload = {k: body.get(k) for k in ("domain", "criticality", "load_type", "batch_control_object", "hash_buckets",
                                        "sample_limit", "max_attempts", "owner_team", "description")}
    payload["objects"] = objects
    payload["reason"] = reason
    draft = {"request_id": 0, "dataset_id": ds_id, "system_id": system_id, "business_name": body.get("business_name"),
             "payload": payload, "proposal": proposal}
    rows = _payload_rows(draft)
    for name, items in rows.items():
        for r in items:
            problems = cfgmod.validate_row(name, r)
            if problems:
                raise ValidationFailed(f"{cfgmod.ENTITIES[name].label}: " + "; ".join(problems), extra={"problems": problems})
    configsvc._guard_write()
    status = "SUBMITTED" if body.get("submit", True) else "DRAFT"
    with lakebase.connection() as conn, conn.transaction():
        if conn.execute("SELECT 1 FROM cfg_dataset WHERE dataset_id = %s AND row_status = 'ACTIVE'", (ds_id,)).fetchone():
            raise Conflict(f"{ds_id} is already onboarded", code="duplicate")
        if not conn.execute("SELECT 1 FROM cfg_source_system WHERE system_id = %s", (system_id,)).fetchone():
            raise ValidationFailed(f"unknown source system {system_id!r} — add it in Configuration first")
        try:
            row = lakebase.fetch_all(conn, "INSERT INTO onboarding_request (dataset_id, system_id, business_name, payload, "
                                           "proposal, status, requested_by, submitted_at) VALUES (%s,%s,%s,%s,%s,%s,%s,"
                                           "CASE WHEN %s = 'SUBMITTED' THEN now() END) RETURNING *",
                                     (ds_id, system_id, body.get("business_name"), Jsonb(payload), Jsonb(proposal),
                                      status, p.email, status))[0]
        except Exception as exc:  # noqa: BLE001
            from backend.core.errors import classify_store_error

            err = classify_store_error(exc)
            if err.code == "duplicate":
                raise Conflict(f"an onboarding request for {ds_id} is already open", code="duplicate") from exc
            raise err from exc
    return row


def list_requests() -> dict:
    def lb() -> dict:
        with lakebase.connection() as conn:
            return {"requests": lakebase.fetch_all(conn, "SELECT * FROM onboarding_request ORDER BY request_id DESC")}
    return tiers.read("onboarding", lakebase=lb if lakebase.configured() else None, synthetic=lambda: {"requests": []})


def approve(p: Principal, request_id: int, reason: str, override_reason: str | None, publish_now: bool) -> dict:
    require(p, "onboarding.approve")
    reason = configsvc._reason(reason, "review reason")
    configsvc._guard_write()
    with lakebase.connection() as conn, conn.transaction():
        rows = lakebase.fetch_all(conn, "SELECT * FROM onboarding_request WHERE request_id = %s FOR UPDATE", (request_id,))
        if not rows:
            raise NotFound(f"onboarding request {request_id} does not exist")
        req = rows[0]
        if req["status"] != "SUBMITTED":
            raise Conflict(f"request {request_id} is {req['status']}, only SUBMITTED requests can be approved", code="state")
        override = configsvc._four_eyes(p, req["requested_by"], override_reason)
        gen = _payload_rows(req)
        current = configsvc._active_rows(conn)
        merged = {k: list(v) + gen.get(k, []) for k, v in current.items()}
        problems = [x for x in cfgmod.validate(merged) if req["dataset_id"] in x]
        if problems:
            raise ValidationFailed("the generated configuration is invalid: " + "; ".join(problems),
                                   extra={"problems": problems})
        change_ids = []
        for name in ("dataset", "layer_object", "column_map"):
            for r in gen[name]:
                ch = configsvc.create_change(p, name, "UPSERT", r, f"Onboarding #{request_id}: {req['payload'].get('reason')}",
                                             submit=True, source="ONBOARDING", source_ref=str(request_id), conn=conn)
                conn.execute("UPDATE config_change SET requested_by = %s WHERE change_id = %s",
                             (req["requested_by"], ch["change_id"]))
                configsvc.approve_change(p, ch["change_id"], f"Onboarding #{request_id} approved: {reason}",
                                         override or ("onboarding bundle approved" if req["requested_by"] == p.email else None),
                                         conn=conn)
                change_ids.append(ch["change_id"])
        conn.execute("UPDATE onboarding_request SET status = 'APPROVED', reviewed_by = %s, reviewed_at = now(), "
                     "review_reason = %s, override_reason = %s, change_ids = %s WHERE request_id = %s",
                     (p.email, reason, override, change_ids, request_id))
    out: dict[str, Any] = {"request_id": request_id, "change_ids": change_ids, "status": "APPROVED"}
    if publish_now:
        pub = configsvc.publish(p, f"Onboarded {req['dataset_id']} (request #{request_id})")
        with lakebase.connection() as conn:
            conn.execute("UPDATE onboarding_request SET status = 'ONBOARDED', published_version = %s WHERE request_id = %s",
                         (pub["version"], request_id))
        out.update(status="ONBOARDED", published_version=pub["version"])
    return out


def reject(p: Principal, request_id: int, reason: str) -> dict:
    require(p, "onboarding.approve")
    reason = configsvc._reason(reason, "rejection reason")
    configsvc._guard_write()
    with lakebase.connection() as conn:
        rows = lakebase.fetch_all(conn, "UPDATE onboarding_request SET status = 'REJECTED', reviewed_by = %s, "
                                        "reviewed_at = now(), review_reason = %s WHERE request_id = %s AND status IN "
                                        "('SUBMITTED','DRAFT') RETURNING *", (p.email, reason, request_id))
    if not rows:
        raise Conflict(f"request {request_id} is not open", code="state")
    return rows[0]


def mark_onboarded_on_publish() -> None:
    """Approved requests whose changes are now published become ONBOARDED (publish from the Configuration page)."""
    with lakebase.connection() as conn:
        conn.execute("UPDATE onboarding_request r SET status = 'ONBOARDED', published_version = c.v FROM ("
                     "SELECT o.request_id, max(ch.published_version) AS v FROM onboarding_request o JOIN config_change ch "
                     "ON ch.change_id = ANY(o.change_ids) WHERE o.status = 'APPROVED' GROUP BY o.request_id "
                     "HAVING bool_and(ch.status = 'PUBLISHED')) c WHERE r.request_id = c.request_id")


__all__ = ["approve", "create_request", "describe", "discover", "list_requests", "mark_onboarded_on_publish",
           "propose", "reject", "snake"]
