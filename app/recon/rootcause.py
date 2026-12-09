"""Root-cause text — deterministic, explainable sentences built from a check's metrics (pure Python).

The engine stores this text as the *suggested* root cause; the app lets a data steward approve, override or reject it
(governed-but-editable). Every sentence names the layer pair, the numbers, the rule that explained (or failed to
explain) the gap and the most likely cause, so an on-call engineer can act without opening a notebook.
"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any


def _n(v: Any) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return str(v)


def _keys(samples: list[str], limit: int = 3) -> str:
    s = [str(x) for x in samples[:limit]]
    more = "" if len(samples) <= limit else f" (+{len(samples) - limit} more)"
    return ", ".join(s) + more if s else "—"


def row_count(pair_label: str, m: dict, status: str) -> str:
    left, right, exp, unexplained = m.get("left_count"), m.get("right_count"), m.get("expected_right_count"), \
        m.get("unexplained_diff")
    expl = m.get("explanations") or []
    explained = "; ".join(f"{e['kind'].lower().replace('_', ' ')} '{e['id']}' {e['effect']}" for e in expl
                          if e.get("effect") and e.get("removed"))
    inflight = m.get("in_flight_excluded") or 0
    tail = f" {_n(inflight)} key(s) changed after the extraction watermark were excluded as in-flight." if inflight else ""
    if status == "PASS" and not unexplained:
        if left == right:
            return f"{pair_label}: counts match ({_n(left)} rows).{tail}"
        return (f"{pair_label}: {_n(left)} → {_n(right)} rows; the {_n(abs((left or 0) - (right or 0)))}-row difference is "
                f"fully explained by expected rules ({explained}).{tail}")
    direction = "more" if (unexplained or 0) > 0 else "fewer"
    hint = ("Duplicate loads or a filter/dedupe that was not applied downstream are the usual cause."
            if direction == "more" else
            "Records were lost between the layers (extraction filter, failed partial load, or an unlogged reject).")
    rej = m.get("rejected_pct")
    if status != "PASS" and not unexplained and rej is not None:
        return (f"{pair_label}: the difference is expected (rejects), but {rej:.1f}% of rows were rejected — above the "
                f"{m.get('max_reject_pct')}% tolerance. Review the reject reasons with the source owner.{tail}")
    return (f"{pair_label}: right side has {_n(abs(unexplained or 0))} {direction} row(s) than expected "
            f"({_n(left)} left, expected {_n(exp)}, actual {_n(right)}"
            + (f"; already explained: {explained}" if explained else "") + f"). {hint}{tail}")


def key_recon(pair_label: str, m: dict) -> str:
    miss, extra, rej = m.get("missing_count", 0), m.get("extra_count", 0), m.get("rejected_count", 0)
    parts = []
    if miss:
        by_batch = m.get("missing_by_batch") or {}
        where = (" — all from batch " + next(iter(by_batch))) if len(by_batch) == 1 else ""
        parts.append(f"{_n(miss)} key(s) present on the left are missing on the right ({_keys(m.get('missing_samples') or [])})"
                     f"{where}; no expected rule or reject record explains them")
    if extra:
        parts.append(f"{_n(extra)} additional key(s) exist only on the right ({_keys(m.get('extra_samples') or [])}); "
                     f"check for test data, a missing filter or records whose delete was not propagated")
    if rej:
        parts.append(f"{_n(rej)} record(s) were rejected to quarantine (explained)")
    if not parts:
        return f"{pair_label}: every expected key is present on both sides ({_n(m.get('left_keys'))} keys)."
    return f"{pair_label}: " + "; ".join(parts) + "."


def schema(pair_label: str, findings: list[dict]) -> str:
    bad = [f for f in findings if f.get("level") in ("FAIL", "WARNING")]
    if not bad:
        return f"{pair_label}: physical columns match the mapping."
    out = []
    for f in bad[:4]:
        kind = f.get("finding")
        col, obj = f.get("column_name"), f.get("object_name", "")
        if kind == "CASE_ONLY":
            out.append(f"`{f.get('left_value')}` is `{f.get('right_value')}` in {obj} (case-only rename — case-sensitive readers "
                       f"such as Parquet/pandas will miss it; align the writer's column casing)")
        elif kind == "MISSING":
            out.append(f"`{col}` is missing in {obj} ({'required: key or NOT NULL' if f.get('level') == 'FAIL' else 'optional'})")
        elif kind == "ADDITIONAL":
            out.append(f"new column `{col}` in {obj} is not in the mapping (schema evolution — onboard it or ignore it)")
        else:
            out.append(f"{kind} on `{col}`")
    more = "" if len(bad) <= 4 else f" (+{len(bad) - 4} more)"
    return f"{pair_label}: " + "; ".join(out) + more + "."


def data_type(pair_label: str, findings: list[dict]) -> str:
    bad = [f for f in findings if f.get("level") in ("FAIL", "WARNING")]
    if not bad:
        return f"{pair_label}: every mapped column has its expected type."
    out = []
    for f in bad[:4]:
        risk = ("precision/semantic loss" if f.get("level") == "FAIL" else "safe widening, update the mapping")
        out.append(f"`{f.get('column_name')}` in {f.get('object_name')} is {f.get('right_value')} but {f.get('left_value')} is expected ({risk})")
    more = "" if len(bad) <= 4 else f" (+{len(bad) - 4} more)"
    return f"{pair_label}: data-type drift — " + "; ".join(out) + more + "."


def nulls_introduced(pair_label: str, findings: list[dict]) -> str:
    bad = [f for f in findings if (f.get("affected") or 0) > 0]
    if not bad:
        return f"{pair_label}: no values became NULL between the layers."
    cols = ", ".join(f"`{f['column_name']}` ({_n(f['affected'])})" for f in bad[:4])
    return (f"{pair_label}: populated values became NULL on the right for {cols} — an unexpected transformation, "
            f"typically a failed lookup/join or a cast that silently returns NULL.")


def analyse_pairs(pairs: list[tuple[Any, Any]]) -> str | None:
    """Pattern of mismatching (left, right) values: constant ratio / offset, case, whitespace, rounding, nulls."""
    if not pairs:
        return None
    if all(r is None and l is not None for l, r in pairs):
        return "every mismatch is a value that became NULL (failed lookup or cast)"
    if all(l is None and r is not None for l, r in pairs):
        return "every mismatch is a value populated only on the right (default or derived value injected)"
    strs = [(str(l), str(r)) for l, r in pairs if l is not None and r is not None]
    if strs and len(strs) == len(pairs):
        if all(a.lower() == b.lower() for a, b in strs):
            return "case-only differences (an unexpected upper/lower-case transformation)"
        if all(a.strip() == b.strip() for a, b in strs):
            return "leading/trailing whitespace differences (trim missing on one side)"
        nums = []
        for a, b in strs:
            try:
                nums.append((Decimal(a), Decimal(b)))
            except (InvalidOperation, ValueError):
                nums = []
                break
        if nums:
            ratios = Counter()
            offsets = Counter()
            for a, b in nums:
                if a != 0:
                    ratios[(b / a).quantize(Decimal("0.0001"))] += 1
                offsets[(b - a).quantize(Decimal("0.01"))] += 1
            if ratios and len(ratios) == 1 and len(nums) > 0:
                ratio = next(iter(ratios))
                if ratio != 1:
                    hint = ""
                    if ratio in (Decimal("0.01"), Decimal("100"), Decimal("0.001"), Decimal("1000")):
                        hint = " — a decimal-scale error (implied-decimal / unit conversion applied twice or not at all)"
                    return f"right = left × {ratio.normalize()} for every mismatch{hint}"
            if all(abs(a - b) < 1 for a, b in nums):
                return "differences below 1 unit — rounding/precision changed (e.g. rounded to whole numbers)"
            if len(offsets) == 1:
                return f"constant offset of {next(iter(offsets))} (right − left)"
            if all(a == -b for a, b in nums):
                return "sign flipped (credit/debit convention)"
        if all(len(a) >= 10 and len(b) >= 10 and a[:4].isdigit() and b[:4].isdigit() for a, b in strs):
            return "date/timestamp values shifted (time-zone or calendar conversion)"
    return None


def column_value(pair_label: str, m: dict, findings: list[dict]) -> str:
    bad = [f for f in findings if (f.get("affected") or 0) > 0]
    if not bad:
        scope = m.get("scope") or "all joined rows"
        return f"{pair_label}: every compared column matches after normalisation ({scope})."
    out = []
    for f in bad[:3]:
        pattern = f.get("detail")
        out.append(f"`{f['column_name']}` differs in {_n(f['affected'])} row(s)" + (f": {pattern}" if pattern else ""))
    more = "" if len(bad) <= 3 else f" (+{len(bad) - 3} more columns)"
    return (f"{pair_label}: {_n(m.get('mismatched_rows'))} of {_n(m.get('joined_rows'))} joined rows differ — "
            + "; ".join(out) + more + ". Expected transformations are already normalised, so this is an unexpected "
            "transformation in the pipeline.")


def hash_recon(pair_label: str, m: dict) -> str:
    if not (m.get("mismatched_rows") or m.get("missing_rows") or m.get("duplicate_keys")):
        return (f"{pair_label}: all {_n(m.get('buckets'))} hash buckets match "
                f"({_n(m.get('left_rows'))} vs {_n(m.get('right_rows'))} rows).")
    dup = m.get("duplicate_keys") or 0
    dup_txt = f", {_n(dup)} key(s) whose identical row is duplicated on one side" if dup else ""
    return (f"{pair_label}: {_n(m.get('mismatched_buckets'))} of {_n(m.get('buckets'))} hash buckets differ; drilling "
            f"into them found {_n(m.get('mismatched_rows'))} row(s) with a different row hash, "
            f"{_n(m.get('missing_rows'))} without a counterpart{dup_txt}. Only {m.get('drilldown_pct', 0):.0f}% of rows "
            f"needed a row-level comparison.")


def null_check(m: dict, findings: list[dict]) -> str:
    bad = [f for f in findings if (f.get("affected") or 0) > 0]
    if not bad:
        return "Silver: every mandatory column is populated."
    cols = ", ".join(f"`{f['column_name']}` ({_n(f['affected'])})" for f in bad[:4])
    return f"Silver: mandatory columns contain NULLs — {cols}. The upstream value is missing or a transformation failed."


def duplicates(kind: str, m: dict) -> str:
    groups, surplus = m.get("duplicate_groups", 0), m.get("surplus_rows", 0)
    if not groups:
        what = "exact duplicate rows" if kind == "EXACT" else f"duplicates on {', '.join(m.get('key_columns') or [])}"
        return f"Silver: no {what}."
    batches = m.get("batches") or []
    where = f" introduced by batch {', '.join(batches[:3])}" if batches else ""
    if kind == "EXACT":
        return (f"Silver: {_n(groups)} exact-duplicate group(s), {_n(surplus)} surplus row(s){where} "
                f"(e.g. {_keys(m.get('samples') or [])}). The load appended instead of MERGE, or a batch was replayed.")
    keys = ", ".join(m.get("key_columns") or [])
    biz = m.get("key_type") == "BUSINESS"
    cause = ("the same business entity exists under several source ids — a master-data (MDM) issue for the source "
             "owner" if biz else "the MERGE key does not match the primary key or a batch was loaded twice")
    return (f"Silver: {_n(groups)} {('business-key' if biz else 'key')} duplicate group(s) on ({keys}), "
            f"{_n(surplus)} surplus row(s){where} (e.g. {_keys(m.get('samples') or [])}) — {cause}.")


def error(pair_label: str, exc_type: str, message: str, attempts: int) -> str:
    return (f"{pair_label}: the check could not run after {attempts} attempt(s) — {exc_type}: {message[:300]}. "
            "The object may be missing, renamed or not readable by the job's identity.")
