"""Runtime settings — every value comes from the environment the bundle injects (resources/app.yml).

| env                      | meaning                                                                        |
|--------------------------|--------------------------------------------------------------------------------|
| RECON_APP_NAME           | app name (titles, Where-it-runs links)                                         |
| RECON_WAREHOUSE_ID       | SQL warehouse: results reads, config publish, onboarding discovery             |
| RECON_CATALOG            | UC catalog holding every stryker_uc11_* schema                                 |
| RECON_SCHEMA             | UC framework schema (published cfg_*, recon_* results)                         |
| RECON_LAKEBASE_PROJECT   | Lakebase project (branch production)                                           |
| RECON_LAKEBASE_BRANCH / _ENDPOINT / _DATABASE | live branch, endpoint, Postgres database                  |
| RECON_APP_SCHEMA         | app-owned Postgres schema (created and owned by the app service principal)     |
| RECON_JOB_ID             | reconciliation job (the app triggers it: CAN_MANAGE_RUN)                       |
| RECON_ESTATE_JOB_ID      | simulated-estate job (admin "simulate next load")                              |
| RECON_DASHBOARD_ID       | AI/BI dashboard id (linked from the app)                                       |
| RECON_PLATFORM_ADMINS    | ``<deployer>,<optional extra bootstrap admins>``                               |
| RECON_ALLOW_MUTATIONS    | ``false`` = kiosk mode: every write answers 503                                |
| RECON_FORCE_TIER         | ``lakebase`` / ``warehouse`` / ``synthetic`` — pin the read tier (tests)        |
| RECON_POLL_INTERVAL_S    | background job-run ingestion + SLA sweep interval (default 60 s)               |
| TEAMS_WEBHOOK_URL        | optional Teams incoming webhook (else notifications are SIMULATED)             |
| SMTP_HOST/PORT/USER/PASSWORD/FROM | optional SMTP relay (else SIMULATED)                                  |
| RECON_PROFILE / RECON_LOCAL_USER | local development only                                                 |
"""
from __future__ import annotations

import functools
import os
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from backend import __version__

if TYPE_CHECKING:  # pragma: no cover
    from databricks.sdk import WorkspaceClient

TIER_NAMES = ("lakebase", "warehouse", "synthetic")


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return default if value.lower() in ("", "none", "null") else value


def _flag(name: str, default: bool) -> bool:
    return _env(name, "true" if default else "false").lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _emails(raw: str) -> tuple[str, ...]:
    seen: list[str] = []
    for part in raw.replace(";", ",").split(","):
        email = part.strip().strip('"').strip("'").lower()
        if email and "@" in email and email not in seen:
            seen.append(email)
    return tuple(seen)


@dataclass(frozen=True, kw_only=True)
class Settings:
    app_name: str
    warehouse_id: str
    catalog: str
    schema: str
    lakebase_project: str
    lakebase_branch: str = "production"
    lakebase_endpoint: str = "primary"
    lakebase_database: str = "databricks_postgres"
    app_schema: str
    recon_job_id: int | None
    estate_job_id: int | None
    dashboard_id: str | None
    platform_admins: tuple[str, ...]
    kiosk: bool
    force_tier: str | None = None
    poll_interval_s: int = 60
    teams_webhook: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    profile: str | None = None
    local_user: str | None = None
    version: str = __version__
    on_databricks_apps: bool = False

    @property
    def deployer(self) -> str | None:
        return self.platform_admins[0] if self.platform_admins else None

    def endpoint_path(self) -> str:
        return (f"projects/{self.lakebase_project}/branches/{self.lakebase_branch}"
                f"/endpoints/{self.lakebase_endpoint}")

    @property
    def fq(self) -> str:
        """Backticked `catalog`.`schema` of the framework schema."""
        return f"`{self.catalog}`.`{self.schema}`"

    def uc(self, table: str) -> str:
        return f"{self.fq}.`{table}`"


def _job(name: str) -> int | None:
    raw = _env(name)
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def _load() -> Settings:
    force = _env("RECON_FORCE_TIER").lower() or None
    if force is not None and force not in TIER_NAMES:
        force = None
    schema = _env("RECON_SCHEMA", "stryker_uc11_data_recon")
    return Settings(
        app_name=_env("RECON_APP_NAME", "stryker-uc11-data-recon"),
        warehouse_id=_env("RECON_WAREHOUSE_ID") or _env("DATABRICKS_WAREHOUSE_ID"),
        catalog=_env("RECON_CATALOG", "serverless_stable_bico5u_catalog"),
        schema=schema,
        lakebase_project=_env("RECON_LAKEBASE_PROJECT"),
        lakebase_branch=_env("RECON_LAKEBASE_BRANCH", "production"),
        lakebase_endpoint=_env("RECON_LAKEBASE_ENDPOINT", "primary"),
        lakebase_database=_env("RECON_LAKEBASE_DATABASE") or _env("PGDATABASE", "databricks_postgres"),
        app_schema=_env("RECON_APP_SCHEMA", schema),
        recon_job_id=_job("RECON_JOB_ID"),
        estate_job_id=_job("RECON_ESTATE_JOB_ID"),
        dashboard_id=_env("RECON_DASHBOARD_ID") or None,
        platform_admins=_emails(_env("RECON_PLATFORM_ADMINS")),
        kiosk=not _flag("RECON_ALLOW_MUTATIONS", True),
        force_tier=force,
        poll_interval_s=max(15, _int("RECON_POLL_INTERVAL_S", 60)),
        teams_webhook=_env("TEAMS_WEBHOOK_URL") or None,
        smtp_host=_env("SMTP_HOST") or None,
        smtp_port=_int("SMTP_PORT", 587),
        smtp_user=_env("SMTP_USER") or None,
        smtp_password=_env("SMTP_PASSWORD") or None,
        smtp_from=_env("SMTP_FROM") or None,
        profile=_env("RECON_PROFILE") or None,
        local_user=(_env("RECON_LOCAL_USER").lower() or None),
        on_databricks_apps=bool(os.environ.get("DATABRICKS_APP_NAME") or os.environ.get("DATABRICKS_APP_PORT")),
    )


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return _load()


def reset_settings() -> None:
    global _client
    get_settings.cache_clear()
    with _client_lock:
        _client = None


_client: "WorkspaceClient | None" = None
_client_lock = threading.Lock()


def workspace_client() -> "WorkspaceClient":
    """One WorkspaceClient per process: the injected app service principal on Databricks Apps (never a profile
    there), the CLI profile locally."""
    global _client
    with _client_lock:
        if _client is None:
            from databricks.sdk import WorkspaceClient

            profile = get_settings().profile
            if profile and not os.environ.get("DATABRICKS_CLIENT_ID"):
                _client = WorkspaceClient(profile=profile)
            else:
                _client = WorkspaceClient()
        return _client


def workspace_host() -> str:
    host = os.environ.get("DATABRICKS_HOST", "")
    if not host:
        try:
            host = workspace_client().config.host or ""
        except Exception:  # noqa: BLE001 — link builders must never fail
            host = ""
    host = host.rstrip("/")
    if host and not host.startswith("http"):
        host = f"https://{host}"
    return host
