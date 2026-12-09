"""Deterministic simulated Stryker data estate: SAP · Salesforce · Oracle EBS · JD Edwards · ADLS files, travelling
Source → Landing/Raw → Bronze → Silver, with deliberate, labelled discrepancies (``PLANTED``) and legitimate
differences (filters, dedupe, CDC deletes, rejects, incremental windows) the framework must classify as EXPECTED.

Pure Python (no Spark): ``build(scenario, catalog)`` returns table/file specs with rows; ``estate/build_estate.py``
writes them to Unity Catalog. Every table has ≤ 100 rows. Scenarios:
  day1  initial load, batch B20261208_0600 (the first reconciliation runs a FULL comparison)
  day2  day1 + incremental batch B20261209_0600 (new/changed rows, a CDC delete, a source schema change, fixed
        landing column casing) — exercises incremental windows, in-flight changes and schema evolution
Nothing here is real customer data: names are public healthcare institutions / product families used as realistic
labels; ids, quantities and amounts are synthetic.
"""
from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

B1, B2 = "B20261208_0600", "B20261209_0600"
B1_CUT = dt.datetime(2026, 12, 8, 5, 0, 0)
B2_CUT = dt.datetime(2026, 12, 9, 5, 0, 0)
INGEST = {B1: dt.datetime(2026, 12, 8, 6, 0, 0), B2: dt.datetime(2026, 12, 9, 6, 0, 0)}
SCHEMAS = {
    "src_sap": ("stryker_uc11_src_sap", "Simulated SAP ECC 6.0 source system (sales order items, VBAP). In production "
                "this is the ERP itself, read through ODP/SLT extraction; here it is a UC schema."),
    "src_sfdc": ("stryker_uc11_src_sfdc", "Simulated Salesforce Sales Cloud source (Account object)."),
    "src_oracle": ("stryker_uc11_src_oracle", "Simulated Oracle E-Business Suite source (AR RA_CUSTOMER_TRX_ALL)."),
    "src_jde": ("stryker_uc11_src_jde", "Simulated JD Edwards EnterpriseOne source (F4211 sales order detail)."),
    "src_adls": ("stryker_uc11_src_adls", "Simulated ADLS Gen2 file drop zone — a UC Volume holding CSV/Parquet files "
                 "(the cloud-agnostic stand-in for an abfss:// container)."),
    "landing": ("stryker_uc11_landing", "Landing / Raw layer: source records as delivered (strings), one row per "
                "extracted record or change event, tagged with _batch_id and _ingest_ts; plus the batch control log "
                "and reject tables."),
    "bronze": ("stryker_uc11_bronze", "Bronze layer: typed, append-only history of every landed batch."),
    "silver": ("stryker_uc11_silver", "Silver layer: cleansed, conformed, deduplicated current-state business tables."),
}
VOLUME = ("stryker_uc11_src_adls", "landing_zone")


@dataclass
class TableSpec:
    key: str                          # schema key in SCHEMAS
    name: str
    comment: str
    columns: list[tuple[str, str, str]]
    rows: list[dict[str, Any]]
    cluster_by: list[str] = field(default_factory=list)

    def fq(self, catalog: str) -> str:
        return f"{catalog}.{SCHEMAS[self.key][0]}.{self.name}"


@dataclass
class FileSpec:
    relpath: str                      # under /Volumes/<catalog>/<schema>/<volume>/
    fmt: str                          # csv | parquet
    columns: list[tuple[str, str, str]]
    rows: list[dict[str, Any]]


@dataclass
class Estate:
    scenario: str
    tables: list[TableSpec]
    files: list[FileSpec]
    planted: list[dict[str, Any]]


def _d(x: float | str) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _julian(d: dt.date) -> int:
    return (d.year - 1900) * 1000 + d.timetuple().tm_yday


def _iso(t: dt.datetime | dt.date | None) -> str | None:
    if t is None:
        return None
    return t.isoformat(sep=" ") if isinstance(t, dt.datetime) else t.isoformat()


LAND_TECH = [("_batch_id", "string", "Ingestion batch id (batch control log)."),
             ("_ingest_ts", "timestamp", "When the record landed.")]
BRZ_TECH = [("_batch_id", "string", "Ingestion batch id the record arrived with."),
            ("_ingest_ts", "timestamp", "When the record was appended to bronze.")]
SLV_TECH = [("_batch_id", "string", "Batch that last inserted/updated the record."),
            ("_updated_ts", "timestamp", "When silver last changed the record.")]

# ====================================================================================================================
# SAP — VBAP sales order items (INCREMENTAL by AEDAT watermark)
# ====================================================================================================================
MATERIALS = [
    ("7000123", "Triathlon Total Knee Femoral Component Sz 5", 2450.00),
    ("7000124", "Triathlon Tibial Baseplate Sz 4", 1890.00),
    ("7000310", "Mako Total Knee 2.0 Cutting Guide Kit", 5400.00),
    ("7000455", "Trident II Tritanium Acetabular Shell 54mm", 2100.00),
    ("7000456", "Accolade II Femoral Hip Stem Sz 6", 2750.00),
    ("7000512", "Gamma4 Hip Fracture Nail 11x180mm", 1320.00),
    ("7000618", "T2 Alpha Tibial Nail 10x345mm", 1150.00),
    ("7000720", "System 8 Sagittal Saw Handpiece", 8900.00),
    ("7000731", "Sonopet iQ Ultrasonic Aspirator Tip", 640.00),
    ("7000845", "Neptune 3 Waste Management Manifold 4-port", 85.00),
    ("7000902", "Simplex P Bone Cement 40g", 95.00),
    ("7001010", "LIFEPAK 15 Monitor/Defibrillator", 32500.00),
    ("7001122", "ProCuity Bed Series ZMX", 18900.00),
    ("7001230", "1688 AIM 4K Camera Head", 21500.00),
    ("7001344", "Steri-Shield 8 Toga with Peel-Away Shield", 42.00),
    ("7001450", "Tritanium PL Posterior Lumbar Cage 10mm", 3150.00),
]
PLANTS = [("US11", "USD", 1.0), ("US20", "USD", 1.0), ("US31", "USD", 1.0), ("IE10", "EUR", 0.93),
          ("DE10", "EUR", 0.93), ("CH10", "CHF", 0.88)]
SAP_MISSING = {("0000710007", "000020"), ("0000710013", "000010")}
SAP_ROUNDED = {("0000710004", "000010"), ("0000710016", "000020")}
SAP_CHANGED_B2 = [("0000710002", "000010"), ("0000710005", "000020"), ("0000710010", "000010"),
                  ("0000710018", "000020")]
SAP_INFLIGHT_D1 = ("0000710019", "000010")          # changed 05:45 on day 1 → in flight for B1, extracted in B2
SAP_INFLIGHT_D2 = [("0000710003", "000020"), ("0000710011", "000010")]   # changed after the B2 cut-off


