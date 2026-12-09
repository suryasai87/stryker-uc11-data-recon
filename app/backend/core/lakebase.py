"""Lakebase (autoscale Postgres) connection pool for the live branch.

* Host: ``GET /api/2.0/postgres/projects/{p}/branches/{b}/endpoints/{e}`` → ``status.hosts.host``
  (``PGHOST``, injected by the Apps ``postgres`` resource, is the fallback).
* Password: a short-lived OAuth credential, ``POST /api/2.0/postgres/credentials {"endpoint": …}``. It is minted
  per physical connection from a cache that refreshes 5 minutes before expiry, and ``max_lifetime`` (50 min)
  keeps every connection under the ~1 h token TTL (never ``pool_recycle=3600``).
* Role: ``PGUSER`` → ``DATABRICKS_CLIENT_ID`` (the app SP on Apps, a LAKEBASE_OAUTH_V1 identity role created by
  the app's postgres resource) → ``RECON_LAKEBASE_USER`` → the CLI user locally.
* ``search_path = <app_schema>, public``; ``check=ConnectionPool.check_connection`` because a scaled-to-zero
  endpoint drops idle connections.
"""
from __future__ import annotations

import calendar
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg_pool import ConnectionPool

from backend.core.breakers import BREAKERS
from backend.core.config import get_settings, workspace_client
from backend.core.errors import AppError, StoreUnavailable
from backend.core.jsonutil import parse_ts

log = logging.getLogger("recon.lakebase")

_TOKEN_CUSHION_S = 300
_DEFAULT_TOKEN_TTL_S = 3300
_MAX_LIFETIME_S = 3000
_CONNECT_TIMEOUT_S = 8
_POOL_TIMEOUT_S = 10.0
_PLAIN_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class _Store:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._host: str | None = None
        self._hostaddr: str | None = None
        self._token: str | None = None
        self._token_exp = 0.0
        self._pool: ConnectionPool | None = None

    @property
    def endpoint(self) -> str:
        s = get_settings()
        if not s.lakebase_project:
            raise StoreUnavailable("RECON_LAKEBASE_PROJECT is not configured", code="not_configured")
        return s.endpoint_path()

    @property
    def host(self) -> str:
        with self._lock:
            if self._host is None:
                pinned = os.environ.get("RECON_LAKEBASE_HOST")
                if pinned:
                    self._host = pinned
                else:
                    try:
                        res = workspace_client().api_client.do("GET", f"/api/2.0/postgres/{self.endpoint}")
                        self._host = res["status"]["hosts"]["host"]  # type: ignore[index]
                    except Exception:
                        if os.environ.get("PGHOST"):
                            self._host = os.environ["PGHOST"]
                        else:
                            raise
                self._hostaddr = _fallback_hostaddr(self._host)
            return self._host

    def token(self) -> str:
        with self._lock:
            if self._token is None or time.time() > self._token_exp - _TOKEN_CUSHION_S:
                res = workspace_client().api_client.do(
                    "POST", "/api/2.0/postgres/credentials", body={"endpoint": self.endpoint},
                    headers={"Accept": "application/json", "Content-Type": "application/json"})
                if not isinstance(res, dict) or not res.get("token"):
                    raise StoreUnavailable(f"Lakebase did not return a credential for {self.endpoint}")
                exp = parse_ts(res.get("expiration_time"))
                self._token_exp = float(calendar.timegm(exp.timetuple())) if exp else time.time() + _DEFAULT_TOKEN_TTL_S
                self._token = str(res["token"])
            return self._token

    def conninfo(self) -> str:
        s = get_settings()
        parts = {
            "host": self.host, "port": "5432", "dbname": s.lakebase_database, "user": pg_user(),
            "sslmode": "require", "connect_timeout": str(_CONNECT_TIMEOUT_S), "application_name": s.app_name[:60],
            "options": f"-c search_path={search_path()}",
        }
        if self._hostaddr:
            parts["hostaddr"] = self._hostaddr
        return psycopg.conninfo.make_conninfo(**parts)

    def pool(self) -> ConnectionPool:
        with self._lock:
            if self._pool is None:
                store = self

                class _TokenConnection(psycopg.Connection):  # type: ignore[type-arg]
                    """Mints (or reuses) a valid OAuth credential for every new physical connection."""

                    @classmethod
                    def connect(cls, conninfo: str = "", **kwargs: Any):  # type: ignore[override]
                        kwargs["password"] = store.token()
                        return super().connect(conninfo, **kwargs)

                self._pool = ConnectionPool(
                    self.conninfo(), connection_class=_TokenConnection, kwargs={"autocommit": True},
                    min_size=1, max_size=8, max_lifetime=_MAX_LIFETIME_S, max_idle=300, timeout=_POOL_TIMEOUT_S,
                    check=ConnectionPool.check_connection, name="recon-lakebase", open=True, reconnect_timeout=60)
            return self._pool

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
            self._token, self._token_exp = None, 0.0
        if pool is not None:
            try:
                pool.close(timeout=2)
            except Exception:  # noqa: BLE001
                log.debug("pool close failed", exc_info=True)


