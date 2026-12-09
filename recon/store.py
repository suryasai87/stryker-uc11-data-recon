"""Delta persistence for the framework: DDL, published-config loading, result/audit/alert writers, incremental
watermarks and retention. Spark (serverless) only."""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from recon import config as cfgmod
from recon import schema, spec

log = logging.getLogger("recon.store")


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class Store:
    def __init__(self, spark: SparkSession, catalog: str, schema_name: str):
        self.spark = spark
        self.catalog, self.schema = catalog, schema_name
        self.fq = f"`{catalog}`.`{schema_name}`"

    def t(self, name: str) -> str:
        return f"{self.fq}.`{name}`"

    # -- DDL -------------------------------------------------------------------------------------------------------
    def ensure(self) -> None:
        self.spark.sql(f"CREATE SCHEMA IF NOT EXISTS {self.fq} COMMENT 'Stryker UC11 — metadata-driven data "
                       "reconciliation framework: published config, results, audit, alerts'")
        for name, s in {**schema.TABLES, **schema.config_tables()}.items():
            self.spark.sql(schema.create_sql(self.t(name), s))
        for stmt in schema.view_sql(self.fq):
            self.spark.sql(stmt)

    # -- config ----------------------------------------------------------------------------------------------------
    def latest_config_version(self) -> int | None:
        row = self.spark.sql(f"SELECT max(config_version) AS v FROM {self.t('cfg_version')}").collect()[0]
        return int(row["v"]) if row["v"] is not None else None

    def load_config(self, version: int | None = None) -> tuple[int, dict[str, list[dict]]]:
        v = version if version is not None else self.latest_config_version()
        if v is None:
            raise RuntimeError("no published configuration: publish the metadata from the app (Configuration › Publish)")
        marker = self.spark.table(self.t("cfg_version")).filter(F.col("config_version") == v).collect()
        expected_counts = json.loads(marker[0]["row_counts"] or "{}") if marker else {}
        rows: dict[str, list[dict]] = {}
        for name in cfgmod.ENTITY_ORDER:
            e = cfgmod.ENTITIES[name]
            got = [{k: val for k, val in r.asDict().items() if k != "config_version"}
                   for r in self.spark.table(self.t(e.table)).filter(F.col("config_version") == v).collect()]
            if e.table in expected_counts and int(expected_counts[e.table]) != len(got):
                raise RuntimeError(f"config version {v} is incomplete in {e.table} ({len(got)} of "
                                   f"{expected_counts[e.table]} rows) — a publish is in progress; retry")
            rows[name] = got
        return v, rows

    # -- writers ---------------------------------------------------------------------------------------------------
    def append(self, table: str, rows: list[dict]) -> int:
        if not rows:
            return 0
        s = schema.TABLES[table]
        data = [schema.to_row(s["fields"], r) for r in rows]
        df = self.spark.createDataFrame(data, schema=schema.ddl_schema(s))
        df.write.mode("append").saveAsTable(self.t(table))
        return len(rows)

    def start_run(self, run: dict) -> None:
        s = schema.TABLES["recon_run"]
        df = self.spark.createDataFrame([schema.to_row(s["fields"], run)], schema=schema.ddl_schema(s))
        df.createOrReplaceTempView("__recon_run_start")
        self.spark.sql(f"MERGE INTO {self.t('recon_run')} t USING __recon_run_start s ON t.run_id = s.run_id "
                       "WHEN NOT MATCHED THEN INSERT *")

    def run_config(self, run: dict) -> tuple[int, dict[str, list[dict]]]:
        """The configuration snapshot a run executes (stored by prepare), falling back to the published tables."""
        if run.get("config_snapshot"):
            return int(run["config_version"]), json.loads(run["config_snapshot"])
        return self.load_config(int(run["config_version"]))

    def run_row(self, run_id: str) -> dict | None:
        rows = self.spark.table(self.t("recon_run")).filter(F.col("run_id") == run_id).collect()
        return rows[0].asDict() if rows else None

    def audit(self, run_id: str, task_key: str, pair: str | None, event: str, status: str, started: dt.datetime,
              ok: int = 0, errors: int = 0, retries: int = 0, message: str = "") -> None:
        self.append("recon_audit", [{"run_id": run_id, "task_key": task_key, "layer_pair": pair, "event": event,
                                     "status": status, "started_at": started, "ended_at": now_utc(),
                                     "datasets_ok": ok, "datasets_error": errors, "retries": retries,
                                     "message": message[:4000]}])

    # -- incremental state -----------------------------------------------------------------------------------------
    def watermarks(self) -> dict[tuple[str, str], str]:
        rows = self.spark.table(self.t("recon_watermark")).collect()
        return {(r["dataset_id"], r["layer_pair"]): r["last_batch_id"] for r in rows if r["last_batch_id"]}

    def advance_watermarks(self, rows: list[dict]) -> int:
        if not rows:
            return 0
        s = schema.TABLES["recon_watermark"]
        df = self.spark.createDataFrame([schema.to_row(s["fields"], r) for r in rows], schema=schema.ddl_schema(s))
        df.createOrReplaceTempView("__recon_wm")
        self.spark.sql(f"MERGE INTO {self.t('recon_watermark')} t USING __recon_wm s "
                       "ON t.dataset_id = s.dataset_id AND t.layer_pair = s.layer_pair "
                       "WHEN MATCHED AND s.last_batch_id > coalesce(t.last_batch_id, '') THEN UPDATE SET * "
                       "WHEN NOT MATCHED THEN INSERT *")
        return len(rows)

    # -- summary ---------------------------------------------------------------------------------------------------
    def units(self, run_id: str) -> list[dict]:
        return [r.asDict(recursive=True) for r in
                self.spark.table(self.t("recon_check_result")).filter(F.col("run_id") == run_id).collect()]

    def finalize_run(self, run_id: str, values: dict) -> None:
        sets = []
        for k, v in values.items():
            if v is None:
                sets.append(f"{k} = NULL")
            elif isinstance(v, (int, float)):
                sets.append(f"{k} = {v}")
            elif isinstance(v, dt.datetime):
                sets.append(f"{k} = timestamp'{v.isoformat(sep=' ')[:19]}'")
            else:
                sets.append(f"{k} = '{str(v).replace(chr(92), chr(92) * 2).replace(chr(39), chr(92) + chr(39))}'")
        rid = run_id.replace("'", "")
        self.spark.sql(f"UPDATE {self.t('recon_run')} SET {', '.join(sets)} WHERE run_id = '{rid}'")

    def retention(self, keep_runs: int, keep_audit_runs: int = 12, keep_alert_runs: int = 10,
                  keep_history: int = 100) -> dict[str, int]:
        runs = [r["run_id"] for r in self.spark.table(self.t("recon_run")).orderBy(F.col("started_at").desc())
                .select("run_id").collect()]
        out: dict[str, int] = {}
        for table, keep in (("recon_check_result", keep_runs), ("recon_failure_detail", keep_runs),
                            ("recon_audit", keep_audit_runs), ("recon_alert", keep_alert_runs),
                            ("recon_run", keep_history)):
            drop = runs[keep:]
            if not drop:
                out[table] = 0
                continue
            ids = ", ".join("'" + r.replace("'", "") + "'" for r in drop)
            self.spark.sql(f"DELETE FROM {self.t(table)} WHERE run_id IN ({ids})")
            out[table] = len(drop)
        return out


from recon.summary import alerts_for, summarize_units  # noqa: E402,F401 — re-exported for the tasks