def _sap(rng: random.Random, day2: bool) -> list[TableSpec]:
    lines: dict[tuple[str, str], dict] = {}
    for o in range(1, 21):
        vbeln = f"{710000 + o:010d}"
        plant, cur, fx = PLANTS[(o - 1) % len(PLANTS)]
        erdat = dt.date(2026, 11, 20) + dt.timedelta(days=(o * 17) % 18)
        for posnr in ("000010", "000020"):
            mat, desc, price = MATERIALS[rng.randrange(len(MATERIALS))]
            qty = Decimal(rng.choice([1, 2, 3, 4, 5, 6, 8, 10, 12, 24]))
            disc = Decimal(str(rng.choice([0.85, 0.875, 0.9, 0.925, 0.95, 0.97])))
            netwr = _d(Decimal(str(price)) * qty * disc * Decimal(str(fx)) + Decimal(rng.randrange(1, 99)) / 100)
            aedat = dt.datetime.combine(erdat, dt.time(8, 0)) + dt.timedelta(hours=rng.randrange(1, 40))
            aedat = min(aedat, dt.datetime(2026, 12, 8, 3, 30))
            lines[(vbeln, posnr)] = {"MANDT": "100", "VBELN": vbeln, "POSNR": posnr, "MATNR": f"{int(mat):018d}",
                                     "ARKTX": desc, "KWMENG": qty.quantize(Decimal("0.001")), "VRKME": "EA",
                                     "NETWR": netwr, "WAERK": cur, "WERKS": plant, "ERDAT": erdat, "AEDAT": aedat,
                                     "_ver": B1}
    # B1 extraction (cut-off 05:00) — PLANTED: two lines were never extracted
    landed_b1 = {key: dict(v) for key, v in lines.items() if key not in SAP_MISSING}
    # day-1 in-flight change (after the B1 cut-off, before the B2 cut-off): landing B1 holds the old version
    k = SAP_INFLIGHT_D1
    lines[k] = {**lines[k], "KWMENG": lines[k]["KWMENG"] + 2, "NETWR": _d(lines[k]["NETWR"] * Decimal("1.4")),
                "AEDAT": dt.datetime(2026, 12, 8, 5, 45), "_ver": B2}
    b2_rows: dict[tuple[str, str], dict] = {}
    if day2:
        for i, key in enumerate(SAP_CHANGED_B2):
            v = lines[key]
            lines[key] = {**v, "KWMENG": v["KWMENG"] + 1,
                          "NETWR": _d(v["NETWR"] * (v["KWMENG"] + 1) / v["KWMENG"]),
                          "AEDAT": dt.datetime(2026, 12, 8, 14, 0) + dt.timedelta(minutes=17 * i), "_ver": B2}
        for o in range(21, 24):
            vbeln = f"{710000 + o:010d}"
            plant, cur, fx = PLANTS[o % len(PLANTS)]
            for j, posnr in enumerate(("000010", "000020")):
                mat, desc, price = MATERIALS[(o * 3 + j) % len(MATERIALS)]
                qty = Decimal(2 + j)
                lines[(vbeln, posnr)] = {"MANDT": "100", "VBELN": vbeln, "POSNR": posnr, "MATNR": f"{int(mat):018d}",
                                         "ARKTX": desc, "KWMENG": qty.quantize(Decimal("0.001")), "VRKME": "EA",
                                         "NETWR": _d(Decimal(str(price)) * qty * Decimal("0.9") * Decimal(str(fx))),
                                         "WAERK": cur, "WERKS": plant, "ERDAT": dt.date(2026, 12, 8),
                                         "AEDAT": dt.datetime(2026, 12, 8, 10, 0) + dt.timedelta(minutes=23 * (o + j)),
                                         "_ver": B2, "ZZUDI_DI": f"(01)0761332{7100000 + o * 10 + j:07d}"}
        b2_rows = {key: dict(v) for key, v in lines.items() if v["_ver"] == B2}
        for i, key in enumerate(SAP_INFLIGHT_D2):      # changed after the B2 cut-off: not yet extracted anywhere
            v = lines[key]
            lines[key] = {**v, "KWMENG": v["KWMENG"] + 5, "NETWR": _d(v["NETWR"] * Decimal("1.8")),
                          "AEDAT": dt.datetime(2026, 12, 9, 7, 30) + dt.timedelta(minutes=9 * i), "_ver": "LATE"}
    src_cols = [("MANDT", "string", "SAP client."), ("VBELN", "string", "Sales document number (10, leading zeros)."),
                ("POSNR", "string", "Sales document item (6, leading zeros)."),
                ("MATNR", "string", "Material number (18, leading zeros)."), ("ARKTX", "string", "Item short text."),
                ("KWMENG", "decimal(13,3)", "Cumulative order quantity in sales units."),
                ("VRKME", "string", "Sales unit."), ("NETWR", "decimal(15,2)", "Net value in document currency."),
                ("WAERK", "string", "Document currency."), ("WERKS", "string", "Delivering plant."),
                ("ERDAT", "date", "Created on."), ("AEDAT", "timestamp", "Last changed on (extraction watermark).")]
    if day2:
        src_cols.append(("ZZUDI_DI", "string", "Customer field added in the 2026-12-09 transport: GS1 UDI device "
                                               "identifier (schema evolution, not yet mapped downstream)."))
    src_rows = [{c: v.get(c) for c, _, _ in src_cols} for v in sorted(lines.values(), key=lambda r: (r["VBELN"], r["POSNR"]))]

    def to_landing(v: dict, batch: str) -> dict:
        return {"MANDT": v["MANDT"], "VBELN": v["VBELN"], "POSNR": v["POSNR"], "MATNR": v["MATNR"], "ARKTX": v["ARKTX"],
                "KWMENG": f"{v['KWMENG']:.3f}", "VRKME": v["VRKME"], "NETWR": f"{v['NETWR']:.2f}", "WAERK": v["WAERK"],
                "WERKS": v["WERKS"], "ERDAT": v["ERDAT"].strftime("%Y%m%d"), "AEDAT": _iso(v["AEDAT"]),
                "_batch_id": batch, "_ingest_ts": INGEST[batch]}
    land = [to_landing(v, B1) for _, v in sorted(landed_b1.items())]
    land += [to_landing(v, B2) for _, v in sorted(b2_rows.items())]
    land_cols = [(c, "string", f"{d} (as delivered, text)") for c, _, d in src_cols if c != "ZZUDI_DI"] + LAND_TECH
    brz = [{**{c: v[c] for c in ("MANDT", "VBELN", "POSNR", "MATNR", "ARKTX", "VRKME", "WAERK", "WERKS")},
            "KWMENG": Decimal(v["KWMENG"]), "NETWR": Decimal(v["NETWR"]),
            "ERDAT": dt.datetime.strptime(v["ERDAT"], "%Y%m%d").date(),
            "AEDAT": dt.datetime.fromisoformat(v["AEDAT"]), "_batch_id": v["_batch_id"], "_ingest_ts": v["_ingest_ts"]}
           for v in land]
    brz_cols = [(c, t, d) for c, t, d in src_cols if c != "ZZUDI_DI"] + BRZ_TECH
    latest: dict[tuple[str, str], dict] = {}
    for v in sorted(brz, key=lambda r: r["AEDAT"]):
        latest[(v["VBELN"], v["POSNR"])] = v
    slv = []
    for key, v in sorted(latest.items()):
        net = v["NETWR"]
        if key in SAP_ROUNDED:                       # PLANTED: unexpected transformation (rounded to whole units)
            net = net.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
        slv.append({"order_id": v["VBELN"], "line_no": int(v["POSNR"]), "material_id": v["MATNR"].lstrip("0"),
                    "description": v["ARKTX"], "quantity": v["KWMENG"], "uom": v["VRKME"], "net_value": net,
                    "currency": v["WAERK"], "plant": v["WERKS"], "created_date": v["ERDAT"], "changed_at": v["AEDAT"],
                    "_batch_id": v["_batch_id"], "_updated_ts": v["_ingest_ts"] + dt.timedelta(minutes=20)})
    slv_cols = [("order_id", "string", "Sales order (VBELN)."), ("line_no", "int", "Order line (POSNR as integer)."),
                ("material_id", "string", "Material without leading zeros."), ("description", "string", "Item text."),
                ("quantity", "decimal(13,3)", "Ordered quantity."), ("uom", "string", "Sales unit."),
                ("net_value", "decimal(15,2)", "Net value in document currency."), ("currency", "string", "Currency."),
                ("plant", "string", "Delivering plant."), ("created_date", "date", "Order line created on."),
                ("changed_at", "timestamp", "Last change in SAP.")] + SLV_TECH
    return [
        TableSpec("src_sap", "vbap", "SAP ECC VBAP — sales document item data (simulated source, current state).",
                  src_cols, src_rows),
        TableSpec("landing", "sap_vbap", "Landing: SAP VBAP delta extraction (ODP 2LIS_11_VAITM), text columns, one "
                  "row per extracted change.", land_cols, land, ["_batch_id"]),
        TableSpec("bronze", "sap_vbap", "Bronze: typed append-only history of SAP VBAP extractions.", brz_cols, brz,
                  ["_batch_id"]),
        TableSpec("silver", "sales_order_item", "Silver: conformed sales order items (latest version per line).",
                  slv_cols, slv, ["_batch_id"]),
    ]


