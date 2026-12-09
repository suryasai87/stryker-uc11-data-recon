"""Platform views: "Where it runs" deep links and the ER data-model payload (GET /api/data-model).

Both are built at request time from the injected configuration (no hard-coded hosts or ids). The data model reads
Unity Catalog ``information_schema`` (tables, columns, COMMENTs) for every ``stryker_uc11_*`` schema plus the
Lakebase catalog of the app schema; domains, logical relationships and the architecture are declared here and
validated by tests against the real tables.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from recon import schema as rschema

from backend.core import lakebase, tiers, warehouse
from backend.core.config import get_settings, workspace_host
from backend.domain import pgschema

log = logging.getLogger("recon.platform")
LB_PREFIX = "lb_"
PREFIX = "stryker_uc11_"


def resources() -> dict:
    s = get_settings()
    host = workspace_host()

    def url(path: str) -> str | None:
        return f"{host}{path}" if host else None

    app_name = os.environ.get("DATABRICKS_APP_NAME") or s.app_name
    groups = [{"title": "Databricks App", "items": [{"label": "App", "value": app_name, "url": url(f"/apps/{app_name}")}]}]
    jobs = []
    if s.recon_job_id:
        jobs.append({"label": "Reconciliation workflow", "value": f"{s.app_name}-run", "url": url(f"/jobs/{s.recon_job_id}")})
    if s.estate_job_id:
        jobs.append({"label": "Simulated estate builder", "value": f"{s.app_name}-estate",
                     "url": url(f"/jobs/{s.estate_job_id}")})
    if jobs:
        groups.append({"title": "Databricks Workflows", "items": jobs})
    uc = [{"label": "Framework schema (config, results)", "value": f"{s.catalog}.{s.schema}",
           "url": url(f"/explore/data/{s.catalog}/{s.schema}")}]
    for suffix, label in (("src_sap", "Source · SAP (simulated)"), ("src_sfdc", "Source · Salesforce (simulated)"),
                          ("src_oracle", "Source · Oracle EBS (simulated)"), ("src_jde", "Source · JD Edwards (simulated)"),
                          ("src_adls", "Source · ADLS files (UC Volume)"), ("landing", "Landing / Raw"),
                          ("bronze", "Bronze"), ("silver", "Silver")):
        uc.append({"label": label, "value": f"{s.catalog}.{PREFIX}{suffix}",
                   "url": url(f"/explore/data/{s.catalog}/{PREFIX}{suffix}")})
    groups.append({"title": "Unity Catalog", "items": uc})
    if s.dashboard_id:
        groups.append({"title": "AI/BI dashboard", "items": [
            {"label": "Reconciliation dashboard", "value": s.dashboard_id,
             "url": url(f"/dashboardsv3/{s.dashboard_id}/published")}]})
    if s.lakebase_project:
        groups.append({"title": "Lakebase (operational store)", "items": [
            {"label": "Project", "value": s.lakebase_project, "url": url(f"/lakebase/projects/{s.lakebase_project}")},
            {"label": "Branch · endpoint", "value": f"{s.lakebase_branch} · {s.lakebase_endpoint}",
             "url": url(f"/lakebase/projects/{s.lakebase_project}/branches/{s.lakebase_branch}")},
            {"label": "Database · schema", "value": f"{s.lakebase_database} · {s.app_schema}", "url": None}]})
    if s.warehouse_id:
        groups.append({"title": "Compute", "items": [
            {"label": "SQL warehouse", "value": s.warehouse_id, "url": url(f"/sql/warehouses/{s.warehouse_id}")}]})
    return {"groups": groups}


# --------------------------------------------------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------------------------------------------------
LAYER_OF = {"src": "source", "landing": "landing", "bronze": "bronze", "silver": "silver", "data_recon": "recon"}


def layer_of(schema: str) -> str:
    rest = schema[len(PREFIX):] if schema.startswith(PREFIX) else schema
    if rest.startswith("src_"):
        return "source"
    return LAYER_OF.get(rest, rest)


def domain_of(schema: str, table: str) -> str:
    """Every table in exactly one domain (declared rules + fallback)."""
    if schema.startswith(LB_PREFIX):
        if table.startswith("cfg_") or table in ("config_change", "config_publication", "onboarding_request"):
            return "lb_authoring"
        if table in ("run_request", "run_summary", "triage_item", "triage_event", "notification_outbox", "alert_route"):
            return "lb_operations"
        return "lb_access"
    layer = layer_of(schema)
    if layer == "source":
        return "source_systems"
    if layer == "landing":
        return "ingest_control" if table in ("batch_control",) or table.endswith("_rejects") else "landing_feeds"
    if layer == "bronze":
        return "bronze_history"
    if layer == "silver":
        return "silver_business"
    if layer == "recon":
        return "recon_metadata" if table.startswith("cfg_") else "recon_results"
    return "other"


DOMAINS = [
    ("source_systems", "Source systems (simulated)", "SAP VBAP, Salesforce Account, Oracle AR, JDE F4211 as they exist in the systems of record."),
    ("landing_feeds", "Landing / Raw feeds", "Records as extracted (text), one row per delivered record or change event, tagged with batch ids."),
    ("ingest_control", "Ingestion control", "Batch control log (extraction watermarks) and reject / quarantine tables."),
    ("bronze_history", "Bronze history", "Typed, append-only history of every landed batch."),
    ("silver_business", "Silver business tables", "Conformed, deduplicated, CDC-applied business tables."),
    ("recon_metadata", "Reconciliation metadata (published)", "The configuration the engine executes, versioned."),
    ("recon_results", "Reconciliation results & audit", "Runs, nested check results, failure samples, audit, alerts, watermarks, test oracle."),
    ("lb_authoring", "Config authoring & approval", "Working copy of the metadata, change requests, publications and onboarding."),
    ("lb_operations", "Runs, triage & notifications", "Triggered runs, run summaries, triage items + history, notification outbox."),
    ("lb_access", "Access & settings", "Admins, roles, access audit, settings, migrations."),
    ("other", "Other", "Tables outside the declared layers."),
]

# Declared logical relationships (from = referencing end). Validated against the real tables by tests.
R = "stryker_uc11_data_recon"
LB = f"{LB_PREFIX}stryker_uc11_data_recon"
RELATIONSHIPS: list[tuple[str, str, str]] = [
    (f"{R}.cfg_dataset.system_id", f"{R}.cfg_source_system.system_id", "system"),
    (f"{R}.cfg_layer_object.dataset_id", f"{R}.cfg_dataset.dataset_id", "layer objects"),
    (f"{R}.cfg_column_map.dataset_id", f"{R}.cfg_dataset.dataset_id", "column mapping"),
    (f"{R}.cfg_rule.dataset_id", f"{R}.cfg_dataset.dataset_id", "rule override"),
    (f"{R}.cfg_expected_rule.dataset_id", f"{R}.cfg_dataset.dataset_id", "expected differences"),
    (f"{R}.recon_run.config_version", f"{R}.cfg_version.config_version", "executed config"),
    (f"{R}.recon_check_result.run_id", f"{R}.recon_run.run_id", "run"),
    (f"{R}.recon_check_result.dataset_id", f"{R}.cfg_dataset.dataset_id", "dataset"),
    (f"{R}.recon_failure_detail.run_id", f"{R}.recon_run.run_id", "run"),
    (f"{R}.recon_audit.run_id", f"{R}.recon_run.run_id", "run"),
    (f"{R}.recon_alert.run_id", f"{R}.recon_run.run_id", "run"),
    (f"{R}.recon_watermark.dataset_id", f"{R}.cfg_dataset.dataset_id", "incremental state"),
    (f"{R}.demo_planted_defect.dataset_id", f"{R}.cfg_dataset.dataset_id", "test oracle"),
    ("stryker_uc11_landing.batch_control.dataset_id", f"{R}.cfg_dataset.dataset_id", "batch log"),
    ("stryker_uc11_landing.sap_vbap.(VBELN,POSNR)", "stryker_uc11_src_sap.vbap.(VBELN,POSNR)", "extracted from"),
    ("stryker_uc11_bronze.sap_vbap.(VBELN,POSNR)", "stryker_uc11_landing.sap_vbap.(VBELN,POSNR)", "typed from"),
    ("stryker_uc11_silver.sales_order_item.order_id", "stryker_uc11_bronze.sap_vbap.VBELN", "conformed from"),
    ("stryker_uc11_landing.sfdc_account.Id", "stryker_uc11_src_sfdc.account.Id", "extracted from"),
    ("stryker_uc11_bronze.sfdc_account.Id", "stryker_uc11_landing.sfdc_account.Id", "typed from"),
    ("stryker_uc11_silver.customer_account.account_id", "stryker_uc11_bronze.sfdc_account.Id", "conformed from"),
    ("stryker_uc11_landing.oracle_ra_customer_trx_all.CUSTOMER_TRX_ID",
     "stryker_uc11_src_oracle.ra_customer_trx_all.CUSTOMER_TRX_ID", "CDC of"),
    ("stryker_uc11_bronze.oracle_ra_customer_trx_all.CUSTOMER_TRX_ID",
     "stryker_uc11_landing.oracle_ra_customer_trx_all.CUSTOMER_TRX_ID", "typed from"),
    ("stryker_uc11_silver.ar_invoice.trx_id", "stryker_uc11_bronze.oracle_ra_customer_trx_all.CUSTOMER_TRX_ID",
     "CDC applied from"),
    ("stryker_uc11_landing.jde_f4211.(SDDOCO,SDLNID)", "stryker_uc11_src_jde.f4211.(SDDOCO,SDLNID)", "extracted from"),
    ("stryker_uc11_bronze.jde_f4211.(SDDOCO,SDLNID)", "stryker_uc11_landing.jde_f4211.(SDDOCO,SDLNID)", "typed from"),
    ("stryker_uc11_silver.jde_sales_order_line.order_number", "stryker_uc11_bronze.jde_f4211.SDDOCO", "conformed from"),
    ("stryker_uc11_bronze.adls_inventory_snapshot.(plant_code,sku,lot_number)",
     "stryker_uc11_landing.adls_inventory_snapshot.(plant_code,sku,lot_number)", "typed from"),
    ("stryker_uc11_silver.inventory_position.(plant,sku,lot_number)",
     "stryker_uc11_bronze.adls_inventory_snapshot.(plant_code,sku,lot_number)", "conformed from"),
    ("stryker_uc11_landing.adls_inventory_snapshot_rejects._batch_id", "stryker_uc11_landing.batch_control.batch_id",
     "rejected in batch"),
    ("stryker_uc11_bronze.adls_price_list.(price_list_id,sku,customer_tier)",
     "stryker_uc11_landing.adls_price_list.(price_list_id,sku,customer_tier)", "typed from"),
    ("stryker_uc11_silver.price_list.(price_list_id,sku,customer_tier)",
     "stryker_uc11_bronze.adls_price_list.(price_list_id,sku,customer_tier)", "conformed from"),
    (f"{LB}.cfg_dataset.system_id", f"{LB}.cfg_source_system.system_id", "system"),
    (f"{LB}.cfg_layer_object.dataset_id", f"{LB}.cfg_dataset.dataset_id", "layer objects"),
    (f"{LB}.cfg_column_map.dataset_id", f"{LB}.cfg_dataset.dataset_id", "column mapping"),
    (f"{LB}.cfg_expected_rule.dataset_id", f"{LB}.cfg_dataset.dataset_id", "expected differences"),
    (f"{LB}.config_change.published_version", f"{LB}.config_publication.version", "published in"),
    (f"{LB}.onboarding_request.dataset_id", f"{LB}.cfg_dataset.dataset_id", "onboards"),
    (f"{LB}.triage_event.triage_id", f"{LB}.triage_item.triage_id", "history"),
    (f"{LB}.triage_item.last_seen_run", f"{LB}.run_summary.run_id", "last seen in"),
    (f"{LB}.run_request.job_run_id", f"{LB}.run_summary.job_run_id", "mirrored as"),
    (f"{LB}.notification_outbox.ref_id", f"{LB}.triage_item.triage_id", "about"),
]

PRIMARY_KEYS = {
    f"{R}.recon_run": ["run_id"], f"{R}.recon_check_result": ["run_id", "dataset_id", "layer_pair"],
    f"{R}.recon_failure_detail": ["run_id", "dataset_id", "layer_pair"], f"{R}.recon_audit": ["run_id", "task_key"],
    f"{R}.recon_watermark": ["dataset_id", "layer_pair"], f"{R}.recon_alert": ["alert_id"],
    f"{R}.cfg_version": ["config_version"], f"{R}.demo_planted_defect": ["defect_id"],
    "stryker_uc11_landing.batch_control": ["dataset_id", "batch_id"],
}


def _ends(text: str) -> tuple[str, list[str]]:
    schema, table, cols = text.split(".", 2)
    return f"{schema}.{table}", [c.strip() for c in cols.strip("()").split(",")]


def relationships() -> list[dict]:
    out = []
    for i, (f, t, label) in enumerate(RELATIONSHIPS, start=1):
        ft, fc = _ends(f)
        tt, tc = _ends(t)
        out.append({"id": f"rel-{i:02d}", "from": f, "to": t, "label": label, "from_table": ft, "from_columns": fc,
                    "to_table": tt, "to_columns": tc, "kind": "lakebase" if f.startswith(LB_PREFIX) else "uc"})
    return out


def _pk_from_config(rows: dict[str, list[dict]]) -> dict[str, list[str]]:
    """Primary keys of every configured layer object, straight from the column mapping (declared metadata)."""
    out: dict[str, list[str]] = {}
    colmap = rows.get("column_map", [])
    for lo in rows.get("layer_object", []):
        if lo.get("object_type") != "TABLE":
            continue
        parts = str(lo["object_name"]).split(".")
        if len(parts) != 3:
            continue
        key = f"{parts[1]}.{parts[2]}"
        prefix = {"SOURCE": "src", "LANDING": "landing", "BRONZE": "bronze", "SILVER": "silver"}[lo["layer"]]
        pk = [c[f"{prefix}_column"] for c in sorted(colmap, key=lambda c: c.get("ordinal") or 0)
              if c.get("dataset_id") == lo["dataset_id"] and c.get("is_primary_key") and c.get(f"{prefix}_column")]
        if pk:
            out[key] = pk
    return out


def architecture(counts: dict[str, int]) -> dict:
    s = get_settings()
    t = lambda sch, tb: f"{sch}.{tb}"  # noqa: E731
    ext = [
        ("sap", "SAP ECC 6.0", "Sales order items (VBAP)", "SAP", [t("stryker_uc11_src_sap", "vbap")]),
        ("sfdc", "Salesforce", "Accounts (Bulk API)", "SF", [t("stryker_uc11_src_sfdc", "account")]),
        ("oracle", "Oracle EBS R12", "AR invoices (GoldenGate CDC)", "ORA", [t("stryker_uc11_src_oracle", "ra_customer_trx_all")]),
        ("jde", "JD Edwards E1", "Sales order detail (F4211)", "JDE", [t("stryker_uc11_src_jde", "f4211")]),
        ("adls", "ADLS Gen2 drops", "CSV / Parquet files", "ADLS", [t("stryker_uc11_landing", "adls_inventory_snapshot")]),
    ]
    nodes: list[dict[str, Any]] = []
    for i, (nid, label, vendor, mono, targets) in enumerate(ext):
        nodes.append({"id": nid, "label": label, "vendor": vendor, "kind": "external", "zone": "outside", "col": 0,
                      "row": i, "logo": None, "mono": mono, "targets": targets,
                      "summary": f"System of record — simulated in this demo by a Unity Catalog schema "
                                 f"{'(a UC Volume for files)' if nid == 'adls' else ''}; referenced, never modified.",
                      "facts": [{"label": "Reconciled as", "value": vendor}, {"label": "Write-back", "value": "None"}]})
    inside = [
        ("lane_source", "Source (simulated)", "source", 1, 0, ["unity-catalog", "delta-lake"], "Current state of each source"),
        ("lane_landing", "Landing / Raw", "landing", 2, 0, ["unity-catalog", "delta-lake"], "Records as extracted, batch-tagged"),
        ("lane_bronze", "Bronze", "bronze", 3, 0, ["unity-catalog", "delta-lake"], "Typed append-only history"),
        ("lane_silver", "Silver", "silver", 4, 0, ["unity-catalog", "delta-lake"], "Conformed current state"),
        ("engine", "Reconciliation engine", None, 2, 1, ["databricks"], "Databricks Workflows: 5 parallel layer-pair tasks"),
        ("lane_recon", "Recon metadata & results", "recon", 3, 1, ["unity-catalog", "delta-lake"], "Published config, results, audit"),
        ("lakebase", f"Lakebase · {s.app_schema}", "lakebase", 4, 1, ["lakebase"], "Authoring, approvals, triage, outbox"),
        ("app", "Databricks App", None, 3, 2, ["databricks-apps"], "Dashboards, drill-down, config, triage"),
        ("aibi", "AI/BI dashboard", None, 4, 2, ["unity-catalog"], "Databricks SQL dashboard over the result views"),
    ]
    for nid, label, lane, col, row, products, summary in inside:
        node = {"id": nid, "label": label, "kind": "layer" if lane and nid.startswith("lane_") else (
            "store" if nid == "lakebase" else "service" if nid in ("engine",) else "consumer"),
            "zone": "inside", "col": col, "row": row, "products": products, "logo": None, "summary": summary}
        if lane:
            node["lane"] = lane
            node["tables"] = counts.get(lane, 0)
        nodes.append(node)
    edges = [
        {"from": "sap", "to": "lane_source", "label": "simulated copy", "kind": "read"},
        {"from": "sfdc", "to": "lane_source", "label": "simulated copy", "kind": "read"},
        {"from": "oracle", "to": "lane_source", "label": "simulated copy", "kind": "read"},
        {"from": "jde", "to": "lane_source", "label": "simulated copy", "kind": "read"},
        {"from": "adls", "to": "lane_landing", "label": "files in a UC Volume", "kind": "read"},
        {"from": "lane_source", "to": "lane_landing", "label": "extract", "kind": "flow"},
        {"from": "lane_landing", "to": "lane_bronze", "label": "type + append", "kind": "flow"},
        {"from": "lane_bronze", "to": "lane_silver", "label": "conform + CDC", "kind": "flow"},
        {"from": "lane_recon", "to": "engine", "label": "published config", "kind": "flow"},
        {"from": "engine", "to": "lane_recon", "label": "results · audit · alerts", "kind": "flow"},
        {"from": "lakebase", "to": "lane_recon", "label": "publish (versioned)", "kind": "flow"},
        {"from": "lane_recon", "to": "app", "label": "results via warehouse", "kind": "flow"},
        {"from": "app", "to": "lakebase", "label": "authoring · triage · outbox", "kind": "flow"},
        {"from": "lane_recon", "to": "aibi", "label": "views", "kind": "flow"},
    ]
    for i, e in enumerate(edges):
        e["id"] = f"arch-{i:02d}"
    return {"title": "Stryker UC11 — metadata-driven reconciliation across Source → Landing → Bronze → Silver",
            "boundary": "Databricks", "nodes": nodes, "edges": edges}


def _uc_model() -> dict:
    s = get_settings()
    cat = s.catalog
    tables = warehouse.query(
        f"SELECT table_schema, table_name, table_type, comment FROM `{cat}`.information_schema.tables "
        f"WHERE table_schema LIKE 'stryker\\\\_uc11\\\\_%' ORDER BY table_schema, table_name")
    cols = warehouse.query(
        f"SELECT table_schema, table_name, column_name, full_data_type, is_nullable, comment, ordinal_position "
        f"FROM `{cat}`.information_schema.columns WHERE table_schema LIKE 'stryker\\\\_uc11\\\\_%' "
        f"ORDER BY table_schema, table_name, ordinal_position")
    base = [t for t in tables if str(t.get("table_type") or "").upper() not in ("VIEW",)]
    counts: dict[str, int] = {}
    if base:
        union = " UNION ALL ".join(f"SELECT '{t['table_schema']}.{t['table_name']}' AS t, count(*) AS n FROM "
                                   f"`{cat}`.`{t['table_schema']}`.`{t['table_name']}`" for t in base)
        try:
            counts = {r["t"]: int(r["n"]) for r in warehouse.query(union, timeout_s=50)}
        except warehouse.WarehouseError:
            counts = {}
    return {"tables": tables, "columns": cols, "counts": counts}


def _lb_model() -> dict:
    s = get_settings()
    with lakebase.connection(timeout=5.0) as conn:
        cols = lakebase.fetch_all(conn, "SELECT c.table_name, c.column_name, c.data_type, c.is_nullable, "
                                        "col_description((quote_ident(c.table_schema)||'.'||quote_ident(c.table_name))::regclass, "
                                        "c.ordinal_position) AS comment FROM information_schema.columns c "
                                        "WHERE c.table_schema = %s ORDER BY c.table_name, c.ordinal_position", (s.app_schema,))
        names = sorted({c["table_name"] for c in cols})
        counts = {}
        for n in names:
            counts[n] = conn.execute(f'SELECT count(*) FROM "{s.app_schema}"."{n}"').fetchone()[0]
        comments = {r["relname"]: r["d"] for r in lakebase.fetch_all(
            conn, "SELECT c.relname, obj_description(c.oid) AS d FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                  "WHERE n.nspname = %s AND c.relkind = 'r'", (s.app_schema,))}
        pks = {}
        for r in lakebase.fetch_all(conn, "SELECT tc.table_name, kcu.column_name FROM information_schema.table_constraints tc "
                                          "JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
                                          "AND tc.table_schema = kcu.table_schema WHERE tc.table_schema = %s AND "
                                          "tc.constraint_type = 'PRIMARY KEY' ORDER BY kcu.ordinal_position", (s.app_schema,)):
            pks.setdefault(r["table_name"], []).append(r["column_name"])
    return {"columns": cols, "counts": counts, "comments": comments, "pks": pks}


def _declared_uc() -> dict:
    """Synthetic tier: the framework schema as declared in code (no live catalog)."""
    s = get_settings()
    tables, cols = [], []
    for name, spec_ in {**rschema.TABLES, **rschema.config_tables()}.items():
        tables.append({"table_schema": s.schema, "table_name": name, "table_type": "MANAGED", "comment": spec_["comment"]})
        for i, (c, t, cm) in enumerate(spec_["fields"], start=1):
            cols.append({"table_schema": s.schema, "table_name": name, "column_name": c,
                         "full_data_type": t if isinstance(t, str) else "struct/array", "is_nullable": "YES",
                         "comment": cm, "ordinal_position": i})
    return {"tables": tables, "columns": cols, "counts": {}}


def _declared_lb() -> dict:
    cols = []
    for name in pgschema.PG_TABLES:
        cols.append({"table_name": name, "column_name": "…", "data_type": "", "is_nullable": "YES", "comment": None})
    return {"columns": cols, "counts": {}, "comments": dict(pgschema.TABLE_COMMENTS), "pks": {}}


def build_model(uc: dict, lb: dict, cfg_rows: dict | None = None) -> dict:
    s = get_settings()
    pk_cfg = _pk_from_config(cfg_rows or {})
    by_table: dict[tuple[str, str], list[dict]] = {}
    for c in uc["columns"]:
        by_table.setdefault((c["table_schema"], c["table_name"]), []).append(c)
    schemas: dict[str, dict] = {}
    layer_counts: dict[str, int] = {}
    for t in uc["tables"]:
        sch, name = t["table_schema"], t["table_name"]
        if str(t.get("table_type") or "").upper() == "VIEW":
            continue
        layer = layer_of(sch)
        key = f"{sch}.{name}"
        pk = PRIMARY_KEYS.get(key) or pk_cfg.get(key) or []
        so = schemas.setdefault(sch, {"name": sch, "layer": layer, "full_name": f"{s.catalog}.{sch}",
                                      "comment": None, "tables": []})
        so["tables"].append({
            "table": name, "name": name, "full_name": f"{s.catalog}.{sch}.{name}", "layer": layer,
            "comment": t.get("comment") or "", "row_count": uc["counts"].get(key),
            "primary_key": pk, "primary_key_source": "declared" if pk else None, "domain": domain_of(sch, name),
            "columns": [{"name": c["column_name"], "type": c["full_data_type"], "comment": c.get("comment") or "",
                         "nullable": str(c.get("is_nullable") or "YES").upper() == "YES"} for c in by_table.get((sch, name), [])]})
        layer_counts[layer] = layer_counts.get(layer, 0) + 1
    lb_tables = []
    lb_cols: dict[str, list[dict]] = {}
    for c in lb["columns"]:
        lb_cols.setdefault(c["table_name"], []).append(c)
    lb_schema = f"{LB_PREFIX}{s.app_schema}"
    for name, cs in sorted(lb_cols.items()):
        lb_tables.append({"name": name, "primary_key": lb["pks"].get(name, []), "comment": lb["comments"].get(name) or "",
                          "row_count": lb["counts"].get(name), "domain": domain_of(lb_schema, name),
                          "columns": [{"name": c["column_name"], "type": str(c["data_type"]).upper(),
                                       "nullable": str(c.get("is_nullable") or "YES").upper() == "YES",
                                       "comment": c.get("comment") or ""} for c in cs]})
    layer_counts["lakebase"] = len(lb_tables)
    all_ids = [f"{sch}.{t['table']}" for sch, so in schemas.items() for t in so["tables"]] + \
              [f"{lb_schema}.{t['name']}" for t in lb_tables]
    domains = []
    for did, dname, summary in DOMAINS:
        members = [i for i in all_ids if domain_of(i.rsplit(".", 1)[0], i.rsplit(".", 1)[1]) == did]
        if members:
            domains.append({"id": did, "name": dname, "summary": summary, "tables": members})
    rels = [r for r in relationships() if r["from_table"] in all_ids and r["to_table"] in all_ids]
    return {"catalog": s.catalog, "schemas": list(schemas.values()),
            "lakebase": {"schema": lb_schema, "tier": "production", "tables": lb_tables},
            "domains": domains, "relationships": rels, "architecture": architecture(layer_counts),
            "totals": {"uc_tables": sum(len(so["tables"]) for so in schemas.values()), "lakebase_tables": len(lb_tables),
                       "uc_rows": sum(v for v in uc["counts"].values()), "lakebase_rows": sum(lb["counts"].values())},
            "row_counts": {"uc": uc["counts"], "lakebase": lb["counts"]}}


def data_model() -> dict:
    from backend.domain import configsvc

    def wh() -> dict:
        uc = tiers.cached("dm:uc", 600, _uc_model)
        try:
            lb = _lb_model()
        except Exception:  # noqa: BLE001 — Lakebase part degrades to the declared schema
            lb = _declared_lb()
        try:
            cfg = configsvc.published_rows()
        except Exception:  # noqa: BLE001
            cfg = {}
        return build_model(uc, lb, cfg)

    def syn() -> dict:
        return build_model(_declared_uc(), _declared_lb(), {})

    return tiers.read("data_model", warehouse=wh, synthetic=syn)


__all__ = ["DOMAINS", "RELATIONSHIPS", "build_model", "data_model", "domain_of", "relationships", "resources"]
