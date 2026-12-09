"""Sample metadata — the initial configuration for the five simulated source systems (SAP, Salesforce, Oracle EBS,
JD Edwards, ADLS files). These rows ARE the metadata design's sample records: the app seeds Lakebase with them on
first start and publishes them (config v1) to the Delta copy the engine reads.

``{catalog}`` is replaced with the deployment's catalog, so the same config works in any workspace.
The ADLS.PRICE_LIST dataset is deliberately absent: it is onboarded through the app (zero code) as the proof that
new tables need configuration rows only.
"""
from __future__ import annotations

import json
from typing import Any

LND = "{catalog}.stryker_uc11_landing"
BATCH_CONTROL = f"{LND}.batch_control"


def _j(d: dict) -> str:
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


SOURCE_SYSTEMS = [
    {"system_id": "SAP", "system_name": "SAP ECC 6.0 (global ERP)", "system_type": "ERP", "connector": "UC_TABLE",
     "naming_convention": "UPPER (ABAP DDIC, leading zeros)", "owner_team": "SAP Integration",
     "description": "Order-to-cash and materials. Extracted with ODP delta queues into landing.", "is_active": True},
    {"system_id": "SFDC", "system_name": "Salesforce Sales Cloud", "system_type": "CRM", "connector": "UC_TABLE",
     "naming_convention": "PascalCase API names", "owner_team": "CRM Platform",
     "description": "Accounts and opportunities. Daily Bulk API full snapshots (queryAll includes soft deletes).",
     "is_active": True},
    {"system_id": "ORACLE", "system_name": "Oracle E-Business Suite R12 (AR)", "system_type": "DATABASE",
     "connector": "UC_TABLE", "naming_convention": "UPPER_SNAKE", "owner_team": "Finance Systems",
     "description": "Receivables. GoldenGate CDC change log (I/U/D) lands every batch.", "is_active": True},
    {"system_id": "JDE", "system_name": "JD Edwards EnterpriseOne 9.2", "system_type": "ERP", "connector": "UC_TABLE",
     "naming_convention": "JDE aliases (table prefix + 4 chars), Julian dates, implied decimals",
     "owner_team": "Instruments ERP", "description": "Instruments division sales orders (F4211).", "is_active": True},
    {"system_id": "ADLS", "system_name": "ADLS Gen2 file drops", "system_type": "FILE", "connector": "VOLUME_FILES",
     "naming_convention": "snake_case files, <feed>/batch=<id>/", "owner_team": "Data Platform Ingestion",
     "description": "CSV / Parquet files dropped by plant and pricing systems (a UC Volume stands in for abfss://).",
     "is_active": True},
]

DATASETS = [
    {"dataset_id": "SAP.VBAP", "system_id": "SAP", "business_name": "Sales order items", "domain": "Order-to-Cash",
     "criticality": "CRITICAL", "load_type": "INCREMENTAL", "batch_control_object": BATCH_CONTROL, "hash_buckets": 16,
     "sample_limit": 5, "max_attempts": 2, "owner_team": "SAP Integration",
     "description": "VBAP delta extraction → sales_order_item (latest version per line).", "is_active": True},
    {"dataset_id": "SFDC.ACCOUNT", "system_id": "SFDC", "business_name": "Customer accounts", "domain": "Customer",
     "criticality": "HIGH", "load_type": "FULL", "batch_control_object": BATCH_CONTROL, "hash_buckets": 8,
     "sample_limit": 5, "max_attempts": 2, "owner_team": "CRM Platform",
     "description": "Daily Account snapshot → customer_account (soft deletes excluded, ISO-2 countries).",
     "is_active": True},
    {"dataset_id": "ORACLE.AR_INVOICE", "system_id": "ORACLE", "business_name": "AR invoices", "domain": "Finance",
     "criticality": "CRITICAL", "load_type": "INCREMENTAL", "batch_control_object": BATCH_CONTROL, "hash_buckets": 8,
     "sample_limit": 5, "max_attempts": 2, "owner_team": "Finance Systems",
     "description": "RA_CUSTOMER_TRX_ALL CDC log → ar_invoice (CDC applied).", "is_active": True},
    {"dataset_id": "JDE.F4211", "system_id": "JDE", "business_name": "Instruments sales order lines",
     "domain": "Order-to-Cash", "criticality": "HIGH", "load_type": "INCREMENTAL", "batch_control_object": BATCH_CONTROL,
     "hash_buckets": 8, "sample_limit": 5, "max_attempts": 2, "owner_team": "Instruments ERP",
     "description": "F4211 by batch → jde_sales_order_line (Julian dates, implied decimals).", "is_active": True},
    {"dataset_id": "ADLS.INVENTORY_SNAPSHOT", "system_id": "ADLS", "business_name": "Plant inventory snapshot",
     "domain": "Supply Chain", "criticality": "MEDIUM", "load_type": "INCREMENTAL",
     "batch_control_object": BATCH_CONTROL, "hash_buckets": 8, "sample_limit": 5, "max_attempts": 2,
     "owner_team": "Plant Systems", "description": "Daily CSV drop → inventory_position (rejects quarantined, zero "
                                                    "stock excluded).", "is_active": True},
]