# ====================================================================================================================
# Salesforce — Account (FULL snapshot each day)
# ====================================================================================================================
ACCOUNTS = [
    ("Mayo Clinic", "United States", "Rochester", "Hospital & Health Care", "Customer - Direct", 17900000000, 76000),
    ("Cleveland Clinic", "United States", "Cleveland", "Hospital & Health Care", "Customer - Direct", 14000000000, 81000),
    ("HCA Healthcare", "USA", "Nashville", "Hospital & Health Care", "Customer - Direct", 65000000000, 309000),
    ("Johns Hopkins Hospital", "United States", "Baltimore", "Hospital & Health Care", "Customer - Direct", 6100000000, 42000),
    ("Mass General Brigham", "United States", "Boston", "Hospital & Health Care", "Customer - Direct", 18000000000, 82000),
    ("Hospital for Special Surgery", "United States", "New York", "Hospital & Health Care", "Customer - Direct", 2100000000, 6000),
    ("Kaiser Permanente", "United States", "Oakland", "Hospital & Health Care", "Customer - Direct", 100000000000, 236000),
    ("Ascension Health", "United States", "St. Louis", "Hospital & Health Care", "Customer - Direct", 28000000000, 131000),
    ("AdventHealth", "USA", "Altamonte Springs", "Hospital & Health Care", "Customer - Direct", 17000000000, 93000),
    ("Intermountain Health", "United States", "Salt Lake City", "Hospital & Health Care", "Customer - Direct", 15000000000, 68000),
    ("Vizient Inc", "United States", "Irving", "Group Purchasing", "GPO", 1600000000, 4000),
    ("Premier Inc", "United States", "Charlotte", "Group Purchasing", "GPO", 1300000000, 2800),
    ("Owens & Minor", "United States", "Mechanicsville", "Medical Distribution", "Distributor", 10700000000, 20000),
    ("Henry Schein Medical", "United States", "Melville", "Medical Distribution", "Distributor", 12600000000, 25000),
    ("NHS Supply Chain", "United Kingdom", "Alfreton", "Government", "GPO", 6000000000, 3000),
    ("Guy's and St Thomas' NHS Trust", "United Kingdom", "London", "Hospital & Health Care", "Customer - Direct", 2800000000, 22000),
    ("Charité Universitätsmedizin Berlin", "Germany", "Berlin", "Hospital & Health Care", "Customer - Direct", 2400000000, 21000),
    ("Helios Kliniken", "Germany", "Berlin", "Hospital & Health Care", "Customer - Direct", 7300000000, 76000),
    ("Universitätsklinikum Freiburg", "Deutschland", "Freiburg", "Hospital & Health Care", "Customer - Direct", 1200000000, 15000),
    ("St. Vincent's University Hospital", "Ireland", "Dublin", "Hospital & Health Care", "Customer - Direct", 500000000, 4000),
    ("Mater Misericordiae University Hospital", "Ireland", "Dublin", "Hospital & Health Care", "Customer - Direct", 450000000, 3600),
    ("Tokyo Medical University Hospital", "Japan", "Tokyo", "Hospital & Health Care", "Customer - Direct", 700000000, 3000),
    ("Apollo Hospitals", "India", "Chennai", "Hospital & Health Care", "Customer - Direct", 2300000000, 100000),
    ("Ramsay Health Care", "Australia", "Sydney", "Hospital & Health Care", "Customer - Direct", 9800000000, 86000),
    ("Royal Melbourne Hospital", "Australia", "Melbourne", "Hospital & Health Care", "Customer - Direct", 1500000000, 10000),
    ("Hôpital Européen Georges-Pompidou", "France", "Paris", "Hospital & Health Care", "Customer - Direct", 800000000, 4500),
    ("Toronto General Hospital", "Canada", "Toronto", "Hospital & Health Care", "Customer - Direct", 2600000000, 17000),
    ("Amsterdam UMC", "Netherlands", "Amsterdam", "Hospital & Health Care", "Customer - Direct", 2200000000, 16000),
    ("Universitätsspital Zürich", "Switzerland", "Zürich", "Hospital & Health Care", "Customer - Direct", 1700000000, 9000),
    ("Banner Health", "United States", "Phoenix", "Hospital & Health Care", "Customer - Direct", 13000000000, 52000),
]
SFDC_BK_DUPES = [("Cleveland Clinic", "United States", "Cleveland"), ("HCA Healthcare", "United States", "Nashville")]
SFDC_DELETED = ["Test Account - Do Not Use", "Mercy Health (merged into Bon Secours)", "Sutter Health (duplicate)"]
SFDC_NULL_INDUSTRY = {"Kaiser Permanente", "Ascension Health", "Banner Health"}
SFDC_NEW_D2 = [("Northwell Health", "United States", "New Hyde Park", "Hospital & Health Care", "Customer - Direct", 18000000000, 85000),
               ("Karolinska University Hospital", "Sweden", "Stockholm", "Hospital & Health Care", "Customer - Direct", 2000000000, 16000)]
ISO2 = {"United States": "US", "USA": "US", "Germany": "DE", "Deutschland": "DE", "Ireland": "IE", "United Kingdom": "GB",
        "Japan": "JP", "India": "IN", "Australia": "AU", "France": "FR", "Canada": "CA", "Netherlands": "NL",
        "Switzerland": "CH", "Sweden": "SE"}


