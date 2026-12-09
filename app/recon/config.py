"""Metadata model: the six configuration entities, their columns (one definition drives the Delta DDL, the Lakebase DDL
and the app's editor), validation, and rule resolution.

Pure Python. The engine loads the *published* Delta copy (``cfg_*`` tables carrying ``config_version``); the app
authors, approves and publishes the Lakebase copy. ``validate()`` is the same gate on both sides.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from recon import spec

# --------------------------------------------------------------------------------------------------------------------
# Entity definitions — (column, logical type, comment). Logical types: str, int, float, bool, json.
# --------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Col:
    name: str
    type: str
    comment: str
    required: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entity:
    name: str              # API / UI name
    table: str             # cfg_<name> in both stores
    keys: tuple[str, ...]
    label: str
    comment: str
    columns: tuple[Col, ...]

    def col(self, name: str) -> Col:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(name)

    def key_of(self, row: dict) -> str:
        return "|".join(str(row.get(k) or "") for k in self.keys)


ENTITIES: dict[str, Entity] = {e.name: e for e in (
    Entity("source_system", "cfg_source_system", ("system_id",), "Source systems",
           "Every source system the framework reconciles (SAP, Salesforce, Oracle, JDE, ADLS files, ...).", (
               Col("system_id", "str", "Short system code used as dataset prefix (SAP, SFDC, ORACLE, JDE, ADLS).", True),
               Col("system_name", "str", "Display name of the system of record.", True),
               Col("system_type", "str", "ERP | CRM | DATABASE | FILE | API.", True, spec.SYSTEM_TYPES),
               Col("connector", "str", "How the framework reads the source layer: UC_TABLE or VOLUME_FILES.", True,
                   spec.CONNECTORS),
               Col("naming_convention", "str", "Column naming convention of the system (UPPER_SNAKE, PascalCase, ...).", False),
               Col("owner_team", "str", "Team accountable for the source extraction.", False),
               Col("description", "str", "Free-text description.", False),
               Col("is_active", "bool", "Inactive systems are skipped by every run.", True),
           )),
    Entity("dataset", "cfg_dataset", ("dataset_id",), "Datasets",
           "One reconciled dataset = one business table travelling Source → Landing → Bronze → Silver.", (
               Col("dataset_id", "str", "<SYSTEM>.<TABLE> identifier, e.g. SAP.VBAP.", True),
               Col("system_id", "str", "Owning source system (cfg_source_system.system_id).", True),
               Col("business_name", "str", "Business name shown on dashboards.", True),
               Col("domain", "str", "Business domain (Order-to-Cash, Customer, Finance, Supply Chain, ...).", False),
               Col("criticality", "str", "CRITICAL | HIGH | MEDIUM | LOW — failed checks on CRITICAL/HIGH datasets alert.",
                   True, spec.CRITICALITIES),
               Col("load_type", "str", "FULL (compare whole tables) or INCREMENTAL (batch/watermark window).", True,
                   spec.LOAD_TYPES),
               Col("batch_control_object", "str", "Batch log table (batch_id, extract window) for incremental windows.", False),
               Col("hash_buckets", "int", "Number of xxhash64 buckets for hash reconciliation (power of two).", True),
               Col("sample_limit", "int", "Max sample records kept per failed check.", True),
               Col("max_attempts", "int", "Attempts per layer pair before the dataset is marked ERROR (retries).", True),
               Col("owner_team", "str", "Team that triages failures of this dataset.", False),
               Col("description", "str", "Free-text description.", False),
               Col("is_active", "bool", "Inactive datasets are skipped.", True),
           )),
    Entity("layer_object", "cfg_layer_object", ("dataset_id", "layer"), "Layer objects",
           "Where a dataset lives in each layer, plus the columns that drive incremental windows and CDC handling.", (
               Col("dataset_id", "str", "Dataset (cfg_dataset.dataset_id).", True),
               Col("layer", "str", "SOURCE | LANDING | BRONZE | SILVER.", True, spec.LAYERS),
               Col("object_type", "str", "TABLE (Unity Catalog three-part name) or FILES (a /Volumes path).", True,
                   spec.OBJECT_TYPES),
               Col("object_name", "str", "catalog.schema.table or /Volumes/<catalog>/<schema>/<volume>/<path>.", True),
               Col("file_format", "str", "csv | parquet | json (FILES only).", False),
               Col("file_options", "json", "Reader options as JSON (FILES only), e.g. {\"header\": \"true\"}.", False),
               Col("batch_column", "str", "Column holding the ingestion batch id (window by batch).", False),
               Col("watermark_column", "str", "Change-timestamp column (window by watermark when no batch column).", False),
               Col("watermark_transform", "str", "Transform turning the watermark column into a timestamp/date.", False),
               Col("cdc_op_column", "str", "Change-log operation column (I/U/D) — enables CDC_DELETE handling.", False),
               Col("order_column", "str", "Ordering column for latest-version logic (exposed as _ord).", False),
               Col("row_filter", "str", "Static scope predicate on physical columns (e.g. company code).", False),
               Col("technical_columns", "str", "Regex of technical columns ignored by schema checks (default ^_).", False),
               Col("cluster_columns", "str", "Liquid-clustering / partition columns the window predicate prunes on.", False),
               Col("description", "str", "Free-text description.", False),
           )),
    Entity("column_map", "cfg_column_map", ("dataset_id", "canonical_name"), "Column mappings",
           "One row per canonical column: its physical name, expected type and normalisation in every layer.", (
               Col("dataset_id", "str", "Dataset (cfg_dataset.dataset_id).", True),
               Col("canonical_name", "str", "Layer-independent column name used for comparison (snake_case).", True),
               Col("ordinal", "int", "Display / hash order.", True),
               Col("canonical_type", "str", "Type both sides are cast to before comparison.", True),
               Col("is_primary_key", "bool", "Part of the primary key (record identity across layers).", True),
               Col("is_business_key", "bool", "Part of the business key (business duplicate detection).", True),
               Col("nullable", "bool", "False = Silver NULL_CHECK enforces it.", True),
               Col("compare_values", "bool", "Included in column-value and hash comparison.", True),
               Col("tolerance", "float", "Absolute numeric tolerance for value comparison.", False),
               Col("src_column", "str", "Physical column in the SOURCE layer (blank = not present).", False),
               Col("src_type", "str", "Expected physical type in SOURCE.", False),
               Col("src_transform", "str", "Normalisation from SOURCE to canonical.", False),
               Col("landing_column", "str", "Physical column in LANDING.", False),
               Col("landing_type", "str", "Expected physical type in LANDING.", False),
               Col("landing_transform", "str", "Normalisation from LANDING to canonical.", False),
               Col("bronze_column", "str", "Physical column in BRONZE.", False),
               Col("bronze_type", "str", "Expected physical type in BRONZE.", False),
               Col("bronze_transform", "str", "Normalisation from BRONZE to canonical.", False),
               Col("silver_column", "str", "Physical column in SILVER (blank = dropped by design).", False),
               Col("silver_type", "str", "Expected physical type in SILVER.", False),
               Col("silver_transform", "str", "Normalisation from SILVER to canonical.", False),
               Col("description", "str", "Business meaning of the column.", False),
           )),
    Entity("rule", "cfg_rule", ("rule_id",), "Rules & thresholds",
           "The rule catalogue: which check runs on which layer pair, its thresholds and severity. dataset_id '*' = "
           "default for every dataset; a dataset-specific rule with the same pair/check/key_type overrides it.", (
               Col("rule_id", "str", "Rule identifier.", True),
               Col("dataset_id", "str", "'*' for the default rule set or a dataset id for an override.", True),
               Col("layer_pair", "str", "SRC_LND | LND_BRZ | BRZ_SLV | SRC_SLV | SLV_DQ.", True, spec.PAIR_ORDER),
               Col("check_type", "str", "Check from the catalogue.", True, tuple(spec.CHECK_TYPES)),
               Col("severity", "str", "CRITICAL | HIGH | MEDIUM | LOW.", True, spec.SEVERITIES),
               Col("warn_threshold", "float", "observed > warn → WARNING.", False),
               Col("fail_threshold", "float", "observed > fail → FAIL.", False),
               Col("threshold_unit", "str", "ABS (rows/findings) or PCT (% of left rows).", True, spec.THRESHOLD_UNITS),
               Col("params", "json", "Check parameters as JSON (key_type, severity_map, use_hash_prefilter, ...).", False),
               Col("is_active", "bool", "Inactive rules (and overrides set inactive) disable the check.", True),
               Col("description", "str", "Why the rule exists.", False),
           )),
    Entity("expected_rule", "cfg_expected_rule", ("expected_id",), "Expected differences",
           "Legitimate differences (filters, dedupe, CDC deletes, rejects, columns dropped by design) the engine must "
           "classify as EXPECTED instead of failing.", (
               Col("expected_id", "str", "Expected-difference identifier.", True),
               Col("dataset_id", "str", "Dataset it applies to.", True),
               Col("layer_pair", "str", "Pair where the transformation happens.", True, spec.PAIR_ORDER),
               Col("kind", "str", "FILTER | DEDUPE | CDC_DELETE | REJECTS | IGNORE_COLUMNS.", True,
                   tuple(spec.EXPECTED_KINDS)),
               Col("side", "str", "LEFT (derive the expected right side from the left) or RIGHT (normalise the right, "
                   "e.g. collapse a CDC log).", True, spec.EXPECTED_SIDES),
               Col("params", "json", "Kind parameters as JSON.", False),
               Col("is_active", "bool", "Inactive = not applied.", True),
               Col("description", "str", "Business justification (shown in root cause text).", True),
           )),
)}
ENTITY_ORDER = ("source_system", "dataset", "layer_object", "column_map", "rule", "expected_rule")

_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]{0,63}$")
_CANON = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_TABLE3 = re.compile(r"^[A-Za-z0-9_`\-]+\.[A-Za-z0-9_`\-]+\.[A-Za-z0-9_`\-]+$")
_PHYS = re.compile(r"^[A-Za-z_][A-Za-z0-9_ ]{0,127}$")


def parse_json(value: Any) -> dict:
    if value is None or value == "":
        return {}
    if isinstance(value, dict):
        return value
    try:
        out = json.loads(value)
    except (TypeError, ValueError):
        return {"__invalid__": str(value)}
    return out if isinstance(out, dict) else {"__invalid__": str(value)}


def coerce(entity: Entity, row: dict) -> dict:
    """Normalise one row to the entity's logical types (strings trimmed, blanks → None, JSON as compact text)."""
    out: dict[str, Any] = {}
    for c in entity.columns:
        v = row.get(c.name)
        if isinstance(v, str):
            v = v.strip()
            if v == "":
                v = None
        if v is None:
            out[c.name] = None
            continue
        if c.type == "int":
            out[c.name] = int(float(v))
        elif c.type == "float":
            out[c.name] = float(v)
        elif c.type == "bool":
            out[c.name] = v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "y", "t")
        elif c.type == "json":
            out[c.name] = json.dumps(v if isinstance(v, dict) else parse_json(v), sort_keys=True, separators=(",", ":"))
        else:
            out[c.name] = str(v)
    return out