def _lo(ds: str, layer: str, name: str, **kw: Any) -> dict:
    base = {"dataset_id": ds, "layer": layer, "object_type": "TABLE", "object_name": name, "file_format": None,
            "file_options": None, "batch_column": None, "watermark_column": None, "watermark_transform": None,
            "cdc_op_column": None, "order_column": None, "row_filter": None, "technical_columns": "^_",
            "cluster_columns": None, "description": None}
    base.update(kw)
    return base


LAYER_OBJECTS = [
    _lo("SAP.VBAP", "SOURCE", "{catalog}.stryker_uc11_src_sap.vbap", watermark_column="AEDAT",
        description="SAP VBAP (current state); AEDAT is the extraction watermark."),
    _lo("SAP.VBAP", "LANDING", f"{LND}.sap_vbap", batch_column="_batch_id", order_column="AEDAT",
        cluster_columns="_batch_id", description="ODP delta records, one per extracted change."),
    _lo("SAP.VBAP", "BRONZE", "{catalog}.stryker_uc11_bronze.sap_vbap", batch_column="_batch_id", order_column="AEDAT",
        cluster_columns="_batch_id"),
    _lo("SAP.VBAP", "SILVER", "{catalog}.stryker_uc11_silver.sales_order_item", batch_column="_batch_id",
        order_column="changed_at", cluster_columns="_batch_id"),
    _lo("SFDC.ACCOUNT", "SOURCE", "{catalog}.stryker_uc11_src_sfdc.account", watermark_column="LastModifiedDate"),
    _lo("SFDC.ACCOUNT", "LANDING", f"{LND}.sfdc_account", batch_column="_batch_id", cluster_columns="_batch_id"),
    _lo("SFDC.ACCOUNT", "BRONZE", "{catalog}.stryker_uc11_bronze.sfdc_account", batch_column="_batch_id",
        cluster_columns="_batch_id"),
    _lo("SFDC.ACCOUNT", "SILVER", "{catalog}.stryker_uc11_silver.customer_account", batch_column="_batch_id",
        cluster_columns="_batch_id"),
    _lo("ORACLE.AR_INVOICE", "SOURCE", "{catalog}.stryker_uc11_src_oracle.ra_customer_trx_all",
        watermark_column="LAST_UPDATE_DATE"),
    _lo("ORACLE.AR_INVOICE", "LANDING", f"{LND}.oracle_ra_customer_trx_all", batch_column="_batch_id",
        cdc_op_column="OP_TYPE", order_column="OP_TS", cluster_columns="_batch_id",
        description="GoldenGate change log as text (OP_TYPE I/U/D, OP_TS commit time)."),
    _lo("ORACLE.AR_INVOICE", "BRONZE", "{catalog}.stryker_uc11_bronze.oracle_ra_customer_trx_all",
        batch_column="_batch_id", cdc_op_column="OP_TYPE", order_column="OP_TS", cluster_columns="_batch_id"),
    _lo("ORACLE.AR_INVOICE", "SILVER", "{catalog}.stryker_uc11_silver.ar_invoice", batch_column="_batch_id",
        order_column="last_update", cluster_columns="_batch_id"),
    _lo("JDE.F4211", "SOURCE", "{catalog}.stryker_uc11_src_jde.f4211", watermark_column="SDUPMJ",
        watermark_transform="JDE_JULIAN_TO_DATE", row_filter="SDKCOO = '00200'",
        description="Company 00200 (Instruments) only; SDUPMJ Julian update date is the watermark."),
    _lo("JDE.F4211", "LANDING", f"{LND}.jde_f4211", batch_column="_batch_id", cluster_columns="_batch_id"),
    _lo("JDE.F4211", "BRONZE", "{catalog}.stryker_uc11_bronze.jde_f4211", batch_column="_batch_id",
        cluster_columns="_batch_id"),
    _lo("JDE.F4211", "SILVER", "{catalog}.stryker_uc11_silver.jde_sales_order_line", batch_column="_batch_id",
        cluster_columns="_batch_id"),
    _lo("ADLS.INVENTORY_SNAPSHOT", "SOURCE",
        "/Volumes/{catalog}/stryker_uc11_src_adls/landing_zone/inventory_snapshot", object_type="FILES",
        file_format="csv", file_options=_j({"header": "true"}), batch_column="batch",
        description="CSV files under inventory_snapshot/batch=<id>/ (the folder is the batch)."),
    _lo("ADLS.INVENTORY_SNAPSHOT", "LANDING", f"{LND}.adls_inventory_snapshot", batch_column="_batch_id",
        cluster_columns="_batch_id"),
    _lo("ADLS.INVENTORY_SNAPSHOT", "BRONZE", "{catalog}.stryker_uc11_bronze.adls_inventory_snapshot",
        batch_column="_batch_id", cluster_columns="_batch_id"),
    _lo("ADLS.INVENTORY_SNAPSHOT", "SILVER", "{catalog}.stryker_uc11_silver.inventory_position",
        batch_column="_batch_id", cluster_columns="_batch_id"),
]