def _sfdc(day2: bool) -> list[TableSpec]:
    def acct_id(i: int) -> str:
        return f"001Hs0000{i:03d}AbCIAQ"

    base: list[dict] = []
    for i, (name, country, city, ind, typ, rev, emp) in enumerate(ACCOUNTS, start=1):
        base.append({"Id": acct_id(i), "Name": name, "BillingCountry": country, "BillingCity": city, "Industry": ind,
                     "Type": typ, "AnnualRevenue": Decimal(rev).quantize(Decimal("0.01")), "NumberOfEmployees": emp,
                     "IsDeleted": False, "LastModifiedDate": dt.datetime(2026, 10, 1, 9, 0) + dt.timedelta(hours=23 * i)})
    for j, (name, country, city) in enumerate(SFDC_BK_DUPES, start=101):
        base.append({"Id": acct_id(j), "Name": name, "BillingCountry": country, "BillingCity": city,
                     "Industry": "Hospital & Health Care", "Type": "Customer - Direct",
                     "AnnualRevenue": Decimal(0).quantize(Decimal("0.01")), "NumberOfEmployees": None,
                     "IsDeleted": False, "LastModifiedDate": dt.datetime(2026, 11, 28, 16, 5) + dt.timedelta(minutes=j)})
    for j, name in enumerate(SFDC_DELETED, start=201):
        base.append({"Id": acct_id(j), "Name": name, "BillingCountry": "United States", "BillingCity": "Unknown",
                     "Industry": "Hospital & Health Care", "Type": "Prospect", "AnnualRevenue": None,
                     "NumberOfEmployees": None, "IsDeleted": True,
                     "LastModifiedDate": dt.datetime(2026, 12, 2, 11, 0) + dt.timedelta(hours=j - 200)})
    snap_b1 = [dict(r) for r in base]
    current = [dict(r) for r in base]
    if day2:
        for i, (name, country, city, ind, typ, rev, emp) in enumerate(SFDC_NEW_D2, start=31):
            current.append({"Id": acct_id(i), "Name": name, "BillingCountry": country, "BillingCity": city,
                            "Industry": ind, "Type": typ, "AnnualRevenue": Decimal(rev).quantize(Decimal("0.01")),
                            "NumberOfEmployees": emp, "IsDeleted": False,
                            "LastModifiedDate": dt.datetime(2026, 12, 8, 13, 0) + dt.timedelta(minutes=7 * i)})
        for r in current:
            if r["Name"] in ("Mayo Clinic", "Apollo Hospitals"):
                r["NumberOfEmployees"] = (r["NumberOfEmployees"] or 0) + 500
                r["LastModifiedDate"] = dt.datetime(2026, 12, 8, 15, 30)
    src_cols = [("Id", "string", "Salesforce 18-character record id."), ("Name", "string", "Account name."),
                ("BillingCountry", "string", "Billing country (free text as entered)."),
                ("BillingCity", "string", "Billing city."), ("Industry", "string", "Industry picklist."),
                ("Type", "string", "Account type picklist."),
                ("AnnualRevenue", "decimal(18,2)", "Annual revenue (USD)."),
                ("NumberOfEmployees", "int", "Employees."), ("IsDeleted", "boolean", "Soft-deleted (recycle bin)."),
                ("LastModifiedDate", "timestamp", "Last modified (UTC).")]
    snapshots = [(B1, snap_b1)] + ([(B2, current)] if day2 else [])

    def land_row(r: dict, batch: str) -> dict:
        out = {c: (None if r[c] is None else (str(r[c]).lower() if isinstance(r[c], bool) else
                                              _iso(r[c]) if isinstance(r[c], dt.datetime) else str(r[c])))
               for c, _, _ in src_cols}
        return {**out, "_batch_id": batch, "_ingest_ts": INGEST[batch]}
    land = [land_row(r, b) for b, rows in snapshots for r in sorted(rows, key=lambda x: x["Id"])]
    # PLANTED (day 1): the landing writer lower-cased BillingCountry; fixed in the day-2 release.
    case_name = "BillingCountry" if day2 else "billingcountry"
    land_cols = [(case_name if c == "BillingCountry" else c, "string", f"{d} (text, as extracted by the Bulk API)")
                 for c, _, d in src_cols] + LAND_TECH
    if not day2:
        land = [{(case_name if k == "BillingCountry" else k): v for k, v in r.items()} for r in land]
    brz_cols = [(c, "bigint" if c == "AnnualRevenue" else t, d) for c, t, d in src_cols] + BRZ_TECH
    brz = [{**{c: r[c] for c, _, _ in src_cols}, "AnnualRevenue": int(r["AnnualRevenue"]) if r["AnnualRevenue"] is not None else None,
            "_batch_id": b, "_ingest_ts": INGEST[b]} for b, rows in snapshots for r in sorted(rows, key=lambda x: x["Id"])]
    latest_batch, latest_rows = snapshots[-1]
    slv = []
    for r in sorted(latest_rows, key=lambda x: x["Id"]):
        if r["IsDeleted"]:
            continue                                   # EXPECTED: soft-deleted accounts never reach silver
        slv.append({"account_id": r["Id"], "account_name": r["Name"], "billing_country": ISO2.get(r["BillingCountry"], r["BillingCountry"]),
                    "billing_city": r["BillingCity"],
                    "industry": None if r["Name"] in SFDC_NULL_INDUSTRY else r["Industry"],   # PLANTED: lookup lost
                    "account_type": r["Type"], "annual_revenue": r["AnnualRevenue"], "employees": r["NumberOfEmployees"],
                    "last_modified": r["LastModifiedDate"], "_batch_id": latest_batch,
                    "_updated_ts": INGEST[latest_batch] + dt.timedelta(minutes=25)})
    slv_cols = [("account_id", "string", "Salesforce account id."), ("account_name", "string", "Account name."),
                ("billing_country", "string", "ISO-3166 alpha-2 billing country."),
                ("billing_city", "string", "Billing city."), ("industry", "string", "Industry (conformed)."),
                ("account_type", "string", "Account type."), ("annual_revenue", "decimal(18,2)", "Annual revenue USD."),
                ("employees", "int", "Employees."), ("last_modified", "timestamp", "Last modified in Salesforce.")] + SLV_TECH
    return [
        TableSpec("src_sfdc", "account", "Salesforce Account object (simulated source, incl. soft-deleted rows as "
                  "returned by queryAll).", src_cols, current),
        TableSpec("landing", "sfdc_account", "Landing: daily full Account snapshots from the Bulk API.", land_cols,
                  land, ["_batch_id"]),
        TableSpec("bronze", "sfdc_account", "Bronze: typed Account snapshots (all batches).", brz_cols, brz,
                  ["_batch_id"]),
        TableSpec("silver", "customer_account", "Silver: conformed customer accounts from the latest snapshot "
                  "(soft-deleted excluded, country normalised to ISO-2).", slv_cols, slv, ["_batch_id"]),
    ]


# ====================================================================================================================
# Oracle EBS — RA_CUSTOMER_TRX_ALL via CDC (GoldenGate) (INCREMENTAL)
# ====================================================================================================================
ORA_DELETED_B1 = {100209, 100221, 100233}
ORA_UPDATED_B1 = [100203, 100211, 100219, 100227]
ORA_SILVER_DUPES = {100214, 100230}
ORA_B2_INSERT, ORA_B2_UPDATE, ORA_B2_DELETE = [100240, 100241], [100205, 100212, 100228], [100217]