# --------------------------------------------------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------------------------------------------------


def validate_row(entity_name: str, row: dict) -> list[str]:
    """Field-level problems of one row (types, choices, identifiers, transforms, predicates)."""
    e = ENTITIES[entity_name]
    errs: list[str] = []
    try:
        r = coerce(e, row)
    except (TypeError, ValueError) as exc:
        return [f"{e.label}: {exc}"]
    for c in e.columns:
        v = r.get(c.name)
        if c.required and v is None:
            errs.append(f"{c.name} is required")
        if v is not None and c.choices and v not in c.choices:
            errs.append(f"{c.name} must be one of {', '.join(c.choices)} (got {v!r})")
        if c.type == "json" and v is not None and "__invalid__" in parse_json(v):
            errs.append(f"{c.name} must be a JSON object")
    if entity_name in ("source_system",) and r.get("system_id") and not _ID.match(r["system_id"]):
        errs.append("system_id must be an identifier (letters, digits, _ . -)")
    if entity_name == "dataset":
        if r.get("dataset_id") and not _ID.match(r["dataset_id"]):
            errs.append("dataset_id must be an identifier like SAP.VBAP")
        for k, lo, hi in (("hash_buckets", 1, 4096), ("sample_limit", 0, 50), ("max_attempts", 1, 5)):
            if r.get(k) is not None and not (lo <= int(r[k]) <= hi):
                errs.append(f"{k} must be between {lo} and {hi}")
    if entity_name == "layer_object":
        name = r.get("object_name") or ""
        if r.get("object_type") == "TABLE" and name and not _TABLE3.match(name):
            errs.append("object_name must be a three-part catalog.schema.table name")
        if r.get("object_type") == "FILES":
            if name and not name.startswith("/Volumes/"):
                errs.append("FILES objects must live under /Volumes/")
            if r.get("file_format") not in spec.FILE_FORMATS:
                errs.append(f"file_format must be one of {', '.join(spec.FILE_FORMATS)} for FILES objects")
        for k in ("batch_column", "watermark_column", "cdc_op_column", "order_column"):
            if r.get(k) and not _PHYS.match(r[k]):
                errs.append(f"{k} must be a column name")
        if r.get("watermark_transform"):
            try:
                spec.transform_sql(r["watermark_transform"], "`x`")
            except ValueError as exc:
                errs.append(f"watermark_transform: {exc}")
        if r.get("row_filter"):
            p = spec.predicate_problem(r["row_filter"])
            if p:
                errs.append(f"row_filter: {p}")
        if r.get("technical_columns"):
            try:
                re.compile(r["technical_columns"])
            except re.error as exc:
                errs.append(f"technical_columns is not a valid regex: {exc}")
    if entity_name == "column_map":
        if r.get("canonical_name") and not _CANON.match(r["canonical_name"]):
            errs.append("canonical_name must be snake_case")
        p = spec.type_problem(r.get("canonical_type"))
        if p:
            errs.append(f"canonical_type: {p}")
        present = 0
        for layer in ("src", "landing", "bronze", "silver"):
            colname = r.get(f"{layer}_column")
            if colname:
                present += 1
                if not _PHYS.match(colname):
                    errs.append(f"{layer}_column must be a column name")
                if r.get(f"{layer}_type"):
                    tp = spec.type_problem(r[f"{layer}_type"])
                    if tp:
                        errs.append(f"{layer}_type: {tp}")
                else:
                    errs.append(f"{layer}_type is required when {layer}_column is set")
                try:
                    spec.transform_sql(r.get(f"{layer}_transform"), "`x`")
                except ValueError as exc:
                    errs.append(f"{layer}_transform: {exc}")
        if present == 0:
            errs.append("a column mapping needs a physical column in at least one layer")
        if r.get("tolerance") is not None and r["tolerance"] < 0:
            errs.append("tolerance must be ≥ 0")
    if entity_name == "rule":
        ct, pair = r.get("check_type"), r.get("layer_pair")
        if ct in spec.CHECK_TYPES and pair and pair not in spec.CHECK_TYPES[ct].pairs:
            errs.append(f"{ct} does not run on {pair} (allowed: {', '.join(spec.CHECK_TYPES[ct].pairs)})")
        w, f = r.get("warn_threshold"), r.get("fail_threshold")
        if w is not None and w < 0 or f is not None and f < 0:
            errs.append("thresholds must be ≥ 0")
        if w is not None and f is not None and f < w:
            errs.append("fail_threshold must be ≥ warn_threshold")
        params = parse_json(r.get("params"))
        if ct == "DUPLICATE_KEY" and params.get("key_type") not in (None, "PRIMARY", "BUSINESS") and not params.get("columns"):
            errs.append("DUPLICATE_KEY params.key_type must be PRIMARY or BUSINESS (or give params.columns)")
    if entity_name == "expected_rule":
        kind = spec.EXPECTED_KINDS.get(r.get("kind") or "")
        params = parse_json(r.get("params"))
        if kind:
            for p in kind.required_params:
                if params.get(p) in (None, "", []):
                    errs.append(f"{kind.code} needs params.{p}")
        if r.get("kind") == "FILTER" and params.get("predicate"):
            p = spec.predicate_problem(str(params["predicate"]))
            if p:
                errs.append(f"predicate: {p}")
        if r.get("kind") == "REJECTS" and params.get("object") and not _TABLE3.match(str(params["object"])):
            errs.append("REJECTS params.object must be a three-part table name")
    return errs