def _cm(ds: str, name: str, ordinal: int, ctype: str, src: tuple | None, land: tuple | None, brz: tuple | None,
        slv: tuple | None, pk: bool = False, bk: bool = False, nullable: bool = True, compare: bool = True,
        tol: float | None = None, desc: str | None = None) -> dict:
    row: dict[str, Any] = {"dataset_id": ds, "canonical_name": name, "ordinal": ordinal, "canonical_type": ctype,
                           "is_primary_key": pk, "is_business_key": bk, "nullable": nullable,
                           "compare_values": compare, "tolerance": tol, "description": desc}
    for prefix, t in (("src", src), ("landing", land), ("bronze", brz), ("silver", slv)):
        row[f"{prefix}_column"], row[f"{prefix}_type"], row[f"{prefix}_transform"] = (t + (None,) * 3)[:3] if t else (None, None, None)
    return row


S, D, T = "string", "date", "timestamp"
COLUMN_MAPS = [
    # SAP.VBAP — UPPER ABAP names → snake_case silver, leading zeros, DATS text dates
    _cm("SAP.VBAP", "mandt", 1, S, ("MANDT", S), ("MANDT", S), ("MANDT", S), None, compare=False,
        desc="SAP client — dropped in silver by design."),
    _cm("SAP.VBAP", "order_id", 2, S, ("VBELN", S), ("VBELN", S), ("VBELN", S), ("order_id", S), pk=True, bk=True,
        nullable=False, desc="Sales order number."),
    _cm("SAP.VBAP", "line_no", 3, "int", ("POSNR", S), ("POSNR", S), ("POSNR", S), ("line_no", "int"), pk=True,
        bk=True, nullable=False, desc="Order line."),
    _cm("SAP.VBAP", "material_id", 4, S, ("MATNR", S, "LTRIM_ZEROS"), ("MATNR", S, "LTRIM_ZEROS"),
        ("MATNR", S, "LTRIM_ZEROS"), ("material_id", S), nullable=False, desc="Material (leading zeros removed)."),
    _cm("SAP.VBAP", "description", 5, S, ("ARKTX", S), ("ARKTX", S), ("ARKTX", S), ("description", S)),
    _cm("SAP.VBAP", "quantity", 6, "decimal(13,3)", ("KWMENG", "decimal(13,3)"), ("KWMENG", S, "TO_DECIMAL_3"),
        ("KWMENG", "decimal(13,3)"), ("quantity", "decimal(13,3)"), nullable=False),
    _cm("SAP.VBAP", "uom", 7, S, ("VRKME", S, "UPPER_TRIM"), ("VRKME", S, "UPPER_TRIM"), ("VRKME", S, "UPPER_TRIM"),
        ("uom", S)),
    _cm("SAP.VBAP", "net_value", 8, "decimal(15,2)", ("NETWR", "decimal(15,2)"), ("NETWR", S, "TO_DECIMAL_2"),
        ("NETWR", "decimal(15,2)"), ("net_value", "decimal(15,2)"), nullable=False, tol=0.0),
    _cm("SAP.VBAP", "currency", 9, S, ("WAERK", S, "UPPER_TRIM"), ("WAERK", S, "UPPER_TRIM"),
        ("WAERK", S, "UPPER_TRIM"), ("currency", S), nullable=False),
    _cm("SAP.VBAP", "plant", 10, S, ("WERKS", S), ("WERKS", S), ("WERKS", S), ("plant", S)),
    _cm("SAP.VBAP", "created_date", 11, D, ("ERDAT", D), ("ERDAT", S, "TO_DATE_YYYYMMDD"), ("ERDAT", D),
        ("created_date", D)),
    _cm("SAP.VBAP", "changed_at", 12, T, ("AEDAT", T), ("AEDAT", S, "TO_TIMESTAMP"), ("AEDAT", T), ("changed_at", T)),
    # SFDC.ACCOUNT — PascalCase API names, free-text countries normalised to ISO-2
    _cm("SFDC.ACCOUNT", "account_id", 1, S, ("Id", S), ("Id", S), ("Id", S), ("account_id", S), pk=True,
        nullable=False, desc="Salesforce 18-char id."),
    _cm("SFDC.ACCOUNT", "account_name", 2, S, ("Name", S), ("Name", S), ("Name", S), ("account_name", S), bk=True,
        nullable=False),
    _cm("SFDC.ACCOUNT", "billing_country", 3, S, ("BillingCountry", S, "COUNTRY_ISO2"),
        ("BillingCountry", S, "COUNTRY_ISO2"), ("BillingCountry", S, "COUNTRY_ISO2"), ("billing_country", S), bk=True,
        desc="Free text in Salesforce, ISO-2 in silver (expected transformation)."),
    _cm("SFDC.ACCOUNT", "billing_city", 4, S, ("BillingCity", S), ("BillingCity", S), ("BillingCity", S),
        ("billing_city", S)),
    _cm("SFDC.ACCOUNT", "industry", 5, S, ("Industry", S), ("Industry", S), ("Industry", S), ("industry", S)),
    _cm("SFDC.ACCOUNT", "account_type", 6, S, ("Type", S), ("Type", S), ("Type", S), ("account_type", S)),
    _cm("SFDC.ACCOUNT", "annual_revenue", 7, "decimal(18,2)", ("AnnualRevenue", "decimal(18,2)"),
        ("AnnualRevenue", S, "TO_DECIMAL_2"), ("AnnualRevenue", "decimal(18,2)"), ("annual_revenue", "decimal(18,2)")),
    _cm("SFDC.ACCOUNT", "employees", 8, "int", ("NumberOfEmployees", "int"), ("NumberOfEmployees", S),
        ("NumberOfEmployees", "int"), ("employees", "int")),
    _cm("SFDC.ACCOUNT", "is_deleted", 9, "boolean", ("IsDeleted", "boolean"), ("IsDeleted", S, "BOOL_FLAG"),
        ("IsDeleted", "boolean"), None, compare=False, desc="Soft-delete flag — used by the expected FILTER, not in silver."),
    _cm("SFDC.ACCOUNT", "last_modified", 10, T, ("LastModifiedDate", T), ("LastModifiedDate", S, "TO_TIMESTAMP"),
        ("LastModifiedDate", T), ("last_modified", T)),
    # ORACLE.AR_INVOICE — CDC change log
    _cm("ORACLE.AR_INVOICE", "trx_id", 1, "bigint", ("CUSTOMER_TRX_ID", "bigint"), ("CUSTOMER_TRX_ID", S),
        ("CUSTOMER_TRX_ID", "bigint"), ("trx_id", "bigint"), pk=True, nullable=False),
    _cm("ORACLE.AR_INVOICE", "trx_number", 2, S, ("TRX_NUMBER", S), ("TRX_NUMBER", S), ("TRX_NUMBER", S),
        ("trx_number", S), bk=True, nullable=False),
    _cm("ORACLE.AR_INVOICE", "customer_id", 3, "bigint", ("BILL_TO_CUSTOMER_ID", "bigint"), ("BILL_TO_CUSTOMER_ID", S),
        ("BILL_TO_CUSTOMER_ID", "bigint"), ("customer_id", "bigint"), nullable=False),
    _cm("ORACLE.AR_INVOICE", "trx_date", 4, D, ("TRX_DATE", D), ("TRX_DATE", S, "TO_DATE"), ("TRX_DATE", D),
        ("trx_date", D)),
    _cm("ORACLE.AR_INVOICE", "currency", 5, S, ("INVOICE_CURRENCY_CODE", S), ("INVOICE_CURRENCY_CODE", S),
        ("INVOICE_CURRENCY_CODE", S), ("currency", S)),
    _cm("ORACLE.AR_INVOICE", "amount_due", 6, "decimal(18,2)", ("AMOUNT_DUE_ORIGINAL", "decimal(18,2)"),
        ("AMOUNT_DUE_ORIGINAL", S, "TO_DECIMAL_2"), ("AMOUNT_DUE_ORIGINAL", "decimal(18,2)", "TO_DECIMAL_2"),
        ("amount_due", "decimal(18,2)"), nullable=False),
    _cm("ORACLE.AR_INVOICE", "amount_remaining", 7, "decimal(18,2)", ("AMOUNT_DUE_REMAINING", "decimal(18,2)"),
        ("AMOUNT_DUE_REMAINING", S, "TO_DECIMAL_2"), ("AMOUNT_DUE_REMAINING", "decimal(18,2)"),
        ("amount_remaining", "decimal(18,2)")),
    _cm("ORACLE.AR_INVOICE", "status", 8, S, ("STATUS", S), ("STATUS", S), ("STATUS", S), ("status", S)),
    _cm("ORACLE.AR_INVOICE", "org_id", 9, "int", ("ORG_ID", "int"), ("ORG_ID", S), ("ORG_ID", "int"), ("org_id", "int")),
    _cm("ORACLE.AR_INVOICE", "last_update", 10, T, ("LAST_UPDATE_DATE", T), ("LAST_UPDATE_DATE", S, "TO_TIMESTAMP"),
        ("LAST_UPDATE_DATE", T), ("last_update", T)),
    # JDE.F4211 — Julian dates, implied decimals, fixed-width fields
    _cm("JDE.F4211", "company", 1, S, ("SDKCOO", S), ("SDKCOO", S), ("SDKCOO", S), ("company", S), pk=True,
        nullable=False),
    _cm("JDE.F4211", "order_number", 2, "bigint", ("SDDOCO", "bigint"), ("SDDOCO", S), ("SDDOCO", "bigint"),
        ("order_number", "bigint"), pk=True, bk=True, nullable=False),
    _cm("JDE.F4211", "order_type", 3, S, ("SDDCTO", S), ("SDDCTO", S), ("SDDCTO", S), ("order_type", S), pk=True,
        nullable=False),
    _cm("JDE.F4211", "line_number", 4, "decimal(7,3)", ("SDLNID", "bigint", "JDE_LINE_NUMBER"),
        ("SDLNID", S, "JDE_LINE_NUMBER"), ("SDLNID", "bigint", "JDE_LINE_NUMBER"), ("line_number", "decimal(7,3)"),
        pk=True, bk=True, nullable=False),
    _cm("JDE.F4211", "item_number", 5, S, ("SDLITM", S, "TRIM"), ("SDLITM", S, "TRIM"), ("SDLITM", S, "TRIM"),
        ("item_number", S), nullable=False),
    _cm("JDE.F4211", "branch_plant", 6, S, ("SDMCU", S, "TRIM"), ("SDMCU", S, "TRIM"), ("SDMCU", S, "TRIM"),
        ("branch_plant", S)),
    _cm("JDE.F4211", "quantity", 7, "bigint", ("SDUORG", "bigint"), ("SDUORG", S), ("SDUORG", "bigint"),
        ("quantity", "bigint")),
    _cm("JDE.F4211", "extended_amount", 8, "decimal(15,2)", ("SDAEXP", "bigint", "IMPLIED_DECIMAL_2"),
        ("SDAEXP", S, "IMPLIED_DECIMAL_2"), ("SDAEXP", "bigint", "IMPLIED_DECIMAL_2"),
        ("extended_amount", "decimal(15,2)"), nullable=False, desc="Implied 2 decimals in JDE."),
    _cm("JDE.F4211", "currency", 9, S, ("SDCRCD", S), ("SDCRCD", S), ("SDCRCD", S), ("currency", S)),
    _cm("JDE.F4211", "order_date", 10, D, ("SDTRDJ", "int", "JDE_JULIAN_TO_DATE"), ("SDTRDJ", S, "JDE_JULIAN_TO_DATE"),
        ("SDTRDJ", "int", "JDE_JULIAN_TO_DATE"), ("order_date", D), desc="JDE Julian CYYDDD → DATE."),
    _cm("JDE.F4211", "updated_date", 11, D, ("SDUPMJ", "int", "JDE_JULIAN_TO_DATE"),
        ("SDUPMJ", S, "JDE_JULIAN_TO_DATE"), ("SDUPMJ", "int", "JDE_JULIAN_TO_DATE"), ("updated_date", D)),
    _cm("JDE.F4211", "time_of_day", 12, "int", ("SDTDAY", "int"), ("SDTDAY", S), None, None, compare=False,
        desc="Time of day — expected in landing, dropped from bronze on."),
    # ADLS.INVENTORY_SNAPSHOT — CSV text → typed
    _cm("ADLS.INVENTORY_SNAPSHOT", "plant", 1, S, ("plant_code", S, "UPPER_TRIM"), ("plant_code", S, "UPPER_TRIM"),
        ("plant_code", S, "UPPER_TRIM"), ("plant", S), pk=True, nullable=False),
    _cm("ADLS.INVENTORY_SNAPSHOT", "sku", 2, S, ("sku", S, "UPPER_TRIM"), ("sku", S, "UPPER_TRIM"),
        ("sku", S, "UPPER_TRIM"), ("sku", S), pk=True, nullable=False),
    _cm("ADLS.INVENTORY_SNAPSHOT", "lot_number", 3, S, ("lot_number", S), ("lot_number", S), ("lot_number", S),
        ("lot_number", S), pk=True, nullable=False),
    _cm("ADLS.INVENTORY_SNAPSHOT", "on_hand_qty", 4, "int", ("on_hand_qty", S), ("on_hand_qty", S),
        ("on_hand_qty", "int"), ("on_hand_qty", "int"), nullable=False),
    _cm("ADLS.INVENTORY_SNAPSHOT", "uom", 5, S, ("uom", S), ("uom", S), ("uom", S), ("uom", S)),
    _cm("ADLS.INVENTORY_SNAPSHOT", "snapshot_date", 6, D, ("snapshot_date", S, "TO_DATE"),
        ("snapshot_date", S, "TO_DATE"), ("snapshot_date", D), ("snapshot_date", D), pk=True, nullable=False),
]


