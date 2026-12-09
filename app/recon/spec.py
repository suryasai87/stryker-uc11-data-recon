"""Framework vocabulary — the single source of truth for layers, layer pairs, check types, statuses, expected-difference
kinds and the normalisation (transform) catalogue.

Pure Python (no Spark): imported by the PySpark engine, the job tasks AND the Databricks App (config validation and
the rule-catalogue screen), so a config row that the app accepts is a config row the engine can execute.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# --------------------------------------------------------------------------------------------------------------------
# Layers and layer pairs
# --------------------------------------------------------------------------------------------------------------------
LAYERS = ("SOURCE", "LANDING", "BRONZE", "SILVER")
LAYER_PREFIX = {"SOURCE": "src", "LANDING": "landing", "BRONZE": "bronze", "SILVER": "silver"}


@dataclass(frozen=True)
class LayerPair:
    code: str
    left: str
    right: str | None          # None = single-layer quality gate
    label: str
    task_key: str
    hops: tuple[str, ...]      # pairs whose LEFT-side expected rules compose into this pair (end-to-end)


PAIRS: dict[str, LayerPair] = {
    "SRC_LND": LayerPair("SRC_LND", "SOURCE", "LANDING", "Source ↔ Landing", "src_vs_landing", ("SRC_LND",)),
    "LND_BRZ": LayerPair("LND_BRZ", "LANDING", "BRONZE", "Landing ↔ Bronze", "landing_vs_bronze", ("LND_BRZ",)),
    "BRZ_SLV": LayerPair("BRZ_SLV", "BRONZE", "SILVER", "Bronze ↔ Silver", "bronze_vs_silver", ("BRZ_SLV",)),
    "SRC_SLV": LayerPair("SRC_SLV", "SOURCE", "SILVER", "Source ↔ Silver (end-to-end)", "src_vs_silver",
                         ("SRC_LND", "LND_BRZ", "BRZ_SLV", "SRC_SLV")),
    "SLV_DQ": LayerPair("SLV_DQ", "SILVER", None, "Silver data quality", "silver_quality", ("SLV_DQ",)),
}
PAIR_ORDER = ("SRC_LND", "LND_BRZ", "BRZ_SLV", "SRC_SLV", "SLV_DQ")

# --------------------------------------------------------------------------------------------------------------------
# Check types
# --------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckType:
    code: str
    label: str
    pairs: tuple[str, ...]
    measures: str
    description: str


CHECK_TYPES: dict[str, CheckType] = {c.code: c for c in (
    CheckType("ROW_COUNT", "Record count", ("SRC_LND", "LND_BRZ", "BRZ_SLV", "SRC_SLV"),
              "|right − expected right| (rows or % of left)",
              "Counts both layers inside the reconciliation window, derives the expected right-hand count by applying the "
              "configured expected differences (filters, dedupe, CDC deletes, rejects) and grades only the unexplained gap."),
    CheckType("SCHEMA", "Schema & column names", ("SRC_LND", "LND_BRZ", "BRZ_SLV"),
              "findings graded by the rule's severity map",
              "Compares the physical columns of the layer object(s) with the column mapping: missing columns, additional "
              "columns (schema evolution) and case-only name differences (BillingCountry vs billingcountry)."),
    CheckType("DATA_TYPE", "Data types", ("SRC_LND", "LND_BRZ", "BRZ_SLV"),
              "type findings graded widening → WARNING, incompatible → FAIL",
              "Compares each mapped column's physical type with the type the mapping expects in that layer."),
    CheckType("KEY_RECON", "Missing / additional / rejected records", ("SRC_LND", "LND_BRZ", "BRZ_SLV", "SRC_SLV"),
              "missing + additional keys",
              "Key-based anti-joins on the primary key (after normalisation) both ways; rejected records are reported "
              "from the configured reject object."),
    CheckType("NULL_PROFILE", "Nulls introduced", ("LND_BRZ", "BRZ_SLV", "SRC_SLV"),
              "values that became NULL on the right",
              "Joins on the key and counts, per column, values that are populated on the left but NULL on the right — "
              "an unexpected transformation."),
    CheckType("COLUMN_VALUE", "Column-level values", ("LND_BRZ", "BRZ_SLV", "SRC_SLV"),
              "rows with ≥1 mismatching column",
              "Joins on the key and compares every compare-enabled column after normalisation (numeric tolerance "
              "honoured); optionally only inside the hash buckets that differ."),
    CheckType("HASH_RECON", "Hash reconciliation", ("LND_BRZ", "BRZ_SLV", "SRC_SLV"),
              "rows whose row-hash differs or is missing",
              "SHA-256 of the normalised compare columns, aggregated into N xxhash64 buckets per side; only buckets "
              "whose (count, hash-sum) differ are drilled into at row level."),
    CheckType("NULL_CHECK", "Mandatory columns", ("SLV_DQ",), "NULL cells in NOT NULL columns",
              "Counts NULLs in Silver columns the mapping declares as not nullable."),
    CheckType("DUPLICATE_EXACT", "Exact duplicates", ("SLV_DQ",), "surplus identical rows",
              "Groups Silver on every non-technical column; each group with more than one row is an exact duplicate."),
    CheckType("DUPLICATE_KEY", "Key duplicates", ("SLV_DQ",), "surplus rows per key",
              "Groups Silver on the primary key (params.key_type = PRIMARY) or the business key (BUSINESS) or an explicit "
              "column list (params.columns)."),
)}

# --------------------------------------------------------------------------------------------------------------------
# Status / severity / classification
# --------------------------------------------------------------------------------------------------------------------
STATUSES = ("PASS", "WARNING", "FAIL", "ERROR", "SKIPPED")
_RANK = {"SKIPPED": 0, "PASS": 1, "WARNING": 2, "FAIL": 3, "ERROR": 4}
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
CLASSIFICATIONS = ("MATCH", "EXPECTED_DIFFERENCE", "DISCREPANCY", "NOT_EVALUATED")
THRESHOLD_UNITS = ("ABS", "PCT")
LOAD_TYPES = ("FULL", "INCREMENTAL")
CRITICALITIES = SEVERITIES
OBJECT_TYPES = ("TABLE", "FILES")
FILE_FORMATS = ("csv", "parquet", "json")
CONNECTORS = ("UC_TABLE", "VOLUME_FILES")
SYSTEM_TYPES = ("ERP", "CRM", "DATABASE", "FILE", "API")


def worst(statuses) -> str:
    best = "SKIPPED"
    for s in statuses:
        if s and _RANK.get(s, 0) > _RANK[best]:
            best = s
    return best


def status_rank(status: str) -> int:
    return _RANK.get(status, 0)


def grade(observed: float, warn: float | None, fail: float | None) -> str:
    """Threshold semantics (inclusive tolerance): observed > fail → FAIL, observed > warn → WARNING, else PASS.
    warn = fail = 0 means "any difference fails". A missing threshold never triggers."""
    if fail is not None and observed > fail:
        return "FAIL"
    if warn is not None and observed > warn:
        return "WARNING"
    return "PASS"


def observed_value(count: float, base: float, unit: str) -> float:
    if unit == "PCT":
        return round(100.0 * count / base, 4) if base else (100.0 if count else 0.0)
    return float(count)


# --------------------------------------------------------------------------------------------------------------------
# Expected (legitimate) difference kinds
# --------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ExpectedKind:
    code: str
    label: str
    required_params: tuple[str, ...]
    description: str


EXPECTED_KINDS: dict[str, ExpectedKind] = {k.code: k for k in (
    ExpectedKind("FILTER", "Filtered downstream", ("predicate",),
                 "Rows matching `predicate` (Spark SQL over canonical column names) are legitimately absent on the right."),
    ExpectedKind("DEDUPE", "Deduplicated / latest version", (),
                 "Only the latest row per key survives (params: keys = PRIMARY|BUSINESS|[cols], order_by = canonical "
                 "column or _ord). side=RIGHT collapses a change log on the right instead."),
    ExpectedKind("CDC_DELETE", "CDC delete applied", (),
                 "Keys whose latest change-log operation (_op) is a delete (params.delete_values, default ['D']) are "
                 "legitimately absent on the right; ignored when the side has no operation column."),
    ExpectedKind("REJECTS", "Rejected to quarantine", ("object",),
                 "Rows written to the reject/quarantine `object` (same batch window) explain left rows missing on the "
                 "right; params.max_reject_pct turns a high reject rate into a WARNING even though it is expected."),
    ExpectedKind("IGNORE_COLUMNS", "Column differences by design", ("columns",),
                 "Physical columns listed in params.columns are expected to be missing/additional on this pair."),
)}
EXPECTED_SIDES = ("LEFT", "RIGHT")

# --------------------------------------------------------------------------------------------------------------------
# Normalisation transforms — each maps one physical column to its canonical value ({c} = the quoted column)
# --------------------------------------------------------------------------------------------------------------------
_COUNTRY_MAP = {
    "UNITED STATES": "US", "USA": "US", "US": "US", "UNITED STATES OF AMERICA": "US",
    "GERMANY": "DE", "DEUTSCHLAND": "DE", "DE": "DE", "IRELAND": "IE", "IE": "IE",
    "UNITED KINGDOM": "GB", "UK": "GB", "GB": "GB", "JAPAN": "JP", "JP": "JP", "INDIA": "IN", "IN": "IN",
    "AUSTRALIA": "AU", "AU": "AU", "SWITZERLAND": "CH", "CH": "CH", "FRANCE": "FR", "FR": "FR",
    "CANADA": "CA", "CA": "CA", "NETHERLANDS": "NL", "NL": "NL", "SWEDEN": "SE", "SE": "SE", "SPAIN": "ES",
    "ES": "ES", "ITALY": "IT", "IT": "IT",
}
_COUNTRY_SQL = "CASE upper(trim({c})) " + " ".join(
    f"WHEN '{k}' THEN '{v}'" for k, v in sorted(_COUNTRY_MAP.items())) + " ELSE upper(trim({c})) END"


@dataclass(frozen=True)
class Transform:
    code: str
    template: str
    description: str


TRANSFORMS: dict[str, Transform] = {t.code: t for t in (
    Transform("NONE", "{c}", "Value as-is (then cast to the canonical type)."),
    Transform("TRIM", "trim(cast({c} as string))", "Strip leading/trailing blanks (JDE fixed-width fields)."),
    Transform("UPPER_TRIM", "upper(trim(cast({c} as string)))", "Trim + upper-case (codes, units of measure)."),
    Transform("LOWER_TRIM", "lower(trim(cast({c} as string)))", "Trim + lower-case."),
    Transform("LTRIM_ZEROS", "regexp_replace(trim(cast({c} as string)), '^0+(?=.)', '')",
              "Remove SAP leading zeros (MATNR 000000000007000123 → 7000123)."),
    Transform("TO_DECIMAL_2", "cast(round(try_cast({c} as decimal(38,6)), 2) as decimal(38,2))", "Numeric, 2 decimals."),
    Transform("TO_DECIMAL_3", "cast(round(try_cast({c} as decimal(38,6)), 3) as decimal(38,3))", "Numeric, 3 decimals."),
    Transform("IMPLIED_DECIMAL_2", "cast(try_cast({c} as decimal(38,0)) / 100 as decimal(38,2))",
              "JDE implied decimals: integer cents → amount (SDAEXP 1234500 → 12345.00)."),
    Transform("JDE_LINE_NUMBER", "cast(try_cast({c} as decimal(38,0)) / 1000 as decimal(38,3))",
              "JDE line number ×1000 (SDLNID 2000 → 2.000)."),
    Transform("JDE_JULIAN_TO_DATE",
              "date_add(make_date(1900 + cast(floor(try_cast({c} as int) / 1000) as int), 1, 1), "
              "cast(try_cast({c} as int) % 1000 as int) - 1)",
              "JDE Julian CYYDDD → DATE (126342 → 2026-12-08)."),
    Transform("TO_DATE", "to_date(try_to_timestamp(cast({c} as string)))", "ISO yyyy-MM-dd text / timestamp → DATE."),
    Transform("TO_DATE_YYYYMMDD", "to_date(try_to_timestamp(cast({c} as string), 'yyyyMMdd'))", "SAP DATS yyyyMMdd text → DATE."),
    Transform("TO_TIMESTAMP", "try_to_timestamp(cast({c} as string))", "Text → TIMESTAMP."),
    Transform("BOOL_FLAG", "CASE WHEN {c} IS NULL THEN NULL WHEN upper(trim(cast({c} as string))) IN "
              "('Y','X','TRUE','1','T') THEN true ELSE false END", "SAP X / Y / true / 1 → BOOLEAN."),
    Transform("COUNTRY_ISO2", _COUNTRY_SQL, "Country name or code → ISO-3166 alpha-2 (United States → US)."),
    Transform("TO_STRING", "cast({c} as string)", "Any value → STRING."),
)}

CUSTOM_PREFIX = "EXPR:"
_FORBIDDEN = re.compile(r"(;|--|/\*|\b(drop|delete|insert|update|merge|create|alter|grant|revoke|truncate|call|"
                        r"select|from|join|exec|copy|optimize|vacuum)\b)", re.IGNORECASE)


def transform_sql(transform: str | None, column_sql: str) -> str:
    """Spark SQL for `transform` applied to an already-quoted column expression. Raises ValueError for unknown or
    unsafe transforms (the app's config validation calls the same function, so a published config always resolves)."""
    t = (transform or "NONE").strip()
    if t.upper().startswith(CUSTOM_PREFIX):
        expr = t[len(CUSTOM_PREFIX):].strip()
        problem = custom_expression_problem(expr)
        if problem:
            raise ValueError(problem)
        return expr.replace("{c}", column_sql)
    tr = TRANSFORMS.get(t.upper())
    if tr is None:
        raise ValueError(f"unknown transform {t!r} (use one of {', '.join(TRANSFORMS)} or {CUSTOM_PREFIX}<expr with {{c}}>)")
    return tr.template.replace("{c}", column_sql)


def custom_expression_problem(expr: str) -> str | None:
    if "{c}" not in expr:
        return "a custom expression must reference the column as {c}"
    if len(expr) > 400:
        return "a custom expression must be at most 400 characters"
    m = _FORBIDDEN.search(expr)
    if m:
        return f"a custom expression may not contain {m.group(0)!r} (scalar Spark SQL functions only)"
    if expr.count("(") != expr.count(")"):
        return "unbalanced parentheses in the custom expression"
    return None


_PREDICATE_FORBIDDEN = re.compile(r"(;|--|/\*|\b(drop|delete|insert|update|merge|create|alter|grant|revoke|truncate|"
                                  r"call|exec|copy|optimize|vacuum|select)\b)", re.IGNORECASE)


def predicate_problem(predicate: str) -> str | None:
    p = (predicate or "").strip()
    if not p:
        return "the predicate is empty"
    if len(p) > 500:
        return "the predicate must be at most 500 characters"
    m = _PREDICATE_FORBIDDEN.search(p)
    if m:
        return f"the predicate may not contain {m.group(0)!r}"
    if p.count("(") != p.count(")"):
        return "unbalanced parentheses in the predicate"
    return None


# --------------------------------------------------------------------------------------------------------------------
# Data types
# --------------------------------------------------------------------------------------------------------------------
_DECIMAL = re.compile(r"^decimal\((\d+),\s*(\d+)\)$")
_ALIASES = {"integer": "int", "long": "bigint", "short": "smallint", "byte": "tinyint", "float": "float",
            "real": "float", "varchar": "string", "text": "string", "bool": "boolean", "timestamp_ntz": "timestamp_ntz",
            "number": "decimal(38,0)", "decimal": "decimal(10,0)"}
_INT_ORDER = ["tinyint", "smallint", "int", "bigint"]
KNOWN_TYPES = ("string", "int", "bigint", "smallint", "tinyint", "double", "float", "boolean", "date", "timestamp",
               "timestamp_ntz", "binary")


def norm_type(t: str | None) -> str:
    s = (t or "").strip().lower().replace(" ", "")
    if s.startswith("varchar(") or s.startswith("char("):
        return "string"
    return _ALIASES.get(s, s)


def type_problem(t: str | None) -> str | None:
    n = norm_type(t)
    if not n:
        return "type is empty"
    if n in KNOWN_TYPES or _DECIMAL.match(n):
        return None
    return f"unknown type {t!r} (use {', '.join(KNOWN_TYPES)} or decimal(p,s))"


def compare_types(expected: str, actual: str) -> str:
    """'MATCH' | 'WIDENING' (safe: int→bigint, decimal(p)→decimal(p'≥p) same scale, float→double, date→timestamp)
    | 'INCOMPATIBLE' (precision/semantic loss: decimal→double, string vs numeric, scale change, narrowing)."""
    e, a = norm_type(expected), norm_type(actual)
    if e == a:
        return "MATCH"
    if e in _INT_ORDER and a in _INT_ORDER:
        return "WIDENING" if _INT_ORDER.index(a) > _INT_ORDER.index(e) else "INCOMPATIBLE"
    me, ma = _DECIMAL.match(e), _DECIMAL.match(a)
    if me and ma:
        pe, se = int(me.group(1)), int(me.group(2))
        pa, sa = int(ma.group(1)), int(ma.group(2))
        if sa == se and pa >= pe:
            return "WIDENING"
        return "INCOMPATIBLE"
    if me and a in _INT_ORDER and int(me.group(2)) == 0:
        return "INCOMPATIBLE"
    if (e, a) in (("float", "double"), ("date", "timestamp"), ("timestamp_ntz", "timestamp")):
        return "WIDENING"
    return "INCOMPATIBLE"


def quote_ident(name: str) -> str:
    return "`" + str(name).replace("`", "``") + "`"


def check_label(check_type: str) -> str:
    c = CHECK_TYPES.get(check_type)
    return c.label if c else check_type


def catalogue() -> dict:
    """The rule catalogue as plain JSON (served by the app's catalogue screen)."""
    return {
        "layers": list(LAYERS),
        "pairs": [{"code": p.code, "left": p.left, "right": p.right, "label": p.label, "task_key": p.task_key,
                   "hops": list(p.hops)} for p in (PAIRS[k] for k in PAIR_ORDER)],
        "check_types": [{"code": c.code, "label": c.label, "pairs": list(c.pairs), "measures": c.measures,
                         "description": c.description} for c in CHECK_TYPES.values()],
        "expected_kinds": [{"code": k.code, "label": k.label, "required_params": list(k.required_params),
                            "description": k.description} for k in EXPECTED_KINDS.values()],
        "transforms": [{"code": t.code, "template": t.template, "description": t.description}
                       for t in TRANSFORMS.values()],
        "statuses": list(STATUSES), "severities": list(SEVERITIES), "classifications": list(CLASSIFICATIONS),
        "threshold_units": list(THRESHOLD_UNITS), "load_types": list(LOAD_TYPES), "object_types": list(OBJECT_TYPES),
        "file_formats": list(FILE_FORMATS), "types": list(KNOWN_TYPES) + ["decimal(p,s)"],
        "grading": "observed > fail_threshold → FAIL; observed > warn_threshold → WARNING; else PASS "
                   "(observed = unexplained difference, rows or % of left rows)",
    }