def validate(rows: dict[str, list[dict]]) -> list[str]:
    """Whole-configuration problems: every row valid + referential integrity + each active dataset executable."""
    errs: list[str] = []
    for name in ENTITY_ORDER:
        e = ENTITIES[name]
        seen: set[str] = set()
        for row in rows.get(name, []):
            key = e.key_of(row)
            if key in seen:
                errs.append(f"{e.label} {key}: duplicate key")
            seen.add(key)
            errs.extend(f"{e.label} {key}: {p}" for p in validate_row(name, row))
    systems = {r["system_id"] for r in rows.get("source_system", [])}
    datasets = {r["dataset_id"]: r for r in rows.get("dataset", [])}
    for d in datasets.values():
        if d.get("system_id") not in systems:
            errs.append(f"Dataset {d['dataset_id']}: unknown system {d.get('system_id')!r}")
    for name in ("layer_object", "column_map", "expected_rule"):
        for r in rows.get(name, []):
            if r.get("dataset_id") not in datasets:
                errs.append(f"{ENTITIES[name].label} {ENTITIES[name].key_of(r)}: unknown dataset {r.get('dataset_id')!r}")
    for r in rows.get("rule", []):
        if r.get("dataset_id") not in ("*", None) and r.get("dataset_id") not in datasets:
            errs.append(f"Rule {r.get('rule_id')}: unknown dataset {r.get('dataset_id')!r}")
    for ds_id, d in datasets.items():
        if not _truthy(d.get("is_active")):
            continue
        layers = {r["layer"]: r for r in rows.get("layer_object", []) if r.get("dataset_id") == ds_id}
        missing = [lyr for lyr in spec.LAYERS if lyr not in layers]
        if missing:
            errs.append(f"Dataset {ds_id}: no layer object for {', '.join(missing)}")
        cols = [r for r in rows.get("column_map", []) if r.get("dataset_id") == ds_id]
        if not any(_truthy(c.get("is_primary_key")) for c in cols):
            errs.append(f"Dataset {ds_id}: the column mapping declares no primary key")
        for c in cols:
            if _truthy(c.get("is_primary_key")):
                for lyr in ("src", "landing", "bronze", "silver"):
                    if not c.get(f"{lyr}_column"):
                        errs.append(f"Dataset {ds_id}: primary-key column {c['canonical_name']} is not mapped in {lyr}")
        if d.get("load_type") == "INCREMENTAL" and not d.get("batch_control_object"):
            errs.append(f"Dataset {ds_id}: INCREMENTAL datasets need a batch_control_object")
    return errs


