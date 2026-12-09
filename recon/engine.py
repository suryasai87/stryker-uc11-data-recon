"""PySpark reconciliation engine — generic functions that work for every configured dataset and layer pair.

Nothing here knows about SAP, Salesforce, Oracle, JDE or ADLS: every source-specific fact (object names, column
names per layer, types, normalisations, keys, windows, expected differences, thresholds) arrives through
``recon.config.DatasetConfig``. Onboarding a table therefore means inserting config rows, never editing this file.

Flow of one unit (dataset × layer pair):
  1. load both layer objects (UC table or /Volumes files), project them to canonical columns (normalised + cast with
     try_cast) plus technical aliases _batch/_wm/_op/_ord, and apply the reconciliation window (batch ids or
     watermark range → partition / cluster pruning);
  2. exclude in-flight keys (changed in the source after the extraction watermark);
  3. derive the EXPECTED right side from the left by applying the configured expected differences (FILTER, DEDUPE,
     CDC_DELETE, REJECTS) and normalise the right side with RIGHT-side rules (e.g. collapse a CDC log);
  4. run the resolved checks (counts, schema, types, keys, nulls, hash buckets, column values, duplicates), grade
     them against the rule thresholds and attach findings, samples and a root-cause sentence.
"""
from __future__ import annotations

import json
import re
import time
import traceback
from dataclasses import dataclass, field
from functools import reduce
from typing import Any, Callable

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window as W

from recon import rootcause, spec
from recon.config import ColumnMap, DatasetConfig, ExpectedRule, Rule, parse_json
from recon.window import Window, layer_predicate, sql_in

DEFAULT_TECH = r"^_"
NUMERIC = ("decimal", "double", "float", "int", "bigint", "smallint", "tinyint")
q = spec.quote_ident


# ====================================================================================================================
# Layer loading + canonical projection
# ====================================================================================================================


@dataclass
class Layer:
    name: str
    obj: dict
    raw: DataFrame
    columns: list[tuple[str, str]]
    canon_full: DataFrame
    canon: DataFrame
    present: set[str]
    has: set[str]
    predicate: str | None

    @property
    def object_name(self) -> str:
        return self.obj.get("object_name") or self.name


def read_object(spark: SparkSession, obj: dict) -> DataFrame:
    if obj.get("object_type") == "FILES":
        reader = spark.read.format(obj.get("file_format") or "csv")
        for k, v in parse_json(obj.get("file_options")).items():
            reader = reader.option(k, str(v))
        df = reader.load(obj["object_name"])
    else:
        df = spark.table(obj["object_name"])
    if obj.get("row_filter"):
        df = df.filter(obj["row_filter"])
    return df


def load_layer(spark: SparkSession, ds: DatasetConfig, layer: str, window: Window) -> Layer:
    obj = ds.layers[layer]
    raw = read_object(spark, obj)
    columns = [(f.name, f.dataType.simpleString()) for f in raw.schema.fields]
    actual = {n.lower(): n for n, _ in columns}
    exprs: list[str] = []
    present: set[str] = set()
    for cm in ds.columns_in(layer):
        real = actual.get(str(cm.physical[layer]).lower())
        if real is not None:
            inner = spec.transform_sql(cm.transforms.get(layer), q(real))
            present.add(cm.canonical)
        else:
            inner = "NULL"
        exprs.append(f"try_cast({inner} AS {cm.canonical_type}) AS {q(cm.canonical)}")
    has: set[str] = set()
    for alias, key in (("_batch", "batch_column"), ("_op", "cdc_op_column"), ("_ord", "order_column")):
        name = obj.get(key)
        real = actual.get(name.lower()) if name else None
        if real:
            exprs.append(f"{q(real)} AS {alias}" if alias == "_ord" else f"CAST({q(real)} AS STRING) AS {alias}")
            has.add(alias)
    wm = obj.get("watermark_column")
    real_wm = actual.get(wm.lower()) if wm else None
    if real_wm:
        exprs.append(f"try_cast({spec.transform_sql(obj.get('watermark_transform'), q(real_wm))} AS TIMESTAMP) AS _wm")
        has.add("_wm")
    canon_full = raw.selectExpr(*exprs)
    pred = layer_predicate(window, "_batch" in has, "_wm" in has)
    canon = canon_full.filter(pred) if pred else canon_full
    return Layer(layer, obj, raw, columns, canon_full, canon, present, has, pred)


def key_str(keys: list[str], prefix: str = "") -> Any:
    return F.concat_ws("|", *[F.coalesce(F.col(f"{prefix}{k}").cast("string"), F.lit("∅")) for k in keys])


def _renamed_keys(df: DataFrame, keys: list[str], tag: str) -> DataFrame:
    return df.select(*[F.col(k).alias(f"__{tag}{i}") for i, k in enumerate(keys)]).distinct()


def anti_join_keys(df: DataFrame, keys_df: DataFrame, keys: list[str]) -> DataFrame:
    """df rows whose keys (null-safe) are not in keys_df (keys_df has the same key columns)."""
    rk = _renamed_keys(keys_df, keys, "ak")
    cond = reduce(lambda a, b: a & b, [F.col(k).eqNullSafe(F.col(f"__ak{i}")) for i, k in enumerate(keys)])
    return df.join(rk, on=cond, how="left_anti")


def semi_join_keys(df: DataFrame, keys_df: DataFrame, keys: list[str]) -> DataFrame:
    rk = _renamed_keys(keys_df, keys, "sk")
    cond = reduce(lambda a, b: a & b, [F.col(k).eqNullSafe(F.col(f"__sk{i}")) for i, k in enumerate(keys)])
    return df.join(rk, on=cond, how="left_semi")


# ====================================================================================================================
# Expected differences
# ====================================================================================================================


