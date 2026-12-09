"""Publishing: turn approved configuration rows into the Delta statements that replace the engine's copy.

Pure Python (the app runs the statements on the SQL warehouse). Each cfg_* table is overwritten with the new
version's rows, then the cfg_version commit marker is inserted LAST with the per-table row counts — the engine only
executes a version whose marker exists and whose row counts match (see Store.load_config), so a run never reads a
half-published configuration. Every run also stores the complete config snapshot it executed (recon_run).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any

from recon.config import ENTITIES, ENTITY_ORDER, coerce


def lit(value: Any, logical: str) -> str:
    if value is None:
        return "NULL"
    if logical == "bool":
        return "true" if value else "false"
    if logical == "int":
        return str(int(value))
    if logical == "float":
        return f"CAST({float(value)!r} AS DOUBLE)"
    s = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{s}'"


def checksum(rows: dict[str, list[dict]]) -> str:
    canon = {k: sorted((coerce(ENTITIES[k], r) for r in v), key=lambda r: ENTITIES[k].key_of(r))
             for k, v in rows.items() if k in ENTITIES}
    return hashlib.sha256(json.dumps(canon, sort_keys=True, default=str).encode()).hexdigest()


def publish_sql(fq_schema: str, rows: dict[str, list[dict]], version: int, published_by: str,
                change_ids: list[int] | None = None, notes: str = "", when: dt.datetime | None = None) -> list[str]:
    """Statements (in order) that publish `rows` as `version` into `fq_schema` (backticked catalog.schema)."""
    stmts: list[str] = []
    counts: dict[str, int] = {}
    for name in ENTITY_ORDER:
        e = ENTITIES[name]
        table = f"{fq_schema}.`{e.table}`"
        data = [coerce(e, r) for r in rows.get(name, [])]
        counts[e.table] = len(data)
        cols = [c.name for c in e.columns]
        if not data:
            stmts.append(f"DELETE FROM {table}")
            continue
        values = ",\n".join("(" + ", ".join(lit(r[c.name], c.type) for c in e.columns) + f", {int(version)})"
                            for r in data)
        stmts.append(f"INSERT OVERWRITE TABLE {table} ({', '.join(f'`{c}`' for c in cols)}, `config_version`) "
                     f"VALUES\n{values}")
    ts = (when or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)).replace(microsecond=0)
    stmts.append(
        f"INSERT INTO {fq_schema}.`cfg_version` (config_version, published_at, published_by, change_ids, row_counts, "
        f"checksum, notes) VALUES ({int(version)}, timestamp'{ts.isoformat(sep=' ')}', {lit(published_by, 'str')}, "
        f"{lit(','.join(str(i) for i in (change_ids or [])), 'str')}, {lit(json.dumps(counts, sort_keys=True), 'str')}, "
        f"{lit(checksum(rows), 'str')}, {lit(notes[:500], 'str')})")
    return stmts