def _truthy(v: Any) -> bool:
    return v is True or (isinstance(v, str) and v.strip().lower() in ("1", "true", "yes", "y", "t")) or v == 1


# --------------------------------------------------------------------------------------------------------------------
# Resolved model used by the engine
# --------------------------------------------------------------------------------------------------------------------


@dataclass
class ColumnMap:
    canonical: str
    ordinal: int
    canonical_type: str
    is_pk: bool
    is_bk: bool
    nullable: bool
    compare: bool
    tolerance: float
    physical: dict[str, str | None]      # layer → physical column
    types: dict[str, str | None]         # layer → expected physical type
    transforms: dict[str, str | None]    # layer → transform
    description: str | None = None


@dataclass
class Rule:
    rule_id: str
    dataset_id: str
    pair: str
    check_type: str
    severity: str
    warn: float | None
    fail: float | None
    unit: str
    params: dict
    description: str | None = None

    @property
    def override_key(self) -> tuple[str, str, str]:
        return (self.pair, self.check_type, str(self.params.get("key_type") or self.params.get("columns") or ""))


@dataclass
class ExpectedRule:
    expected_id: str
    pair: str
    kind: str
    side: str
    params: dict
    description: str


@dataclass
class DatasetConfig:
    dataset_id: str
    system_id: str
    system_name: str
    business_name: str
    domain: str | None
    criticality: str
    load_type: str
    batch_control_object: str | None
    hash_buckets: int
    sample_limit: int
    max_attempts: int
    owner_team: str | None
    layers: dict[str, dict]
    columns: list[ColumnMap]
    rules: list[Rule] = field(default_factory=list)
    expected: list[ExpectedRule] = field(default_factory=list)

    def pk(self) -> list[str]:
        return [c.canonical for c in self.columns if c.is_pk]

    def bk(self) -> list[str]:
        return [c.canonical for c in self.columns if c.is_bk] or self.pk()

    def columns_in(self, layer: str) -> list[ColumnMap]:
        return [c for c in self.columns if c.physical.get(layer)]

    def rules_for(self, pair: str) -> list[Rule]:
        return [r for r in self.rules if r.pair == pair]

    def expected_for(self, pair: str) -> list[ExpectedRule]:
        """Expected rules that apply to `pair`: LEFT-side rules of every hop it spans, RIGHT-side rules of the pair."""
        hops = spec.PAIRS[pair].hops
        out = [e for e in self.expected if e.side == "LEFT" and e.pair in hops]
        out += [e for e in self.expected if e.side == "RIGHT" and e.pair == pair]
        return out


