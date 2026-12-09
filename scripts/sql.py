"""Local helper: run SQL on the warehouse with the CLI profile (dev / bootstrap / evidence queries).

  .venv/bin/python scripts/sql.py "SELECT 1"            # prints rows as JSON lines
  .venv/bin/python scripts/sql.py --publish-seed         # publish the sample config as v1 (bootstrap only)
"""
from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PROFILE = os.environ.get("RECON_PROFILE", "fevm-serverless-stable-bico5u")
WAREHOUSE = os.environ.get("RECON_WAREHOUSE_ID", "caa78c73ee203340")
CATALOG = os.environ.get("RECON_CATALOG", "serverless_stable_bico5u_catalog")
SCHEMA = os.environ.get("RECON_SCHEMA", "stryker_uc11_data_recon")


def client():
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient(profile=PROFILE)


def run(sql: str, w=None) -> list[dict]:
    from databricks.sdk.service.sql import StatementState

    w = w or client()
    r = w.statement_execution.execute_statement(warehouse_id=WAREHOUSE, statement=sql, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(1)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(f"{r.status.state}: {r.status.error.message if r.status.error else ''}\n{sql[:300]}")
    cols = [c.name for c in (r.manifest.schema.columns or [])] if r.manifest and r.manifest.schema else []
    return [dict(zip(cols, row)) for row in ((r.result.data_array if r.result else None) or [])]


def publish_seed() -> None:
    from recon import publish, schema, seed_config

    fq = f"`{CATALOG}`.`{SCHEMA}`"
    w = client()
    for name, s in schema.config_tables().items():
        run(schema.create_sql(f"{fq}.`{name}`", s), w)
    rows = seed_config.seed_rows(CATALOG)
    existing = run(f"SELECT max(config_version) AS v FROM {fq}.cfg_version", w)
    version = int(existing[0]["v"] or 0) + 1 if existing else 1
    for stmt in publish.publish_sql(fq, rows, version, "bootstrap (scripts/sql.py)", [], "sample configuration"):
        run(stmt, w)
    print(f"published config v{version}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--publish-seed"]:
        publish_seed()
    else:
        for row in run(" ".join(sys.argv[1:])):
            print(json.dumps(row))