def _r(rule_id: str, ds: str, pair: str, check: str, sev: str, warn: float | None = 0, fail: float | None = 0,
       unit: str = "ABS", params: dict | None = None, desc: str = "") -> dict:
    return {"rule_id": rule_id, "dataset_id": ds, "layer_pair": pair, "check_type": check, "severity": sev,
            "warn_threshold": warn, "fail_threshold": fail, "threshold_unit": unit,
            "params": _j(params) if params else None, "is_active": True, "description": desc}


RULES = [
    _r("R-SL-COUNT", "*", "SRC_LND", "ROW_COUNT", "CRITICAL", desc="Every extracted record must land."),
    _r("R-SL-SCHEMA", "*", "SRC_LND", "SCHEMA", "HIGH", None, None,
       params={"severity_map": {"CASE_ONLY": "WARNING", "ADDITIONAL": "WARNING", "MISSING_REQUIRED": "FAIL",
                                "MISSING_OPTIONAL": "WARNING"}}, desc="Source schema evolution and landing structure."),
    _r("R-SL-TYPE", "*", "SRC_LND", "DATA_TYPE", "HIGH", None, None, desc="Source types still match the contract."),
    _r("R-SL-KEYS", "*", "SRC_LND", "KEY_RECON", "CRITICAL", desc="No missing or additional records in landing."),
    _r("R-LB-COUNT", "*", "LND_BRZ", "ROW_COUNT", "HIGH", desc="Bronze appends every landed record."),
    _r("R-LB-SCHEMA", "*", "LND_BRZ", "SCHEMA", "HIGH", None, None),
    _r("R-LB-TYPE", "*", "LND_BRZ", "DATA_TYPE", "HIGH", None, None,
       params={"severity_map": {"WIDENING": "WARNING", "INCOMPATIBLE": "FAIL"}},
       desc="Bronze typing matches the mapping (no float money, no truncation)."),
    _r("R-LB-KEYS", "*", "LND_BRZ", "KEY_RECON", "HIGH"),
    _r("R-LB-NULLS", "*", "LND_BRZ", "NULL_PROFILE", "MEDIUM", desc="Typing must not turn values into NULL."),
    _r("R-BS-COUNT", "*", "BRZ_SLV", "ROW_COUNT", "HIGH", desc="Silver = bronze after expected rules."),
    _r("R-BS-SCHEMA", "*", "BRZ_SLV", "SCHEMA", "MEDIUM", None, None),
    _r("R-BS-TYPE", "*", "BRZ_SLV", "DATA_TYPE", "MEDIUM", None, None),
    _r("R-BS-KEYS", "*", "BRZ_SLV", "KEY_RECON", "HIGH"),
    _r("R-BS-NULLS", "*", "BRZ_SLV", "NULL_PROFILE", "HIGH", desc="Conformance (lookups, casts) must not lose values."),
    _r("R-SS-COUNT", "*", "SRC_SLV", "ROW_COUNT", "CRITICAL", desc="End-to-end completeness."),
    _r("R-SS-KEYS", "*", "SRC_SLV", "KEY_RECON", "CRITICAL", desc="End-to-end key reconciliation."),
    _r("R-SS-HASH", "*", "SRC_SLV", "HASH_RECON", "HIGH", desc="Bucketed SHA-256 reconciliation."),
    _r("R-SS-VALUES", "*", "SRC_SLV", "COLUMN_VALUE", "HIGH", params={"use_hash_prefilter": True},
       desc="Column-level values inside the hash buckets that differ."),
    _r("R-DQ-NOTNULL", "*", "SLV_DQ", "NULL_CHECK", "HIGH", desc="Mandatory silver columns populated."),
    _r("R-DQ-EXACT", "*", "SLV_DQ", "DUPLICATE_EXACT", "HIGH", desc="No exact duplicate rows in silver."),
    _r("R-DQ-PK", "*", "SLV_DQ", "DUPLICATE_KEY", "HIGH", params={"key_type": "PRIMARY"},
       desc="Primary key unique in silver."),
    _r("R-DQ-BK", "*", "SLV_DQ", "DUPLICATE_KEY", "MEDIUM", 0, 5, params={"key_type": "BUSINESS"},
       desc="Business-key duplicates (MDM) — warn, fail above 5 surplus rows."),
    _r("R-SFDC-LB-COUNT", "SFDC.ACCOUNT", "LND_BRZ", "ROW_COUNT", "HIGH", 0, 1, unit="PCT",
       desc="Snapshot volumes: tolerate up to 1% before failing."),
    _r("R-SAP-SS-HASH", "SAP.VBAP", "SRC_SLV", "HASH_RECON", "HIGH", params={"buckets": 16},
       desc="SAP order lines use 16 hash buckets."),
    _r("R-ADLS-SS-VALUES", "ADLS.INVENTORY_SNAPSHOT", "SRC_SLV", "COLUMN_VALUE", "LOW", 0, 5,
       params={"use_hash_prefilter": True}, desc="Inventory attributes: warn on any mismatch, fail above 5 rows."),
    _r("R-ADLS-SS-HASH", "ADLS.INVENTORY_SNAPSHOT", "SRC_SLV", "HASH_RECON", "LOW", 0, 5,
       desc="Inventory row hashes: warn on any difference, fail above 5 rows."),
]


