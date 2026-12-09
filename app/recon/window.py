"""Reconciliation windows — which slice of each layer a run compares (pure Python, unit-tested offline).

* No batch control                 → FULL      (whole objects).
* load_type FULL + batch control   → SNAPSHOT  (the latest batch of every layer that carries a batch column; the
                                                 source is bounded by that batch's extraction watermark).
* load_type INCREMENTAL, mode auto → INCREMENTAL (batches newer than the last batch this pair reconciled, source rows
                                                 with watermark in (min wm_from, max wm_to]) or EMPTY (nothing new).
* mode full on an INCREMENTAL set  → FULL      (all batches; the source bounded by the newest extraction watermark).

Rows changed in the source after the window's extraction watermark are "in flight": the engine excludes their keys
from both sides and reports the count, so a late change is never reported as a discrepancy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Window:
    kind: str                                 # FULL | SNAPSHOT | INCREMENTAL | EMPTY
    batches: list[str] | None = None          # None = no batch filter
    wm_from: str | None = None                # exclusive lower bound (ISO timestamp)
    wm_to: str | None = None                  # inclusive upper bound (ISO timestamp)
    note: str = ""
    all_batches: list[str] = field(default_factory=list)

    @property
    def latest_batch(self) -> str | None:
        return max(self.batches) if self.batches else None

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "batches": list(self.batches or []), "wm_from": self.wm_from, "wm_to": self.wm_to,
                "note": self.note}


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).replace("T", " ")
    return s[:19]


def resolve(load_type: str, mode: str, batch_rows: list[dict] | None, last_batch: str | None) -> Window:
    """batch_rows: [{batch_id, extract_wm_from, extract_wm_to, status}] for the dataset (any order)."""
    rows = sorted((r for r in (batch_rows or []) if (r.get("status") or "LOADED") != "FAILED"),
                  key=lambda r: str(r["batch_id"]))
    if not rows:
        return Window("FULL", None, None, None, "no batch control: whole objects compared")
    all_ids = [str(r["batch_id"]) for r in rows]
    newest = rows[-1]
    if load_type == "FULL":
        return Window("SNAPSHOT", [str(newest["batch_id"])], None, _iso(newest.get("extract_wm_to")),
                      f"full-snapshot load: latest batch {newest['batch_id']}", all_ids)
    if (mode or "auto").lower() == "full" or not last_batch:
        reason = "mode=full" if (mode or "").lower() == "full" else "first reconciliation of this pair"
        return Window("FULL", all_ids, None, _iso(newest.get("extract_wm_to")),
                      f"{reason}: all {len(all_ids)} batches up to {newest['batch_id']}", all_ids)
    new = [r for r in rows if str(r["batch_id"]) > str(last_batch)]
    if not new:
        return Window("EMPTY", [], None, None, f"no batch newer than {last_batch}", all_ids)
    wm_from = min((_iso(r.get("extract_wm_from")) for r in new if r.get("extract_wm_from")), default=None)
    wm_to = max((_iso(r.get("extract_wm_to")) for r in new if r.get("extract_wm_to")), default=None)
    return Window("INCREMENTAL", [str(r["batch_id"]) for r in new], wm_from, wm_to,
                  f"incremental: {len(new)} new batch(es) after {last_batch}", all_ids)


def sql_in(values: list[str]) -> str:
    return ", ".join("'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'" for v in values)


def layer_predicate(window: Window, has_batch: bool, has_wm: bool) -> str | None:
    """Spark SQL predicate selecting the window's rows of one canonical layer frame (columns `_batch` / `_wm`).

    Batch windows win (they prune on the clustered batch column); otherwise the watermark range applies; a layer with
    neither is compared whole (its counterpart's window still bounds the comparison)."""
    if window.kind == "EMPTY":
        return "1 = 0"
    if window.batches is not None and has_batch:
        return f"_batch IN ({sql_in(window.batches)})"
    if has_wm and (window.wm_from or window.wm_to):
        parts = []
        if window.wm_from:
            parts.append(f"_wm > timestamp'{window.wm_from}'")
        if window.wm_to:
            parts.append(f"_wm <= timestamp'{window.wm_to}'")
        return " AND ".join(parts)
    return None