@dataclass
class ReconConfig:
    version: int
    datasets: dict[str, DatasetConfig]


_LAYER_KEY = {"SOURCE": "src", "LANDING": "landing", "BRONZE": "bronze", "SILVER": "silver"}


def build(rows: dict[str, list[dict]], version: int = 0) -> ReconConfig:
    """Resolve published config rows into executable dataset configs (only active systems/datasets/rules)."""
    systems = {r["system_id"]: r for r in rows.get("source_system", []) if _truthy(r.get("is_active"))}
    datasets: dict[str, DatasetConfig] = {}
    for d in rows.get("dataset", []):
        if not _truthy(d.get("is_active")) or d.get("system_id") not in systems:
            continue
        ds_id = d["dataset_id"]
        layers = {r["layer"]: dict(r) for r in rows.get("layer_object", []) if r.get("dataset_id") == ds_id}
        cols = []
        for c in sorted((r for r in rows.get("column_map", []) if r.get("dataset_id") == ds_id),
                        key=lambda r: (int(r.get("ordinal") or 0), r["canonical_name"])):
            cols.append(ColumnMap(
                canonical=c["canonical_name"], ordinal=int(c.get("ordinal") or 0), canonical_type=c["canonical_type"],
                is_pk=_truthy(c.get("is_primary_key")), is_bk=_truthy(c.get("is_business_key")),
                nullable=_truthy(c.get("nullable")), compare=_truthy(c.get("compare_values")),
                tolerance=float(c.get("tolerance") or 0.0),
                physical={lyr: c.get(f"{k}_column") for lyr, k in _LAYER_KEY.items()},
                types={lyr: c.get(f"{k}_type") for lyr, k in _LAYER_KEY.items()},
                transforms={lyr: c.get(f"{k}_transform") for lyr, k in _LAYER_KEY.items()},
                description=c.get("description")))
        datasets[ds_id] = DatasetConfig(
            dataset_id=ds_id, system_id=d["system_id"], system_name=systems[d["system_id"]].get("system_name") or d["system_id"],
            business_name=d.get("business_name") or ds_id, domain=d.get("domain"), criticality=d.get("criticality") or "MEDIUM",
            load_type=d.get("load_type") or "FULL", batch_control_object=d.get("batch_control_object"),
            hash_buckets=int(d.get("hash_buckets") or 8), sample_limit=int(d.get("sample_limit") or 5),
            max_attempts=int(d.get("max_attempts") or 2), owner_team=d.get("owner_team"), layers=layers, columns=cols)
    defaults = [r for r in rows.get("rule", []) if r.get("dataset_id") in ("*", None)]
    for ds in datasets.values():
        specific = [r for r in rows.get("rule", []) if r.get("dataset_id") == ds.dataset_id]
        resolved: dict[tuple, Rule] = {}
        for raw in defaults + specific:              # specific rules come last → override defaults
            rule = _rule(raw, ds.dataset_id)
            if _truthy(raw.get("is_active")):
                resolved[rule.override_key] = rule
            else:
                resolved.pop(rule.override_key, None)
        ds.rules = sorted(resolved.values(), key=lambda r: (spec.PAIR_ORDER.index(r.pair), r.check_type, r.rule_id))
        ds.expected = [ExpectedRule(expected_id=r["expected_id"], pair=r["layer_pair"], kind=r["kind"],
                                    side=r.get("side") or "LEFT", params=parse_json(r.get("params")),
                                    description=r.get("description") or r["kind"])
                       for r in rows.get("expected_rule", [])
                       if r.get("dataset_id") == ds.dataset_id and _truthy(r.get("is_active"))]
    return ReconConfig(version=version, datasets=datasets)


def _rule(raw: dict, ds_id: str) -> Rule:
    def num(v):
        return None if v is None or v == "" else float(v)
    return Rule(rule_id=raw["rule_id"], dataset_id=ds_id, pair=raw["layer_pair"], check_type=raw["check_type"],
                severity=raw.get("severity") or "MEDIUM", warn=num(raw.get("warn_threshold")),
                fail=num(raw.get("fail_threshold")), unit=raw.get("threshold_unit") or "ABS",
                params=parse_json(raw.get("params")), description=raw.get("description"))
