"""Additive, idempotent Lakebase migrations for the app-owned schema (``RECON_APP_SCHEMA``, default ``stryker_uc11_data_recon``).

Tracks register their DDL at import time::

    from backend.core import migrations
    migrations.register("twin_0001_tables", '''CREATE TABLE IF NOT EXISTS {app_schema}.twin_scenario (...);''')

* ``{app_schema}`` in the SQL is replaced by the quoted schema name; each migration also runs with
  ``search_path = <app_schema>, public`` so unqualified names land in the app schema.
* SQL runs without parameters (multiple statements are fine, ``%`` needs no escaping).
* ``run_all()`` (at startup, in a background thread) creates the schema, takes an advisory lock, applies
  every not-yet-applied migration in registration order — each in its own transaction — and records it in
  ``<app_schema>.schema_migrations``. The app service principal runs it on first deploy, so it creates and
  **owns** the schema. Local dev must use another schema (a dev schema) — see scripts/run_local.sh.
* ``ensure()`` lets a write retry a failed startup run (rate-limited) and raises StoreUnavailable if the
  schema still is not there. ``self_check()`` reports missing indexes / constraints / triggers for /api/health.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from typing import Any

from psycopg import sql

from backend.core.config import get_settings
from backend.core.errors import StoreUnavailable, classify_store_error
from backend.core.jsonutil import iso_ts

log = logging.getLogger("recon.migrations")

_registry: list[tuple[str, str]] = []
_reg_lock = threading.Lock()
_run_lock = threading.Lock()
_state: dict[str, Any] = {"status": "pending", "applied": [], "skipped": [], "error": None, "at": None,
                          "attempts": 0, "schema": None}
_last_attempt = 0.0
_ADVISORY_KEY = 7_411_261_209   # constant advisory-lock key for this app's migrations
RETRY_EVERY_S = 10.0


def register(name: str, sql_text: str) -> None:
    """Register a migration (idempotent for the same name + SQL; a different SQL under a used name is a bug)."""
    if not name or not sql_text or not sql_text.strip():
        raise ValueError("a migration needs a name and SQL")
    with _reg_lock:
        for existing, text in _registry:
            if existing == name:
                if text != sql_text:
                    raise ValueError(f"migration {name!r} is already registered with different SQL")
                return
        _registry.append((name, sql_text))


def registered() -> list[str]:
    with _reg_lock:
        return [n for n, _ in _registry]


def _checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _render(text: str, schema: str) -> str:
    return text.replace("{app_schema}", sql.Identifier(schema).as_string(None))


def run_all() -> dict:
    """Apply pending migrations. Never raises: the outcome is returned and kept for /api/health."""
    global _last_attempt
    from backend.core import lakebase

    with _run_lock:
        _last_attempt = time.time()
        schema = get_settings().app_schema
        applied: list[str] = []
        skipped: list[str] = []
        _state["attempts"] += 1
        try:
            with _reg_lock:
                items = list(_registry)
            with lakebase.connection() as conn:
                conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
                conn.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {}.schema_migrations (name TEXT PRIMARY KEY, "
                                     "checksum TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
                             .format(sql.Identifier(schema)))
                conn.execute("SELECT pg_advisory_lock(%s)", (_ADVISORY_KEY,))
                try:
                    done = {r[0]: r[1] for r in conn.execute(
                        sql.SQL("SELECT name, checksum FROM {}.schema_migrations").format(sql.Identifier(schema))).fetchall()}
                    for name, text in items:
                        if name in done:
                            if done[name] != _checksum(text):
                                log.warning("migration %s changed since it was applied (additive migrations only)", name)
                            skipped.append(name)
                            continue
                        with conn.transaction():
                            conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema)))
                            conn.execute(_render(text, schema))
                            conn.execute(sql.SQL("INSERT INTO {}.schema_migrations (name, checksum) VALUES (%s, %s) "
                                                 "ON CONFLICT (name) DO NOTHING").format(sql.Identifier(schema)),
                                         (name, _checksum(text)))
                        applied.append(name)
                        log.info("migration applied: %s", name)
                finally:
                    conn.execute("SELECT pg_advisory_unlock(%s)", (_ADVISORY_KEY,))
            _state.update(status="ok", applied=applied, skipped=skipped, error=None, schema=schema,
                          at=iso_ts(_now()))
        except Exception as exc:  # noqa: BLE001 — startup must never crash on a store outage
            err = classify_store_error(exc)
            log.warning("migrations failed: %s", err.detail)
            _state.update(status="failed", applied=applied, skipped=skipped, error=err.detail, schema=schema,
                          at=iso_ts(_now()))
        return dict(_state)


def _now():
    import datetime as dt

    return dt.datetime.now(dt.timezone.utc)


def state() -> dict:
    return dict(_state)


def ensure() -> None:
    """Writes call this first: retry a failed/pending run at most every 10 s; raise if still not applied."""
    if _state["status"] == "ok":
        return
    if time.time() - _last_attempt >= RETRY_EVERY_S:
        run_all()
    if _state["status"] != "ok":
        raise StoreUnavailable(f"the app's Lakebase schema is not ready: {_state['error'] or 'migrations pending'}",
                               code="not_provisioned")


def self_check(required: list[str]) -> list[str]:
    """Names (indexes, constraints, triggers) in the app schema that are missing. Raises StoreUnavailable."""
    from backend.core import lakebase

    if not required:
        return []
    schema = get_settings().app_schema
    with lakebase.connection() as conn:
        rows = conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = %(s)s "
            "UNION SELECT c.conname FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = %(s)s "
            "UNION SELECT t.tgname FROM pg_trigger t JOIN pg_class r ON r.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = r.relnamespace WHERE n.nspname = %(s)s AND NOT t.tgisinternal",
            {"s": schema}).fetchall()
    present = {r[0] for r in rows}
    return [name for name in required if name not in present]