_store = _Store()


def _fallback_hostaddr(host: str) -> str | None:
    """macOS resolvers sometimes fail on Lakebase's long host names; resolve with dig and pin hostaddr
    (TLS still uses ``host`` for SNI). Never used on Databricks Apps."""
    if get_settings().on_databricks_apps:
        return None
    try:
        socket.getaddrinfo(host, 5432)
        return None
    except OSError:
        pass
    dig = shutil.which("dig")
    if not dig:
        return None
    try:
        out = subprocess.run([dig, "+short", host], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out:
        if line.count(".") == 3 and all(p.isdigit() for p in line.split(".")):
            return line
    return None


def pg_user() -> str:
    for var in ("PGUSER", "DATABRICKS_CLIENT_ID", "RECON_LAKEBASE_USER"):
        if os.environ.get(var):
            return os.environ[var]
    return workspace_client().current_user.me().user_name or ""


def search_path() -> str:
    schema = get_settings().app_schema
    if not _PLAIN_IDENT.match(schema):
        raise StoreUnavailable(f"invalid Postgres schema name {schema!r} — use a lowercase identifier",
                               code="not_configured")
    return f"{schema},public"


def configured() -> bool:
    s = get_settings()
    return bool(s.lakebase_project) and s.force_tier in (None, "lakebase")


@contextmanager
def connection(timeout: float | None = None) -> Iterator[psycopg.Connection]:
    """A pooled connection (autocommit; wrap writes in ``with conn.transaction():``).

    Raises StoreUnavailable when no connection can be obtained — immediately while the circuit breaker is open
    (2 failed acquisitions → 30 s). Errors raised by the caller's statements propagate unchanged (classify them
    with ``errors.classify_store_error``); they never trip the breaker."""
    breaker = BREAKERS["lakebase"]
    if breaker.is_open():
        raise StoreUnavailable(f"Lakebase unavailable (circuit open: {breaker.last_error or 'unavailable'})",
                               code="circuit_open")
    try:
        p = _store.pool()
        conn = p.getconn(timeout=timeout or _POOL_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, AppError) else StoreUnavailable(
            f"Lakebase unavailable: {type(exc).__name__}: {str(exc)[:200]}")
        if not (isinstance(exc, AppError) and exc.code == "not_configured"):
            breaker.fail(err.detail if isinstance(err, AppError) else str(err))
        if err is exc:
            raise
        raise err from exc
    breaker.ok()
    try:
        yield conn
    finally:
        try:
            p.putconn(conn)
        except Exception:  # noqa: BLE001
            log.debug("putconn failed", exc_info=True)


def close_all() -> None:
    _store.close()


def fetch_all(conn: psycopg.Connection, query: Any, params: Any = None) -> list[dict]:
    """Run a statement and return dict rows (empty list for statements without a result)."""
    with conn.cursor() as cur:
        cur.execute(query, params)
        if cur.description is None:
            return []
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def ping() -> float:
    t0 = time.perf_counter()
    with connection(timeout=5.0) as conn:
        conn.execute("SELECT 1")
    return (time.perf_counter() - t0) * 1000.0