def _oracle(rng: random.Random, day2: bool) -> list[TableSpec]:
    events: list[dict] = []                         # CDC change log (landing/bronze)
    state: dict[int, dict] = {}

    def emit(op: str, rec: dict, ts: dt.datetime, batch: str) -> None:
        events.append({**rec, "OP_TYPE": op, "OP_TS": ts, "_batch_id": batch})

    for i, trx in enumerate(range(100201, 100240)):
        created = dt.datetime(2026, 11, 25, 9, 0) + dt.timedelta(hours=7 * i)
        amt = _d(rng.randrange(1500, 95000) + rng.randrange(0, 100) / 100)
        rec = {"CUSTOMER_TRX_ID": trx, "TRX_NUMBER": f"INV-26-{trx}", "BILL_TO_CUSTOMER_ID": 1001 + (i * 5) % 12,
               "TRX_DATE": created.date(), "INVOICE_CURRENCY_CODE": "USD" if i % 3 else "EUR",
               "AMOUNT_DUE_ORIGINAL": amt, "AMOUNT_DUE_REMAINING": amt, "STATUS": "OP", "ORG_ID": 204 if i % 3 else 458,
               "LAST_UPDATE_DATE": created}
        state[trx] = rec
        emit("I", rec, created, B1)
    for j, trx in enumerate(ORA_UPDATED_B1):
        ts = dt.datetime(2026, 12, 6, 10, 0) + dt.timedelta(hours=5 * j)
        state[trx] = {**state[trx], "AMOUNT_DUE_REMAINING": Decimal("0.00"), "STATUS": "CL", "LAST_UPDATE_DATE": ts}
        emit("U", state[trx], ts, B1)
    for j, trx in enumerate(sorted(ORA_DELETED_B1)):
        ts = dt.datetime(2026, 12, 7, 8, 0) + dt.timedelta(hours=3 * j)
        emit("D", state.pop(trx), ts, B1)
    if day2:
        for j, trx in enumerate(ORA_B2_INSERT):
            ts = dt.datetime(2026, 12, 8, 9, 0) + dt.timedelta(hours=2 * j)
            amt = _d(12000 + 3333.33 * j)
            state[trx] = {"CUSTOMER_TRX_ID": trx, "TRX_NUMBER": f"INV-26-{trx}", "BILL_TO_CUSTOMER_ID": 1003 + j,
                          "TRX_DATE": ts.date(), "INVOICE_CURRENCY_CODE": "USD", "AMOUNT_DUE_ORIGINAL": amt,
                          "AMOUNT_DUE_REMAINING": amt, "STATUS": "OP", "ORG_ID": 204, "LAST_UPDATE_DATE": ts}
            emit("I", state[trx], ts, B2)
        for j, trx in enumerate(ORA_B2_UPDATE):
            ts = dt.datetime(2026, 12, 8, 12, 0) + dt.timedelta(hours=3 * j)
            rem = _d(state[trx]["AMOUNT_DUE_ORIGINAL"] / 2)
            state[trx] = {**state[trx], "AMOUNT_DUE_REMAINING": rem, "LAST_UPDATE_DATE": ts}
            emit("U", state[trx], ts, B2)
        for trx in ORA_B2_DELETE:
            emit("D", state.pop(trx), dt.datetime(2026, 12, 8, 20, 0), B2)
    src_cols = [("CUSTOMER_TRX_ID", "bigint", "Transaction id (primary key)."),
                ("TRX_NUMBER", "string", "Invoice number."), ("BILL_TO_CUSTOMER_ID", "bigint", "Bill-to customer."),
                ("TRX_DATE", "date", "Invoice date."), ("INVOICE_CURRENCY_CODE", "string", "Invoice currency."),
                ("AMOUNT_DUE_ORIGINAL", "decimal(18,2)", "Original amount due."),
                ("AMOUNT_DUE_REMAINING", "decimal(18,2)", "Remaining amount due."),
                ("STATUS", "string", "OP = open, CL = closed."), ("ORG_ID", "int", "Operating unit (204 US, 458 EU)."),
                ("LAST_UPDATE_DATE", "timestamp", "Last update (CDC watermark).")]
    src = [dict(v) for _, v in sorted(state.items())]
    land = []
    for e in events:
        land.append({**{c: None if e[c] is None else (_iso(e[c]) if isinstance(e[c], (dt.date, dt.datetime)) else str(e[c]))
                        for c, _, _ in src_cols},
                     "OP_TYPE": e["OP_TYPE"], "OP_TS": _iso(e["OP_TS"]), "_batch_id": e["_batch_id"],
                     "_ingest_ts": INGEST[e["_batch_id"]]})
    land_cols = [(c, "string", f"{d} (text)") for c, _, d in src_cols] + [
        ("OP_TYPE", "string", "CDC operation: I insert, U update, D delete."),
        ("OP_TS", "string", "Commit timestamp of the change in Oracle.")] + LAND_TECH
    brz = [{**{c: e[c] for c, _, _ in src_cols}, "AMOUNT_DUE_ORIGINAL": float(e["AMOUNT_DUE_ORIGINAL"]),
            "OP_TYPE": e["OP_TYPE"], "OP_TS": e["OP_TS"], "_batch_id": e["_batch_id"],
            "_ingest_ts": INGEST[e["_batch_id"]]} for e in events]
    brz_cols = [(c, "double" if c == "AMOUNT_DUE_ORIGINAL" else t, d) for c, t, d in src_cols] + [
        ("OP_TYPE", "string", "CDC operation."), ("OP_TS", "timestamp", "Commit timestamp.")] + BRZ_TECH
    last_batch: dict[int, str] = {}
    for e in events:
        last_batch[e["CUSTOMER_TRX_ID"]] = e["_batch_id"]
    slv = []
    for trx, v in sorted(state.items()):
        row = {"trx_id": trx, "trx_number": v["TRX_NUMBER"], "customer_id": v["BILL_TO_CUSTOMER_ID"],
               "trx_date": v["TRX_DATE"], "currency": v["INVOICE_CURRENCY_CODE"],
               "amount_due": _d(float(v["AMOUNT_DUE_ORIGINAL"])), "amount_remaining": v["AMOUNT_DUE_REMAINING"],
               "status": v["STATUS"], "org_id": v["ORG_ID"], "last_update": v["LAST_UPDATE_DATE"],
               "_batch_id": last_batch[trx], "_updated_ts": INGEST[last_batch[trx]] + dt.timedelta(minutes=30)}
        slv.append(row)
        if trx in ORA_SILVER_DUPES:                    # PLANTED: batch replay appended the rows twice
            slv.append(dict(row))
    slv_cols = [("trx_id", "bigint", "Invoice transaction id."), ("trx_number", "string", "Invoice number."),
                ("customer_id", "bigint", "Bill-to customer."), ("trx_date", "date", "Invoice date."),
                ("currency", "string", "Currency."), ("amount_due", "decimal(18,2)", "Original amount due."),
                ("amount_remaining", "decimal(18,2)", "Remaining amount."), ("status", "string", "OP/CL."),
                ("org_id", "int", "Operating unit."), ("last_update", "timestamp", "Last update in Oracle.")] + SLV_TECH
    return [
        TableSpec("src_oracle", "ra_customer_trx_all", "Oracle EBS AR RA_CUSTOMER_TRX_ALL (simulated source, current "
                  "state; deleted invoices are gone).", src_cols, src),
        TableSpec("landing", "oracle_ra_customer_trx_all", "Landing: GoldenGate CDC change log (I/U/D) as text.",
                  land_cols, land, ["_batch_id"]),
        TableSpec("bronze", "oracle_ra_customer_trx_all", "Bronze: typed CDC change log, append-only.", brz_cols, brz,
                  ["_batch_id"]),
        TableSpec("silver", "ar_invoice", "Silver: current-state AR invoices (CDC applied: latest version, deletes "
                  "removed).", slv_cols, slv, ["_batch_id"]),
    ]


# ====================================================================================================================
# JD Edwards — F4211 sales order detail (INCREMENTAL by batch; JDE Julian dates + implied decimals)
# ====================================================================================================================
JDE_ITEMS = [("TRI-FEM-05", 2450.00), ("TRI-TIB-04", 1890.00), ("MAKO-TKA-CG", 5400.00), ("TRIDENT2-54", 2100.00),
             ("ACC2-STEM-6", 2750.00), ("GAMMA4-11180", 1320.00), ("T2A-10345", 1150.00), ("SYS8-SAG", 8900.00),
             ("SONO-IQ-TIP", 640.00), ("NEP3-MAN4", 85.00)]
JDE_BRANCHES = ["KZOO1", "MAHWAH", "CORK1"]
JDE_SCALED = {(5003, 2000), (5009, 1000), (5015, 2000)}     # CORK1 hotfix divided by 10000 instead of 100


