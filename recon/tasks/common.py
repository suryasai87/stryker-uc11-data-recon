"""Shared bootstrap for the Databricks Workflows task scripts (spark_python_task on serverless)."""
from __future__ import annotations

import argparse
import logging
import sys


def parse(extra: list[tuple[str, str]] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True, help="bundle files root (adds the recon package to sys.path)")
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--job-id", default="")
    p.add_argument("--mode", default="auto")
    p.add_argument("--datasets", default="*")
    p.add_argument("--trigger", default="SCHEDULED")
    p.add_argument("--requested-by", default="")
    p.add_argument("--retention-runs", default="3")
    p.add_argument("--max-workers", default="4")
    for name, default in extra or []:
        p.add_argument(name, default=default)
    args, _ = p.parse_known_args()
    if args.root not in sys.path:
        sys.path.insert(0, args.root)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return args


def spark_session():
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    try:  # invalid source values must surface as NULL/try_cast findings, never abort a whole check
        spark.conf.set("spark.sql.ansi.enabled", "false")
    except Exception:  # noqa: BLE001 — not settable on every compute; the engine uses try_cast anyway
        pass
    return spark


def dataset_filter(raw: str) -> set[str] | None:
    raw = (raw or "*").strip()
    if raw in ("", "*", "all", "ALL"):
        return None
    return {d.strip() for d in raw.split(",") if d.strip()}


def job_ids(run_id: str, job_id: str) -> tuple[int | None, int | None]:
    def as_int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None
    return as_int(job_id), as_int(run_id)