def _e(eid: str, ds: str, pair: str, kind: str, side: str, params: dict, desc: str) -> dict:
    return {"expected_id": eid, "dataset_id": ds, "layer_pair": pair, "kind": kind, "side": side,
            "params": _j(params), "is_active": True, "description": desc}


EXPECTED_RULES = [
    _e("E-SAP-LOG", "SAP.VBAP", "SRC_LND", "DEDUPE", "RIGHT", {"order_by": "_ord"},
       "Landing is an append-only change log — compare the latest extracted version of each line."),
    _e("E-SAP-LATEST", "SAP.VBAP", "BRZ_SLV", "DEDUPE", "LEFT", {"order_by": "_ord"},
       "Silver keeps only the latest version of each order line."),
    _e("E-SFDC-DEL", "SFDC.ACCOUNT", "BRZ_SLV", "FILTER", "LEFT", {"predicate": "is_deleted = true"},
       "Soft-deleted Salesforce accounts (IsDeleted) are excluded from silver."),
    _e("E-ORA-CDC-L", "ORACLE.AR_INVOICE", "SRC_LND", "CDC_DELETE", "RIGHT", {"delete_values": ["D"]},
       "Landing CDC log: keys whose last operation is a delete no longer exist in Oracle."),
    _e("E-ORA-LOG-L", "ORACLE.AR_INVOICE", "SRC_LND", "DEDUPE", "RIGHT", {"order_by": "_ord"},
       "Landing CDC log: compare the latest change per invoice."),
    _e("E-ORA-CDC", "ORACLE.AR_INVOICE", "BRZ_SLV", "CDC_DELETE", "LEFT", {"delete_values": ["D"]},
       "Silver applies CDC deletes."),
    _e("E-ORA-LATEST", "ORACLE.AR_INVOICE", "BRZ_SLV", "DEDUPE", "LEFT", {"order_by": "_ord"},
       "Silver keeps the latest change per invoice."),
    _e("E-ADLS-REJ", "ADLS.INVENTORY_SNAPSHOT", "SRC_LND", "REJECTS", "LEFT",
       {"object": "{catalog}.stryker_uc11_landing.adls_inventory_snapshot_rejects", "batch_column": "_batch_id",
        "layer": "LANDING", "max_reject_pct": 5},
       "Unparseable CSV rows are quarantined with a reason; above 5% the run warns."),
    _e("E-ADLS-ZERO", "ADLS.INVENTORY_SNAPSHOT", "BRZ_SLV", "FILTER", "LEFT", {"predicate": "on_hand_qty = 0"},
       "Zero-stock rows are not inventory positions and are filtered out of silver."),
]