def _jde(rng: random.Random, day2: bool) -> list[TableSpec]:
    recs: list[dict] = []

    def line(doco: int, lnid: int, order_day: dt.date, upd: dt.date, batch: str) -> dict:
        item, price = JDE_ITEMS[(doco * 7 + lnid // 1000) % len(JDE_ITEMS)]
        qty = rng.choice([1, 2, 3, 4, 6, 10])
        cents = int(Decimal(str(price)) * qty * 100) + rng.randrange(0, 99)
        return {"SDKCOO": "00200", "SDDOCO": doco, "SDDCTO": "SO", "SDLNID": lnid, "SDLITM": item.ljust(25),
                "SDMCU": JDE_BRANCHES[doco % 3].rjust(12), "SDUORG": qty, "SDAEXP": cents,
                "SDCRCD": "EUR" if JDE_BRANCHES[doco % 3] == "CORK1" else "USD", "SDTRDJ": _julian(order_day),
                "SDUPMJ": _julian(upd), "SDTDAY": 80000 + rng.randrange(0, 9) * 10000 + rng.randrange(0, 59) * 100,
                "_batch": batch}
    for k, doco in enumerate(range(5001, 5019)):
        od = dt.date(2026, 11, 25) + dt.timedelta(days=k % 13)
        for lnid in (1000, 2000):
            recs.append(line(doco, lnid, od, od + dt.timedelta(days=(lnid // 1000) % 2), B1))
    if day2:
        for doco in range(5019, 5023):
            for lnid in (1000, 2000):
                recs.append(line(doco, lnid, dt.date(2026, 12, 8), dt.date(2026, 12, 8), B2))
    for r in recs:                                   # keep B1 updates inside the B1 extraction window
        if r["_batch"] == B1 and r["SDUPMJ"] > _julian(dt.date(2026, 12, 7)):
            r["SDUPMJ"] = _julian(dt.date(2026, 12, 7))
    src_cols = [("SDKCOO", "string", "Order company."), ("SDDOCO", "bigint", "Order number."),
                ("SDDCTO", "string", "Order type."), ("SDLNID", "bigint", "Line number ×1000."),
                ("SDLITM", "string", "2nd item number (fixed width 25)."),
                ("SDMCU", "string", "Business unit / branch plant (right-justified 12)."),
                ("SDUORG", "bigint", "Units — order quantity."), ("SDAEXP", "bigint", "Extended price (implied 2 decimals)."),
                ("SDCRCD", "string", "Currency code."), ("SDTRDJ", "int", "Order date (JDE Julian CYYDDD)."),
                ("SDUPMJ", "int", "Date updated (JDE Julian, watermark)."), ("SDTDAY", "int", "Time of day HHMMSS.")]
    src = [{c: r[c] for c, _, _ in src_cols} for r in sorted(recs, key=lambda x: (x["SDDOCO"], x["SDLNID"]))]
    # PLANTED: the landing extraction view omitted SDTDAY.
    land_cols = [(c, "string", f"{d} (text)") for c, _, d in src_cols if c != "SDTDAY"] + LAND_TECH
    land = [{**{c: str(r[c]) for c, _, _ in src_cols if c != "SDTDAY"}, "_batch_id": r["_batch"],
             "_ingest_ts": INGEST[r["_batch"]]} for r in sorted(recs, key=lambda x: (x["_batch"], x["SDDOCO"], x["SDLNID"]))]
    brz_cols = [(c, t, d) for c, t, d in src_cols if c != "SDTDAY"] + BRZ_TECH
    brz = [{**{c: r[c] for c, _, _ in src_cols if c != "SDTDAY"}, "_batch_id": r["_batch"],
            "_ingest_ts": INGEST[r["_batch"]]} for r in recs]
    slv = []
    for r in sorted(recs, key=lambda x: (x["SDDOCO"], x["SDLNID"])):
        amount = Decimal(r["SDAEXP"]) / 100
        if (r["SDDOCO"], r["SDLNID"]) in JDE_SCALED:    # PLANTED: implied-decimal scaling applied twice
            amount = Decimal(r["SDAEXP"]) / 10000
        slv.append({"company": r["SDKCOO"], "order_number": r["SDDOCO"], "order_type": r["SDDCTO"],
                    "line_number": (Decimal(r["SDLNID"]) / 1000).quantize(Decimal("0.001")),
                    "item_number": r["SDLITM"].strip(), "branch_plant": r["SDMCU"].strip(), "quantity": r["SDUORG"],
                    "extended_amount": amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                    "currency": r["SDCRCD"], "order_date": _from_julian(r["SDTRDJ"]),
                    "updated_date": _from_julian(r["SDUPMJ"]), "_batch_id": r["_batch"],
                    "_updated_ts": INGEST[r["_batch"]] + dt.timedelta(minutes=15)})
    slv_cols = [("company", "string", "Order company."), ("order_number", "bigint", "Order number."),
                ("order_type", "string", "Order type."), ("line_number", "decimal(7,3)", "Line number."),
                ("item_number", "string", "Item (trimmed)."), ("branch_plant", "string", "Branch plant (trimmed)."),
                ("quantity", "bigint", "Order quantity."), ("extended_amount", "decimal(15,2)", "Extended amount."),
                ("currency", "string", "Currency."), ("order_date", "date", "Order date."),
                ("updated_date", "date", "Last update date.")] + SLV_TECH
    return [
        TableSpec("src_jde", "f4211", "JD Edwards F4211 Sales Order Detail (simulated source).", src_cols, src),
        TableSpec("landing", "jde_f4211", "Landing: JDE F4211 extraction by batch (text).", land_cols, land,
                  ["_batch_id"]),
        TableSpec("bronze", "jde_f4211", "Bronze: typed JDE F4211 history.", brz_cols, brz, ["_batch_id"]),
        TableSpec("silver", "jde_sales_order_line", "Silver: conformed JDE order lines (Julian → DATE, implied "
                  "decimals applied, fixed-width fields trimmed).", slv_cols, slv, ["_batch_id"]),
    ]


def _from_julian(j: int) -> dt.date:
    return dt.date(1900 + j // 1000, 1, 1) + dt.timedelta(days=j % 1000 - 1)


# ====================================================================================================================
# ADLS — inventory snapshot CSV files (INCREMENTAL by file batch) and price list Parquet (onboarding demo)
# ====================================================================================================================
INV_SKUS = ["5521-F-501", "5520-B-400", "6260-4-054", "6020-0635", "4511-1-180", "1832-1034S", "5400-050-000",
            "0700-001-000", "0306-040-000", "6191-1-010"]
INV_PLANTS = ["KZOO1", "CORK1", "MAHWAH", "FREIB1"]
INV_ZERO = {B1: {3, 11, 19}, B2: {6, 22}}
INV_REJECT = {B1: {7: "on_hand_qty", 15: "sku"}, B2: {9: "on_hand_qty"}}
INV_LOWER_UOM = {(B1, 4), (B1, 24)}


def _adls_inventory(day2: bool) -> tuple[list[TableSpec], list[FileSpec]]:
    batches = [(B1, dt.date(2026, 12, 8))] + ([(B2, dt.date(2026, 12, 9))] if day2 else [])
    cols = [("plant_code", "string", "Plant code."), ("sku", "string", "Stryker catalog number."),
            ("lot_number", "string", "Lot / batch number."), ("on_hand_qty", "string", "On-hand quantity."),
            ("uom", "string", "Unit of measure."), ("snapshot_date", "string", "Snapshot date yyyy-MM-dd.")]
    files, land, rejects, brz, slv = [], [], [], [], []
    for batch, day in batches:
        rows = []
        for i in range(30):
            sku = INV_SKUS[(i * 3) % len(INV_SKUS)]
            rec = {"plant_code": INV_PLANTS[i % 4], "sku": sku, "lot_number": f"L{day:%y%m}{i:03d}",
                   "on_hand_qty": "0" if i in INV_ZERO[batch] else str(5 + (i * 37) % 240), "uom": "EA",
                   "snapshot_date": day.isoformat()}
            bad = INV_REJECT[batch].get(i)
            if bad == "on_hand_qty":
                rec["on_hand_qty"] = "N/A"
            elif bad == "sku":
                rec["sku"] = ""
            rows.append((i, rec, bad))
        rel = f"inventory_snapshot/batch={batch}/inventory_snapshot_{day:%Y%m%d}.csv"
        files.append(FileSpec(rel, "csv", cols, [r for _, r, _ in rows]))
        src_file = f"/Volumes/{{catalog}}/{VOLUME[0]}/{VOLUME[1]}/{rel}"
        for i, rec, bad in rows:
            if bad:
                rejects.append({**rec, "sku": rec["sku"] or None, "_reject_reason":
                                "on_hand_qty is not numeric" if bad == "on_hand_qty" else "sku is empty",
                                "_batch_id": batch, "_source_file": src_file, "_ingest_ts": INGEST[batch]})
                continue
            land.append({**rec, "_batch_id": batch, "_source_file": src_file, "_ingest_ts": INGEST[batch]})
            b = {"plant_code": rec["plant_code"], "sku": rec["sku"], "lot_number": rec["lot_number"],
                 "on_hand_qty": int(rec["on_hand_qty"]), "uom": rec["uom"], "snapshot_date": day,
                 "_batch_id": batch, "_ingest_ts": INGEST[batch]}
            brz.append(b)
            if b["on_hand_qty"] == 0:
                continue                               # EXPECTED: zero stock is not an inventory position
            slv.append({"plant": b["plant_code"].upper(), "sku": b["sku"].upper(), "lot_number": b["lot_number"],
                        "on_hand_qty": b["on_hand_qty"],
                        "uom": "ea" if (batch, i) in INV_LOWER_UOM else b["uom"],   # PLANTED: case changed
                        "snapshot_date": day, "_batch_id": batch, "_updated_ts": INGEST[batch] + dt.timedelta(minutes=10)})
    land_cols = cols + [("_batch_id", "string", "File batch (drop folder)."),
                        ("_source_file", "string", "Volume path of the delivered file."),
                        ("_ingest_ts", "timestamp", "When the file was loaded.")]
    rej_cols = cols + [("_reject_reason", "string", "Why the record was quarantined."),
                       ("_batch_id", "string", "File batch."), ("_source_file", "string", "Delivered file."),
                       ("_ingest_ts", "timestamp", "When it was rejected.")]
    brz_cols = [("plant_code", "string", "Plant code."), ("sku", "string", "Catalog number."),
                ("lot_number", "string", "Lot."), ("on_hand_qty", "int", "On-hand quantity."),
                ("uom", "string", "Unit of measure."), ("snapshot_date", "date", "Snapshot date.")] + BRZ_TECH
    slv_cols = [("plant", "string", "Plant (upper-case)."), ("sku", "string", "Catalog number (upper-case)."),
                ("lot_number", "string", "Lot."), ("on_hand_qty", "int", "On-hand quantity (> 0)."),
                ("uom", "string", "Unit of measure."), ("snapshot_date", "date", "Snapshot date.")] + SLV_TECH
    return [
        TableSpec("landing", "adls_inventory_snapshot", "Landing: inventory snapshot CSV rows that passed parsing.",
                  land_cols, land, ["_batch_id"]),
        TableSpec("landing", "adls_inventory_snapshot_rejects", "Landing quarantine: inventory CSV rows rejected by "
                  "the parser (reason recorded) — the reconciliation treats them as expected, rate-limited.",
                  rej_cols, rejects),
        TableSpec("bronze", "adls_inventory_snapshot", "Bronze: typed inventory snapshots.", brz_cols, brz, ["_batch_id"]),
        TableSpec("silver", "inventory_position", "Silver: inventory positions per plant/SKU/lot/day (zero stock "
                  "excluded).", slv_cols, slv, ["_batch_id"]),
    ], files


PRICE_TIERS = ["DIRECT", "IDN", "GPO"]
PRICE_MISSING = ("PL-US-2027", "0700-001-000", "GPO")


def _adls_price_list() -> tuple[list[TableSpec], list[FileSpec]]:
    rows = []
    for i, sku in enumerate(INV_SKUS[:8]):
        for t, tier in enumerate(PRICE_TIERS):
            base = 120.0 + 97.35 * (i + 1)
            rows.append({"price_list_id": "PL-US-2027", "sku": sku, "currency": "USD",
                         "list_price": round(base * (1.0 - 0.06 * t), 2), "valid_from": dt.date(2027, 1, 1),
                         "valid_to": dt.date(2027, 12, 31), "customer_tier": tier})
    cols = [("price_list_id", "string", "Price list."), ("sku", "string", "Catalog number."),
            ("currency", "string", "Currency."), ("list_price", "double", "List price."),
            ("valid_from", "date", "Valid from."), ("valid_to", "date", "Valid to."),
            ("customer_tier", "string", "DIRECT | IDN | GPO.")]
    rel = f"price_list/batch={B1}/price_list_20261208.parquet"
    src_file = f"/Volumes/{{catalog}}/{VOLUME[0]}/{VOLUME[1]}/{rel}"
    land = [{**{k: (None if v is None else str(v)) for k, v in r.items()}, "_batch_id": B1, "_source_file": src_file,
             "_ingest_ts": INGEST[B1]} for r in rows]
    brz = [{**r, "list_price": _d(r["list_price"]), "_batch_id": B1, "_ingest_ts": INGEST[B1]} for r in rows]
    slv = [{**r, "list_price": _d(r["list_price"]), "_batch_id": B1, "_updated_ts": INGEST[B1] + dt.timedelta(minutes=5)}
           for r in rows if (r["price_list_id"], r["sku"], r["customer_tier"]) != PRICE_MISSING]   # PLANTED
    land_cols = [(c, "string", f"{d} (text)") for c, _, d in cols] + [
        ("_batch_id", "string", "File batch."), ("_source_file", "string", "Delivered file."),
        ("_ingest_ts", "timestamp", "Loaded at.")]
    typed = [(c, "decimal(12,2)" if c == "list_price" else t, d) for c, t, d in cols]
    return [
        TableSpec("landing", "adls_price_list", "Landing: list-price Parquet files from the pricing system.",
                  land_cols, land, ["_batch_id"]),
        TableSpec("bronze", "adls_price_list", "Bronze: typed list prices.", typed + BRZ_TECH, brz, ["_batch_id"]),
        TableSpec("silver", "price_list", "Silver: list prices per SKU and customer tier (onboarded to the "
                  "reconciliation framework through the app, zero code).", typed + SLV_TECH, slv, ["_batch_id"]),
    ], [FileSpec(rel, "parquet", cols, rows)]


# ====================================================================================================================
# Batch control + planted-defect oracle
# ====================================================================================================================


def _batch_control(day2: bool) -> TableSpec:
    rows = []
    windows = {
        "SAP.VBAP": [(B1, None, B1_CUT), (B2, B1_CUT, B2_CUT)],
        "SFDC.ACCOUNT": [(B1, None, B1_CUT), (B2, B1_CUT, B2_CUT)],
        "ORACLE.AR_INVOICE": [(B1, None, B1_CUT), (B2, B1_CUT, B2_CUT)],
        "JDE.F4211": [(B1, None, dt.datetime(2026, 12, 7, 23, 59, 59)),
                      (B2, dt.datetime(2026, 12, 7, 23, 59, 59), dt.datetime(2026, 12, 8, 23, 59, 59))],
        "ADLS.INVENTORY_SNAPSHOT": [(B1, None, None), (B2, None, None)],
        "ADLS.PRICE_LIST": [(B1, None, None)],
    }
    for ds, wins in windows.items():
        for batch, wf, wt in wins:
            if batch == B2 and not day2:
                continue
            rows.append({"dataset_id": ds, "batch_id": batch, "extract_wm_from": wf, "extract_wm_to": wt,
                         "status": "LOADED", "loaded_at": INGEST[batch],
                         "source_system": ds.split(".")[0], "notes": "simulated ingestion run"})
    cols = [("dataset_id", "string", "Dataset id (cfg_dataset.dataset_id)."), ("batch_id", "string", "Batch id."),
            ("extract_wm_from", "timestamp", "Exclusive lower extraction watermark (null = initial load)."),
            ("extract_wm_to", "timestamp", "Inclusive upper extraction watermark (cut-off)."),
            ("status", "string", "LOADED | FAILED."), ("loaded_at", "timestamp", "When the batch landed."),
            ("source_system", "string", "Source system."), ("notes", "string", "Notes.")]
    return TableSpec("landing", "batch_control", "Ingestion batch control log: one row per dataset × batch with the "
                     "extraction watermark window (drives incremental reconciliation windows).", cols, rows)


PLANTED = [
    # id, dataset, pair, check, expected status on a FULL comparison, scenario, description
    ("SAP-01", "SAP.VBAP", "SRC_LND", "KEY_RECON", "FAIL", "day1", "2 VBAP lines were never extracted to landing (0000710007/000020, 0000710013/000010)."),
    ("SAP-02", "SAP.VBAP", "SRC_LND", "ROW_COUNT", "FAIL", "day1", "Landing is short by the 2 missing lines."),
    ("SAP-03", "SAP.VBAP", "SRC_SLV", "COLUMN_VALUE", "FAIL", "day1", "Silver rounded NETWR to whole units on 2 lines."),
    ("SAP-04", "SAP.VBAP", "SRC_SLV", "HASH_RECON", "FAIL", "day1", "Row hashes differ for the rounded lines; missing lines have no counterpart."),
    ("SAP-05", "SAP.VBAP", "SRC_LND", "SCHEMA", "WARNING", "day2", "New source column ZZUDI_DI (UDI-DI) not propagated (schema evolution)."),
    ("SFDC-01", "SFDC.ACCOUNT", "SRC_LND", "SCHEMA", "WARNING", "day1", "Landing column billingcountry differs from BillingCountry only by case (fixed on day 2)."),
    ("SFDC-02", "SFDC.ACCOUNT", "LND_BRZ", "DATA_TYPE", "FAIL", "day1", "Bronze AnnualRevenue is BIGINT, the mapping expects DECIMAL(18,2)."),
    ("SFDC-03", "SFDC.ACCOUNT", "BRZ_SLV", "ROW_COUNT", "PASS", "day1", "3 soft-deleted accounts are filtered out of silver (EXPECTED)."),
    ("SFDC-04", "SFDC.ACCOUNT", "BRZ_SLV", "NULL_PROFILE", "FAIL", "day1", "Industry became NULL for 3 accounts (failed lookup)."),
    ("SFDC-05", "SFDC.ACCOUNT", "SLV_DQ", "DUPLICATE_KEY", "WARNING", "day1", "2 business-key duplicates (same name + ISO country, different Id)."),
    ("ORA-01", "ORACLE.AR_INVOICE", "SRC_LND", "ROW_COUNT", "PASS", "day1", "CDC log (4 updates, 3 deletes) collapses to the source state (EXPECTED)."),
    ("ORA-02", "ORACLE.AR_INVOICE", "LND_BRZ", "DATA_TYPE", "FAIL", "day1", "Bronze AMOUNT_DUE_ORIGINAL is DOUBLE, expected DECIMAL(18,2)."),
    ("ORA-03", "ORACLE.AR_INVOICE", "SLV_DQ", "DUPLICATE_EXACT", "FAIL", "day1", "2 invoices were appended twice to silver (batch replay)."),
    ("ORA-04", "ORACLE.AR_INVOICE", "BRZ_SLV", "ROW_COUNT", "FAIL", "day1", "Silver has 2 more rows than the CDC-applied bronze state."),
    ("JDE-01", "JDE.F4211", "SRC_LND", "SCHEMA", "WARNING", "day1", "SDTDAY is missing in landing (optional column)."),
    ("JDE-02", "JDE.F4211", "SRC_SLV", "COLUMN_VALUE", "FAIL", "day1", "3 CORK1 lines: extended_amount scaled by 1/10000 instead of 1/100."),
    ("JDE-03", "JDE.F4211", "SRC_SLV", "ROW_COUNT", "PASS", "day1", "Julian dates, implied decimals and fixed-width trims are validated as expected transformations."),
    ("ADLS-01", "ADLS.INVENTORY_SNAPSHOT", "SRC_LND", "ROW_COUNT", "WARNING", "day1", "2 of 30 CSV rows rejected to quarantine — expected, but above the 5% tolerance."),
    ("ADLS-02", "ADLS.INVENTORY_SNAPSHOT", "BRZ_SLV", "ROW_COUNT", "PASS", "day1", "Zero-quantity rows are filtered out of silver (EXPECTED)."),
    ("ADLS-03", "ADLS.INVENTORY_SNAPSHOT", "SRC_SLV", "COLUMN_VALUE", "WARNING", "day1", "uom lower-cased on 2 silver rows (LOW severity)."),
    ("PL-01", "ADLS.PRICE_LIST", "BRZ_SLV", "KEY_RECON", "FAIL", "onboarding", "1 price row (0700-001-000 / GPO) missing in silver — found right after zero-code onboarding."),
]


def _planted_table() -> TableSpec:
    cols = [("defect_id", "string", "Planted defect id."), ("dataset_id", "string", "Dataset."),
            ("layer_pair", "string", "Layer pair where it must be detected."),
            ("check_type", "string", "Check that must detect it."),
            ("expected_status", "string", "Status a FULL comparison must report."),
            ("scenario", "string", "day1 | day2 | onboarding — when it exists."),
            ("description", "string", "What was planted.")]
    rows = [dict(zip([c for c, _, _ in cols], p)) for p in PLANTED]
    return TableSpec("recon", "demo_planted_defect", "Test oracle: the discrepancies deliberately planted in the "
                     "simulated estate and the status the framework must report for each (used by the live "
                     "acceptance test and the app's detection scorecard).", cols, rows)


SCHEMAS["recon"] = ("stryker_uc11_data_recon", "Stryker UC11 reconciliation framework: published metadata, results, "
                    "audit history, alerts and the test oracle.")


def build(scenario: str = "day1") -> Estate:
    if scenario not in ("day1", "day2"):
        raise ValueError("scenario must be day1 or day2")
    day2 = scenario == "day2"
    tables: list[TableSpec] = []
    files: list[FileSpec] = []
    tables += _sap(random.Random(1101), day2)
    tables += _sfdc(day2)
    tables += _oracle(random.Random(1103), day2)
    tables += _jde(random.Random(1104), day2)
    t, f = _adls_inventory(day2)
    tables += t
    files += f
    t, f = _adls_price_list()
    tables += t
    files += f
    tables.append(_batch_control(day2))
    tables.append(_planted_table())
    for spec_ in tables:
        if len(spec_.rows) > 100:
            raise AssertionError(f"{spec_.name} has {len(spec_.rows)} rows (> 100)")
    return Estate(scenario, tables, files, [dict(zip(("defect_id", "dataset_id", "layer_pair", "check_type",
                                                      "expected_status", "scenario", "description"), p))
                                            for p in PLANTED])