def _keys_param(ds: DatasetConfig, value: Any) -> list[str]:
    if isinstance(value, list) and value:
        return [str(v) for v in value]
    if str(value or "PRIMARY").upper() == "BUSINESS":
        return ds.bk()
    return ds.pk()


def _referenced_missing(predicate: str, ds: DatasetConfig, frame_cols: list[str]) -> list[str]:
    names = {c.canonical for c in ds.columns}
    used = {t for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", predicate) if t in names}
    return sorted(u for u in used if u not in frame_cols)


def latest_per_key(frame: DataFrame, keys: list[str], order: str) -> DataFrame:
    w = W.partitionBy(*keys).orderBy(F.col(order).desc_nulls_last())
    return frame.withColumn("__rn", F.row_number().over(w)).filter("__rn = 1").drop("__rn")


def apply_expected(spark: SparkSession, ds: DatasetConfig, frame: DataFrame, rules: list[ExpectedRule],
                   window: Window, side: str) -> tuple[DataFrame, list[dict], dict]:
    """Apply expected-difference rules in order; returns (frame, explanations, extras such as reject counts)."""
    cur = frame
    n_cur = cur.count() if rules else None
    expl: list[dict] = []
    extras: dict[str, Any] = {}
    for r in rules:
        if r.side != side or r.kind == "IGNORE_COLUMNS":
            continue
        cols = cur.columns
        nxt: DataFrame | None = None
        note = None
        if r.kind == "FILTER":
            pred = str(r.params.get("predicate") or "")
            missing = _referenced_missing(pred, ds, cols)
            if missing:
                note = f"not applicable on this side (no {', '.join(missing)})"
            else:
                nxt = cur.filter(f"NOT coalesce(({pred}), false)")
        elif r.kind == "DEDUPE":
            keys = _keys_param(ds, r.params.get("keys"))
            order = r.params.get("order_by") or "_ord"
            if order not in cols or any(k not in cols for k in keys):
                note = f"not applicable on this side (no {order})"
            else:
                nxt = latest_per_key(cur, keys, order)
        elif r.kind == "CDC_DELETE":
            keys = ds.pk()
            order = r.params.get("order_by") or "_ord"
            vals = [str(v) for v in (r.params.get("delete_values") or ["D"])]
            if "_op" not in cols or order not in cols:
                note = "not applicable on this side (no change-log operation column)"
            else:
                deleted = latest_per_key(cur, keys, order).filter(F.col("_op").isin(vals)).select(*keys)
                nxt = anti_join_keys(cur.filter(~F.col("_op").isin(vals) | F.col("_op").isNull()), deleted, keys)
        elif r.kind == "REJECTS":
            rej = spark.table(str(r.params["object"]))
            bcol = r.params.get("batch_column") or "_batch_id"
            if window.batches is not None and bcol in rej.columns:
                rej = rej.filter(F.col(bcol).isin(window.batches))
            rejected = rej.count()
            layer = str(r.params.get("layer") or "LANDING")
            actual = {c.lower(): c for c in rej.columns}
            key_exprs = []
            for k in ds.pk():
                cm = next(c for c in ds.columns if c.canonical == k)
                phys = actual.get(str(cm.physical.get(layer) or k).lower())
                inner = spec.transform_sql(cm.transforms.get(layer), q(phys)) if phys else "NULL"
                key_exprs.append(f"try_cast({inner} AS {cm.canonical_type}) AS {q(k)}")
            rk = rej.selectExpr(*key_exprs)
            nxt = anti_join_keys(cur, rk, ds.pk())
            base = frame.count()
            extras["rejected_count"] = extras.get("rejected_count", 0) + rejected
            extras["rejected_pct"] = round(100.0 * extras["rejected_count"] / base, 2) if base else 0.0
            if r.params.get("max_reject_pct") is not None:
                extras["max_reject_pct"] = float(r.params["max_reject_pct"])
        if nxt is None:
            expl.append({"id": r.expected_id, "kind": r.kind, "side": side, "removed": 0, "effect": None,
                         "note": note, "description": r.description})
            continue
        n_next = nxt.count()
        removed = (n_cur or 0) - n_next
        expl.append({"id": r.expected_id, "kind": r.kind, "side": side, "removed": removed,
                     "effect": f"removed {removed:,} row(s)" if side == "LEFT" else f"collapsed {removed:,} row(s)",
                     "note": None, "description": r.description})
        cur, n_cur = nxt, n_next
    return cur, expl, extras


# ====================================================================================================================
# Unit context
# ====================================================================================================================


@dataclass
class Outcome:
    status: str
    classification: str
    observed: float
    metrics: dict
    findings: list[dict] = field(default_factory=list)
    samples: list[dict] = field(default_factory=list)
    root_cause: str = ""


class Unit:
    """Everything one dataset × layer-pair evaluation needs, with lazily computed, shared intermediate results."""

    def __init__(self, spark: SparkSession, ds: DatasetConfig, pair: str, window: Window):
        self.spark, self.ds, self.pair_code, self.window = spark, ds, pair, window
        self.pair = spec.PAIRS[pair]
        self.left = load_layer(spark, ds, self.pair.left, window)
        self.right = load_layer(spark, ds, self.pair.right, window) if self.pair.right else None
        self.keys = ds.pk()
        self.cache: dict[str, Any] = {}
        self.label = f"{ds.dataset_id} {self.pair.label}"
        self.in_flight = 0
        self.lc, self.rc = self.left.canon, None
        self.expected = self.right2 = None
        self.expl_left, self.expl_right, self.extras = [], [], {}
        if self.right is None:
            return
        lc, rc = self.left.canon, self.right.canon
        if self.pair.left == "SOURCE" and "_wm" in self.left.has and window.wm_to:
            inflight = self.left.canon_full.filter(f"_wm > timestamp'{window.wm_to}'").select(*self.keys).distinct()
            self.in_flight = inflight.count()
            if self.in_flight:
                rc = anti_join_keys(rc, inflight, self.keys)
        rules = ds.expected_for(pair)
        self.expected, self.expl_left, self.extras = apply_expected(spark, ds, lc, rules, window, "LEFT")
        self.right2, self.expl_right, extras_r = apply_expected(spark, ds, rc, rules, window, "RIGHT")
        self.extras.update(extras_r)
        self.lc, self.rc = lc, rc

    # -- counts --------------------------------------------------------------------------------------------------
    def n(self, name: str) -> int:
        if name not in self.cache:
            frame = {"left": self.lc, "right": self.rc, "expected": self.expected, "right2": self.right2,
                     "left_total": self.left.canon_full,
                     "right_total": self.right.canon_full if self.right else None}[name]
            self.cache[name] = int(frame.count())
        return self.cache[name]

    def unique(self, which: str) -> bool:
        key = f"unique_{which}"
        if key not in self.cache:
            frame = self.expected if which == "expected" else self.right2
            self.cache[key] = frame.select(*self.keys).distinct().count() == self.n(which)
        return self.cache[key]

    def join_keys(self) -> list[str]:
        both_batch = "_batch" in self.expected.columns and "_batch" in self.right2.columns
        if both_batch and not (self.unique("expected") and self.unique("right2")):
            return self.keys + ["_batch"]
        return list(self.keys)

    def common_columns(self, compare_only: bool) -> list[ColumnMap]:
        out = []
        for cm in self.ds.columns:
            if cm.is_pk or (compare_only and not cm.compare):
                continue
            if cm.canonical in self.left.present and self.right and cm.canonical in self.right.present:
                out.append(cm)
        return out

    def joined(self, cols: list[ColumnMap], buckets: list[int] | None = None) -> DataFrame:
        jk = self.join_keys()
        lsel = [F.col(k).alias(f"__lk{i}") for i, k in enumerate(jk)] + [F.col(c.canonical).alias(f"l__{c.canonical}") for c in cols]
        rsel = [F.col(k).alias(f"__rk{i}") for i, k in enumerate(jk)] + [F.col(c.canonical).alias(f"r__{c.canonical}") for c in cols]
        if "_batch" in self.expected.columns:
            lsel.append(F.col("_batch").alias("l___batch"))
        lf, rf = self.expected, self.right2
        if buckets is not None:
            nb = self.ds.hash_buckets
            lf = lf.filter(F.pmod(F.xxhash64(key_str(self.keys)), F.lit(nb)).isin(buckets))
            rf = rf.filter(F.pmod(F.xxhash64(key_str(self.keys)), F.lit(nb)).isin(buckets))
        cond = reduce(lambda a, b: a & b, [F.col(f"__lk{i}").eqNullSafe(F.col(f"__rk{i}")) for i in range(len(jk))])
        j = lf.select(*lsel).join(rf.select(*rsel), on=cond, how="inner")
        return j.withColumn("__key", key_str([f"__lk{i}" for i in range(len(self.keys))]))


def _mismatch(cm: ColumnMap) -> Any:
    lcol, rcol = F.col(f"l__{cm.canonical}"), F.col(f"r__{cm.canonical}")
    differs = ~lcol.eqNullSafe(rcol)
    if cm.tolerance and spec.norm_type(cm.canonical_type).startswith(NUMERIC):
        within = lcol.isNotNull() & rcol.isNotNull() & (F.abs(lcol - rcol) <= F.lit(cm.tolerance))
        return differs & ~within
    return differs


def _graded(rule: Rule, count: float, base: float) -> tuple[str, float]:
    obs = spec.observed_value(count, base, rule.unit)
    return spec.grade(obs, rule.warn, rule.fail), obs


def _sev_level(params: dict, key: str, default: str) -> str:
    return str((params.get("severity_map") or {}).get(key) or default).upper()


# ====================================================================================================================
# Checks
# ====================================================================================================================


def check_row_count(u: Unit, rule: Rule) -> Outcome:
    left, right, expected, right2 = u.n("left"), u.n("right"), u.n("expected"), u.n("right2")
    expected_right = expected + (right - right2)
    unexplained = right - expected_right
    status, obs = _graded(rule, abs(unexplained), left)
    explanations = [e for e in u.expl_left + u.expl_right]
    m = {"left_count": left, "right_count": right, "expected_right_count": expected_right,
         "unexplained_diff": unexplained, "raw_diff": right - left, "explanations": explanations,
         "in_flight_excluded": u.in_flight, "window": u.window.as_dict()}
    if "rejected_count" in u.extras:
        m.update({k: u.extras[k] for k in ("rejected_count", "rejected_pct", "max_reject_pct") if k in u.extras})
        if u.extras.get("max_reject_pct") is not None and u.extras["rejected_pct"] > u.extras["max_reject_pct"]:
            status = spec.worst([status, "WARNING"])
    cls = "MATCH" if right == left and not unexplained else ("EXPECTED_DIFFERENCE" if not unexplained else "DISCREPANCY")
    if status == "WARNING" and not unexplained:
        cls = "EXPECTED_DIFFERENCE"
    return Outcome(status, cls, obs, m, root_cause=rootcause.row_count(u.label, m, status))


def check_key_recon(u: Unit, rule: Rule) -> Outcome:
    keys = u.keys
    ek, rk = u.expected.select(*keys).distinct(), u.right2.select(*keys).distinct()
    missing = anti_join_keys(u.expected, rk, keys)
    extra = anti_join_keys(u.right2, ek, keys)
    n_missing = missing.select(*keys).distinct().count()
    n_extra = extra.select(*keys).distinct().count()
    limit = u.ds.sample_limit
    samples: list[dict] = []
    m: dict[str, Any] = {"left_keys": ek.count(), "right_keys": rk.count(), "missing_count": n_missing,
                         "extra_count": n_extra, "rejected_count": u.extras.get("rejected_count", 0)}
    if n_missing:
        has_b = "_batch" in u.expected.columns
        rows = missing.select(key_str(keys).alias("k"), (F.col("_batch") if has_b else F.lit(None)).alias("b")) \
            .distinct().orderBy("k").limit(limit).collect()
        m["missing_samples"] = [r["k"] for r in rows]
        samples += [{"check_type": "KEY_RECON", "issue": "MISSING_ON_RIGHT", "record_key": r["k"], "batch_id": r["b"]}
                    for r in rows]
        if has_b:
            m["missing_by_batch"] = {str(r["_batch"]): int(r["count"]) for r in
                                     missing.groupBy("_batch").count().collect()}
    if n_extra:
        has_b = "_batch" in u.right2.columns
        rows = extra.select(key_str(keys).alias("k"), (F.col("_batch") if has_b else F.lit(None)).alias("b")) \
            .distinct().orderBy("k").limit(limit).collect()
        m["extra_samples"] = [r["k"] for r in rows]
        samples += [{"check_type": "KEY_RECON", "issue": "EXTRA_ON_RIGHT", "record_key": r["k"], "batch_id": r["b"]}
                    for r in rows]
        removed_by_rules = anti_join_keys(u.lc, ek, keys).select(*keys).distinct()
        m["extra_removed_by_expected_rule"] = semi_join_keys(extra.select(*keys).distinct(), removed_by_rules, keys).count()
    status, obs = _graded(rule, n_missing + n_extra, m["left_keys"])
    cls = "DISCREPANCY" if (n_missing or n_extra) else ("EXPECTED_DIFFERENCE" if m["rejected_count"] else "MATCH")
    return Outcome(status, cls, obs, m, samples=samples, root_cause=rootcause.key_recon(u.label, m))


def _schema_findings(u: Unit, layer: Layer, ignore: set[str], params: dict) -> list[dict]:
    ds = u.ds
    expected = {str(cm.physical[layer.name]): cm for cm in ds.columns_in(layer.name)}
    tech = re.compile(layer.obj.get("technical_columns") or DEFAULT_TECH)
    role = {str(layer.obj.get(k)).lower() for k in ("batch_column", "watermark_column", "cdc_op_column", "order_column")
            if layer.obj.get(k)}
    actual = [n for n, _ in layer.columns]
    actual_lower = {n.lower(): n for n in actual}
    expected_lower = {p.lower() for p in expected}
    out = []
    for phys, cm in expected.items():
        if phys in actual:
            continue
        real = actual_lower.get(phys.lower())
        if real is not None:
            out.append({"column_name": cm.canonical, "finding": "CASE_ONLY",
                        "level": "EXPECTED" if phys in ignore else _sev_level(params, "CASE_ONLY", "WARNING"),
                        "object_name": layer.object_name, "left_value": phys, "right_value": real, "affected": None,
                        "detail": "column name differs only by case"})
        else:
            required = cm.is_pk or not cm.nullable
            lvl = _sev_level(params, "MISSING_REQUIRED" if required else "MISSING_OPTIONAL",
                             "FAIL" if required else "WARNING")
            out.append({"column_name": phys, "finding": "MISSING", "level": "EXPECTED" if phys in ignore else lvl,
                        "object_name": layer.object_name, "left_value": phys, "right_value": None, "affected": None,
                        "detail": f"mapped as {cm.canonical}; {'required' if required else 'optional'}"})
    for n in actual:
        if n.lower() in expected_lower or tech.search(n) or n.lower() in role:
            continue
        out.append({"column_name": n, "finding": "ADDITIONAL",
                    "level": "EXPECTED" if n in ignore else _sev_level(params, "ADDITIONAL", "WARNING"),
                    "object_name": layer.object_name, "left_value": None, "right_value": n, "affected": None,
                    "detail": "physical column not in the mapping (schema evolution)"})
    return out


def _ignored(u: Unit) -> set[str]:
    out: set[str] = set()
    for e in u.ds.expected:
        if e.kind == "IGNORE_COLUMNS" and e.pair == u.pair_code:
            out |= {str(c) for c in (e.params.get("columns") or [])}
    return out


def check_schema(u: Unit, rule: Rule) -> Outcome:
    ignore = _ignored(u)
    findings = []
    if u.pair.left == "SOURCE":
        findings += _schema_findings(u, u.left, ignore, rule.params)
    findings += _schema_findings(u, u.right, ignore, rule.params)
    levels = [f["level"] for f in findings if f["level"] in ("WARNING", "FAIL")]
    status = spec.worst(["PASS"] + levels)
    bad = len(levels)
    cls = "DISCREPANCY" if bad else ("EXPECTED_DIFFERENCE" if findings else "MATCH")
    m = {"findings": len(findings), "case_only": sum(f["finding"] == "CASE_ONLY" for f in findings),
         "missing": sum(f["finding"] == "MISSING" for f in findings),
         "additional": sum(f["finding"] == "ADDITIONAL" for f in findings),
         "left_columns": len(u.left.columns), "right_columns": len(u.right.columns)}
    return Outcome(status, cls, float(bad), m, findings, root_cause=rootcause.schema(u.label, findings))


def check_data_type(u: Unit, rule: Rule) -> Outcome:
    findings = []
    layers = [u.left, u.right] if u.pair.left == "SOURCE" else [u.right]
    checked = 0
    for layer in layers:
        actual = {n.lower(): t for n, t in layer.columns}
        for cm in u.ds.columns_in(layer.name):
            t = actual.get(str(cm.physical[layer.name]).lower())
            exp = cm.types.get(layer.name)
            if t is None or not exp:
                continue
            checked += 1
            verdict = spec.compare_types(exp, t)
            if verdict == "MATCH":
                continue
            lvl = _sev_level(rule.params, verdict, "WARNING" if verdict == "WIDENING" else "FAIL")
            findings.append({"column_name": cm.physical[layer.name], "finding": f"TYPE_{verdict}", "level": lvl,
                             "object_name": layer.object_name, "left_value": spec.norm_type(exp),
                             "right_value": spec.norm_type(t), "affected": None,
                             "detail": f"canonical {cm.canonical} ({cm.canonical_type})"})
    levels = [f["level"] for f in findings if f["level"] in ("WARNING", "FAIL")]
    status = spec.worst(["PASS"] + levels)
    m = {"columns_checked": checked, "mismatches": len(findings),
         "incompatible": sum(f["finding"] == "TYPE_INCOMPATIBLE" for f in findings),
         "widening": sum(f["finding"] == "TYPE_WIDENING" for f in findings)}
    return Outcome(status, "DISCREPANCY" if levels else "MATCH", float(len(levels)), m, findings,
                   root_cause=rootcause.data_type(u.label, findings))


def check_null_profile(u: Unit, rule: Rule) -> Outcome:
    cols = u.common_columns(compare_only=False)
    if not cols:
        return Outcome("PASS", "MATCH", 0.0, {"columns": 0}, root_cause=f"{u.label}: no common columns to profile.")
    j = u.joined(cols)
    aggs = [F.count(F.lit(1)).alias("__joined")]
    aggs += [F.sum(F.when(F.col(f"l__{c.canonical}").isNotNull() & F.col(f"r__{c.canonical}").isNull(), 1)
                   .otherwise(0)).alias(f"i__{c.canonical}") for c in cols]
    aggs += [F.sum(F.when(F.col(f"r__{c.canonical}").isNull(), 1).otherwise(0)).alias(f"n__{c.canonical}") for c in cols]
    row = j.agg(*aggs).collect()[0]
    findings, samples, total = [], [], 0
    for c in cols:
        introduced = int(row[f"i__{c.canonical}"] or 0)
        total += introduced
        if introduced:
            findings.append({"column_name": c.canonical, "finding": "NULLS_INTRODUCED", "level": "FAIL",
                             "object_name": u.right.object_name, "left_value": "populated", "right_value": "NULL",
                             "affected": introduced, "detail": f"{int(row[f'n__{c.canonical}'] or 0)} NULLs on the right in total"})
            rows = j.filter(F.col(f"l__{c.canonical}").isNotNull() & F.col(f"r__{c.canonical}").isNull()) \
                .select("__key", F.col(f"l__{c.canonical}").cast("string").alias("lv")).orderBy("__key") \
                .limit(u.ds.sample_limit).collect()
            samples += [{"check_type": "NULL_PROFILE", "issue": "NULL_INTRODUCED", "record_key": r["__key"],
                         "column_name": c.canonical, "left_value": r["lv"], "right_value": None} for r in rows]
    joined = int(row["__joined"] or 0)
    status, obs = _graded(rule, total, joined)
    for f in findings:
        f["level"] = status if status != "PASS" else "INFO"
    m = {"joined_rows": joined, "columns": len(cols), "nulls_introduced": total,
         "null_counts_right": {c.canonical: int(row[f"n__{c.canonical}"] or 0) for c in cols}}
    return Outcome(status, "DISCREPANCY" if total else "MATCH", obs, m, findings, samples,
                   rootcause.nulls_introduced(u.label, findings))


def _row_hash(cols: list[ColumnMap]) -> Any:
    return F.sha2(F.concat_ws("||", *[F.coalesce(F.col(c.canonical).cast("string"), F.lit("∅")) for c in cols]), 256)


def check_hash_recon(u: Unit, rule: Rule) -> Outcome:
    cols = [c for c in u.ds.columns if c.compare and not c.is_pk
            and c.canonical in u.expected.columns and c.canonical in u.right2.columns]
    nb = int(rule.params.get("buckets") or u.ds.hash_buckets)

    def hashed(df: DataFrame) -> DataFrame:
        k = key_str(u.keys)
        return df.select(k.alias("__key"), _row_hash(cols).alias("__h"), F.pmod(F.xxhash64(k), F.lit(nb)).alias("__b"))

    hl, hr = hashed(u.expected), hashed(u.right2)

    def bucket_agg(h: DataFrame) -> dict[int, tuple]:
        rows = h.groupBy("__b").agg(
            F.count(F.lit(1)).alias("n"),
            F.sum(F.conv(F.substring("__h", 1, 8), 16, 10).cast("bigint")).alias("s1"),
            F.sum(F.conv(F.substring("__h", 9, 8), 16, 10).cast("bigint")).alias("s2")).collect()
        return {int(r["__b"]): (int(r["n"]), int(r["s1"] or 0), int(r["s2"] or 0)) for r in rows}

    al, ar = bucket_agg(hl), bucket_agg(hr)
    mism = sorted(b for b in set(al) | set(ar) if al.get(b) != ar.get(b))
    u.cache["hash_mismatch_buckets"] = mism
    total = sum(v[0] for v in al.values())
    m: dict[str, Any] = {"buckets": nb, "mismatched_buckets": len(mism), "left_rows": total,
                         "right_rows": sum(v[0] for v in ar.values()), "columns_hashed": [c.canonical for c in cols],
                         "mismatched_rows": 0, "missing_rows": 0, "duplicate_keys": 0, "drilldown_pct": 0.0}
    samples = []
    if mism:
        def per_key(h: DataFrame, tag: str) -> DataFrame:
            return h.filter(F.col("__b").isin(mism)).groupBy("__key").agg(
                F.count(F.lit(1)).alias(f"{tag}n"), F.sort_array(F.collect_list("__h")).alias(f"{tag}h"))
        dl, dr = per_key(hl, "l"), per_key(hr, "r").withColumnRenamed("__key", "__rkey")
        j = dl.join(dr, F.col("__key") == F.col("__rkey"), "full_outer")
        j = j.withColumn("__k", F.coalesce("__key", "__rkey"))
        both = F.col("lh").isNotNull() & F.col("rh").isNotNull()
        same_set = F.array_distinct("lh") == F.array_distinct("rh")
        diff = j.filter(both & ~same_set)
        dups = j.filter(both & same_set & (F.col("ln") != F.col("rn")))
        miss = j.filter(F.col("lh").isNull() | F.col("rh").isNull())
        m["mismatched_rows"] = diff.count()
        m["duplicate_keys"] = dups.count()
        m["missing_rows"] = miss.count()
        for r in dups.select("__k", "ln", "rn").orderBy("__k").limit(u.ds.sample_limit).collect():
            samples.append({"check_type": "HASH_RECON", "issue": "DUPLICATE_ON_RIGHT" if r["rn"] > r["ln"] else
                            "DUPLICATE_ON_LEFT", "record_key": r["__k"], "left_value": f"{r['ln']} row(s)",
                            "right_value": f"{r['rn']} row(s)"})
        drill = sum(al.get(b, (0,))[0] for b in mism)
        m["drilldown_pct"] = round(100.0 * drill / total, 1) if total else 0.0
        for r in diff.select("__k").orderBy("__k").limit(u.ds.sample_limit).collect():
            samples.append({"check_type": "HASH_RECON", "issue": "HASH_MISMATCH", "record_key": r["__k"]})
    bad = m["mismatched_rows"] + m["missing_rows"] + m.get("duplicate_keys", 0)
    status, obs = _graded(rule, bad, total)
    cls = "DISCREPANCY" if bad else "MATCH"
    return Outcome(status, cls, obs, m, samples=samples, root_cause=rootcause.hash_recon(u.label, m))


def check_column_value(u: Unit, rule: Rule) -> Outcome:
    cols = u.common_columns(compare_only=True)
    cols = [c for c in cols if c.canonical in u.expected.columns and c.canonical in u.right2.columns]
    if not cols:
        return Outcome("PASS", "MATCH", 0.0, {"columns": 0}, root_cause=f"{u.label}: no compare columns configured.")
    buckets = None
    scope = "all joined rows"
    if rule.params.get("use_hash_prefilter") and "hash_mismatch_buckets" in u.cache:
        buckets = u.cache["hash_mismatch_buckets"]
        scope = f"{len(buckets)} of {u.ds.hash_buckets} hash buckets that differ"
        if not buckets:
            m = {"joined_rows": u.n("expected"), "mismatched_rows": 0, "columns": len(cols), "scope": scope,
                 "per_column": {}}
            return Outcome("PASS", "MATCH", 0.0, m, root_cause=rootcause.column_value(u.label, m, []))
    j = u.joined(cols, buckets)
    flags = {c.canonical: _mismatch(c) for c in cols}
    any_flag = reduce(lambda a, b: a | b, flags.values())
    aggs = [F.count(F.lit(1)).alias("__joined"), F.sum(F.when(any_flag, 1).otherwise(0)).alias("__bad")]
    aggs += [F.sum(F.when(f, 1).otherwise(0)).alias(f"m__{c}") for c, f in flags.items()]
    row = j.agg(*aggs).collect()[0]
    joined = u.n("expected") if buckets is not None else int(row["__joined"] or 0)
    bad = int(row["__bad"] or 0)
    findings, samples = [], []
    for c in cols:
        cnt = int(row[f"m__{c.canonical}"] or 0)
        if not cnt:
            continue
        rows = j.filter(flags[c.canonical]).select(
            "__key", F.col(f"l__{c.canonical}").cast("string").alias("lv"),
            F.col(f"r__{c.canonical}").cast("string").alias("rv"),
            (F.col("l___batch") if "l___batch" in j.columns else F.lit(None)).alias("b")) \
            .orderBy("__key").limit(max(u.ds.sample_limit, 25)).collect()
        pattern = rootcause.analyse_pairs([(r["lv"], r["rv"]) for r in rows])
        findings.append({"column_name": c.canonical, "finding": "VALUE_MISMATCH", "level": "FAIL",
                         "object_name": u.right.object_name, "left_value": rows[0]["lv"] if rows else None,
                         "right_value": rows[0]["rv"] if rows else None, "affected": cnt, "detail": pattern})
        samples += [{"check_type": "COLUMN_VALUE", "issue": "VALUE_MISMATCH", "record_key": r["__key"],
                     "column_name": c.canonical, "left_value": r["lv"], "right_value": r["rv"], "batch_id": r["b"]}
                    for r in rows[:u.ds.sample_limit]]
    status, obs = _graded(rule, bad, joined)
    for f in findings:
        f["level"] = status if status != "PASS" else "INFO"
    m = {"joined_rows": joined, "mismatched_rows": bad, "columns": len(cols), "scope": scope,
         "per_column": {f["column_name"]: f["affected"] for f in findings}}
    return Outcome(status, "DISCREPANCY" if bad else "MATCH", obs, m, findings, samples,
                   rootcause.column_value(u.label, m, findings))


def _dq_frame(u: Unit, rule: Rule) -> DataFrame:
    return u.left.canon_full if str(rule.params.get("scope") or "FULL").upper() == "FULL" else u.left.canon


def check_null_check(u: Unit, rule: Rule) -> Outcome:
    frame = _dq_frame(u, rule)
    cols = [c for c in u.ds.columns_in("SILVER") if not c.nullable and c.canonical in u.left.present]
    if not cols:
        return Outcome("PASS", "MATCH", 0.0, {"columns": 0}, root_cause="Silver: no mandatory columns configured.")
    row = frame.agg(F.count(F.lit(1)).alias("__n"), *[F.sum(F.when(F.col(c.canonical).isNull(), 1).otherwise(0))
                                                     .alias(c.canonical) for c in cols]).collect()[0]
    findings, total = [], 0
    for c in cols:
        cnt = int(row[c.canonical] or 0)
        total += cnt
        if cnt:
            findings.append({"column_name": c.canonical, "finding": "NULLS", "level": "FAIL",
                             "object_name": u.left.object_name, "left_value": "NOT NULL", "right_value": "NULL",
                             "affected": cnt, "detail": "mandatory column"})
    status, obs = _graded(rule, total, int(row["__n"] or 0))
    for f in findings:
        f["level"] = status if status != "PASS" else "INFO"
    m = {"rows": int(row["__n"] or 0), "columns": len(cols), "null_cells": total}
    return Outcome(status, "DISCREPANCY" if total else "MATCH", obs, m, findings,
                   root_cause=rootcause.null_check(m, findings))


def check_duplicates(u: Unit, rule: Rule, exact: bool) -> Outcome:
    frame = _dq_frame(u, rule)
    business = [c.canonical for c in u.ds.columns_in("SILVER") if c.canonical in u.left.present]
    if exact:
        keys, key_type = business, "EXACT"
    else:
        key_type = "COLUMNS" if rule.params.get("columns") else str(rule.params.get("key_type") or "PRIMARY").upper()
        keys = _keys_param(u.ds, rule.params.get("columns") or rule.params.get("key_type"))
    has_b = "_batch" in frame.columns
    aggs = [F.count(F.lit(1)).alias("__n"), F.collect_set(key_str(u.keys)).alias("__ids")]
    if has_b:
        aggs.append(F.collect_set("_batch").alias("__batches"))
    groups = frame.groupBy(*keys).agg(*aggs).filter("__n > 1")
    stats = groups.agg(F.count(F.lit(1)).alias("g"), F.sum(F.col("__n") - 1).alias("s")).collect()[0]
    n_groups, surplus = int(stats["g"] or 0), int(stats["s"] or 0)
    rows_total = frame.count()
    samples, sample_keys, batches = [], [], set()
    if n_groups:
        sel = [key_str(keys).alias("__gk"), "__n", "__ids"] + (["__batches"] if has_b else [])
        for r in groups.select(*sel).orderBy("__gk").limit(u.ds.sample_limit).collect():
            sample_keys.append(r["__gk"])
            bs = sorted(r["__batches"]) if has_b and r["__batches"] else []
            batches |= set(bs)
            samples.append({"check_type": "DUPLICATE_EXACT" if exact else "DUPLICATE_KEY", "issue": "DUPLICATE",
                            "record_key": r["__gk"], "column_name": ",".join(keys)[:200],
                            "left_value": f"{r['__n']} rows", "right_value": "; ".join(sorted(r["__ids"]))[:300],
                            "batch_id": ",".join(bs) or None})
    status, obs = _graded(rule, surplus, rows_total)
    m = {"rows": rows_total, "duplicate_groups": n_groups, "surplus_rows": surplus, "key_columns": keys,
         "key_type": key_type, "samples": sample_keys, "batches": sorted(batches)}
    findings = [{"column_name": ",".join(keys)[:200], "finding": "DUPLICATES", "level": status,
                 "object_name": u.left.object_name, "left_value": None, "right_value": None, "affected": surplus,
                 "detail": f"{n_groups} group(s)"}] if n_groups else []
    return Outcome(status, "DISCREPANCY" if n_groups else "MATCH", obs, m, findings, samples,
                   rootcause.duplicates("EXACT" if exact else key_type, m))


CHECKS: dict[str, Callable[[Unit, Rule], Outcome]] = {
    "ROW_COUNT": check_row_count,
    "KEY_RECON": check_key_recon,
    "SCHEMA": check_schema,
    "DATA_TYPE": check_data_type,
    "NULL_PROFILE": check_null_profile,
    "HASH_RECON": check_hash_recon,
    "COLUMN_VALUE": check_column_value,
    "NULL_CHECK": check_null_check,
    "DUPLICATE_EXACT": lambda u, r: check_duplicates(u, r, True),
    "DUPLICATE_KEY": lambda u, r: check_duplicates(u, r, False),
}
# HASH_RECON runs before COLUMN_VALUE so the column comparison can be restricted to differing buckets.
CHECK_ORDER = ("ROW_COUNT", "SCHEMA", "DATA_TYPE", "KEY_RECON", "NULL_PROFILE", "HASH_RECON", "COLUMN_VALUE",
               "NULL_CHECK", "DUPLICATE_EXACT", "DUPLICATE_KEY")


# ====================================================================================================================
# Unit evaluation with retries + exception isolation
# ====================================================================================================================


def _check_entry(rule: Rule, o: Outcome, ms: int) -> dict:
    return {"check_type": rule.check_type, "rule_id": rule.rule_id, "severity": rule.severity, "status": o.status,
            "classification": o.classification, "observed": float(o.observed), "warn_threshold": rule.warn,
            "fail_threshold": rule.fail, "threshold_unit": rule.unit,
            "metrics_json": json.dumps(o.metrics, default=str, sort_keys=True)[:30000], "root_cause": o.root_cause,
            "duration_ms": ms, "findings": o.findings[:50]}


def evaluate_unit(spark: SparkSession, ds: DatasetConfig, pair: str, window: Window, run_id: str, run_date,
                  task_key: str, sleep: Callable[[float], None] = time.sleep) -> tuple[dict, dict | None]:
    """Evaluate one dataset × layer pair. Returns (unit row, failure-detail row or None). Never raises."""
    import datetime as dt

    rules = sorted(ds.rules_for(pair), key=lambda r: CHECK_ORDER.index(r.check_type))
    p = spec.PAIRS[pair]
    base = {"run_id": run_id, "run_date": run_date, "dataset_id": ds.dataset_id, "system_id": ds.system_id,
            "layer_pair": pair, "left_layer": p.left, "right_layer": p.right,
            "left_object": ds.layers.get(p.left, {}).get("object_name"),
            "right_object": ds.layers.get(p.right, {}).get("object_name") if p.right else None,
            "window_kind": window.kind, "window_batches": list(window.batches or []), "window_note": window.note,
            "window_wm_to": window.wm_to,
            "task_key": task_key}
    started = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if window.kind == "EMPTY":
        checks = [{"check_type": r.check_type, "rule_id": r.rule_id, "severity": r.severity, "status": "SKIPPED",
                   "classification": "NOT_EVALUATED", "observed": 0.0, "warn_threshold": r.warn,
                   "fail_threshold": r.fail, "threshold_unit": r.unit, "metrics_json": "{}",
                   "root_cause": f"{ds.dataset_id} {p.label}: skipped — {window.note}.", "duration_ms": 0,
                   "findings": []} for r in rules]
        return _unit_row(base, checks, started, 1, None, {}), None
    attempts = max(1, ds.max_attempts)
    last_exc: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            u = Unit(spark, ds, pair, window)
            checks, samples = [], []
            for r in rules:
                t0 = time.perf_counter()
                try:
                    o = CHECKS[r.check_type](u, r)
                except Exception as exc:  # noqa: BLE001 — one broken check never hides the others
                    o = Outcome("ERROR", "NOT_EVALUATED", 0.0, {"error": f"{type(exc).__name__}: {str(exc)[:500]}"},
                                root_cause=rootcause.error(f"{ds.dataset_id} {p.label} {r.check_type}",
                                                           type(exc).__name__, str(exc), 1))
                checks.append(_check_entry(r, o, int((time.perf_counter() - t0) * 1000)))
                samples += o.samples[: ds.sample_limit * 2]
            counts = {}
            if u.right is not None:
                counts = {"left_count": u.n("left"), "right_count": u.n("right"),
                          "expected_right_count": u.n("expected") + (u.n("right") - u.n("right2")),
                          "left_total": u.n("left_total"), "right_total": u.n("right_total")}
                counts["unexplained_diff"] = counts["right_count"] - counts["expected_right_count"]
            else:
                counts = {"left_count": u.left.canon.count(), "left_total": u.n("left_total")}
            unit = _unit_row(base, checks, started, attempt, None, counts)
            detail = None
            if samples:
                detail = {"run_id": run_id, "run_date": run_date, "dataset_id": ds.dataset_id, "layer_pair": pair,
                          "sample_count": len(samples), "samples": samples}
            return unit, detail
        except Exception as exc:  # noqa: BLE001 — retry transient failures, then record ERROR
            last_exc = exc
            if attempt < attempts:
                sleep(min(30.0, 5.0 * attempt))
    msg = f"{type(last_exc).__name__}: {str(last_exc)[:800]}"
    checks = [{"check_type": r.check_type, "rule_id": r.rule_id, "severity": r.severity, "status": "ERROR",
               "classification": "NOT_EVALUATED", "observed": 0.0, "warn_threshold": r.warn,
               "fail_threshold": r.fail, "threshold_unit": r.unit, "metrics_json": json.dumps({"error": msg}),
               "root_cause": rootcause.error(f"{ds.dataset_id} {p.label}", type(last_exc).__name__, str(last_exc),
                                             attempts),
               "duration_ms": 0, "findings": []} for r in rules]
    tb = "".join(traceback.format_exception(type(last_exc), last_exc, last_exc.__traceback__))[-1500:]
    return _unit_row(base, checks, started, attempts, f"{msg}\n{tb}", {}), None


def _unit_row(base: dict, checks: list[dict], started, attempts: int, error: str | None, counts: dict) -> dict:
    import datetime as dt

    statuses = [c["status"] for c in checks]
    status = spec.worst(statuses) if checks else "SKIPPED"
    worst_check = next((c for c in checks if c["status"] == status), None)
    classes = [c["classification"] for c in checks]
    cls = ("DISCREPANCY" if "DISCREPANCY" in classes else "EXPECTED_DIFFERENCE" if "EXPECTED_DIFFERENCE" in classes
           else "NOT_EVALUATED" if status in ("ERROR", "SKIPPED") else "MATCH")
    return {**base, **{k: counts.get(k) for k in ("left_count", "right_count", "expected_right_count",
                                                  "unexplained_diff", "left_total", "right_total")},
            "status": status, "classification": cls, "n_checks": len(checks),
            "n_pass": statuses.count("PASS"), "n_warning": statuses.count("WARNING"), "n_fail": statuses.count("FAIL"),
            "n_error": statuses.count("ERROR"), "root_cause": worst_check["root_cause"] if worst_check else None,
            "checks": checks, "attempts": attempts, "error": error, "started_at": started,
            "ended_at": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)}


def batch_rows(spark: SparkSession, ds: DatasetConfig) -> list[dict]:
    if not ds.batch_control_object:
        return []
    df = spark.table(ds.batch_control_object).filter(F.col("dataset_id") == ds.dataset_id)
    return [r.asDict() for r in df.select("batch_id", "extract_wm_from", "extract_wm_to", "status").collect()]


__all__ = ["CHECKS", "CHECK_ORDER", "Unit", "apply_expected", "batch_rows", "evaluate_unit", "load_layer",
           "read_object", "sql_in"]