ROWS = {"source_system": SOURCE_SYSTEMS, "dataset": DATASETS, "layer_object": LAYER_OBJECTS,
        "column_map": COLUMN_MAPS, "rule": RULES, "expected_rule": EXPECTED_RULES}


def seed_rows(catalog: str) -> dict[str, list[dict]]:
    """The sample configuration with ``{catalog}`` resolved."""
    def sub(v: Any) -> Any:
        return v.replace("{catalog}", catalog) if isinstance(v, str) else v
    return {k: [{c: sub(v) for c, v in r.items()} for r in rows] for k, rows in ROWS.items()}


def price_list_onboarding(catalog: str) -> dict[str, Any]:
    """The onboarding request used to prove zero-code onboarding of ADLS.PRICE_LIST (Parquet files). The app's
    onboarding wizard discovers the same columns from the four objects; this is the request body it submits."""
    root = f"/Volumes/{catalog}/stryker_uc11_src_adls/landing_zone/price_list"
    return {
        "dataset_id": "ADLS.PRICE_LIST", "system_id": "ADLS", "business_name": "List prices", "domain": "Pricing",
        "criticality": "HIGH", "load_type": "FULL", "batch_control_object": f"{catalog}.stryker_uc11_landing.batch_control",
        "owner_team": "Commercial Pricing",
        "objects": {
            "SOURCE": {"object_type": "FILES", "object_name": root, "file_format": "parquet", "batch_column": "batch"},
            "LANDING": {"object_type": "TABLE", "object_name": f"{catalog}.stryker_uc11_landing.adls_price_list",
                        "batch_column": "_batch_id"},
            "BRONZE": {"object_type": "TABLE", "object_name": f"{catalog}.stryker_uc11_bronze.adls_price_list",
                       "batch_column": "_batch_id"},
            "SILVER": {"object_type": "TABLE", "object_name": f"{catalog}.stryker_uc11_silver.price_list",
                       "batch_column": "_batch_id"},
        },
        "primary_key": ["price_list_id", "sku", "customer_tier"],
    }
