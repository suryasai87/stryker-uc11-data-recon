"""Local helper: run SQL against the app's Lakebase schema as the CLI user (databricks_superuser) — evidence queries
and demo resets only; the app service principal owns the schema.

  .venv/bin/python scripts/pg.py "SELECT count(*) FROM triage_item"
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys

PROFILE = os.environ.get("RECON_PROFILE", "fevm-serverless-stable-bico5u")
ENDPOINT = "projects/stryker-demo/branches/production/endpoints/primary"
SCHEMA = os.environ.get("RECON_APP_SCHEMA", "stryker_uc11_data_recon")


def connect():
    import psycopg
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient(profile=PROFILE)
    ep = w.api_client.do("GET", f"/api/2.0/postgres/{ENDPOINT}")
    host = ep["status"]["hosts"]["host"]
    tok = w.api_client.do("POST", "/api/2.0/postgres/credentials", body={"endpoint": ENDPOINT})["token"]
    user = w.current_user.me().user_name
    kw = {}
    try:
        socket.getaddrinfo(host, 5432)
    except OSError:
        ip = subprocess.run([shutil.which("dig") or "dig", "+short", host], capture_output=True, text=True).stdout.split()
        kw["hostaddr"] = next(x for x in ip if x.count(".") == 3)
    return psycopg.connect(host=host, dbname="databricks_postgres", user=user, password=tok, sslmode="require",
                           options=f"-c search_path={SCHEMA}", autocommit=True, **kw)


if __name__ == "__main__":
    with connect() as conn:
        for stmt in [s for s in " ".join(sys.argv[1:]).split(";") if s.strip()]:
            cur = conn.execute(stmt)
            if cur.description:
                cols = [d.name for d in cur.description]
                for row in cur.fetchall():
                    print(json.dumps(dict(zip(cols, row)), default=str))
            else:
                print(f"ok ({cur.rowcount}): {stmt.strip()[:80]}")
