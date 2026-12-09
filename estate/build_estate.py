"""Workflow task — (re)build the simulated data estate for a scenario (day1 | day2).

Creates the stryker_uc11_* schemas and the landing_zone volume, writes every table (CREATE OR REPLACE with table and
column COMMENTs, liquid clustering on _batch_id where the reconciliation window prunes) and the ADLS-style CSV /
Parquet files. Idempotent: running a scenario twice yields the same estate.
"""
import sys

_root = next((sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == "--root"), None)
if _root and _root not in sys.path:
    sys.path.insert(0, _root)

import argparse  # noqa: E402
import csv  # noqa: E402
import io  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402

from estate.generate import SCHEMAS, VOLUME, build  # noqa: E402


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True)
    p.add_argument("--catalog", required=True)
    p.add_argument("--scenario", default="day1")
    args, _ = p.parse_known_args()
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    cat = args.catalog
    estate = build(args.scenario)
    for _, (schema, comment) in SCHEMAS.items():
        spark.sql(f"CREATE SCHEMA IF NOT EXISTS `{cat}`.`{schema}` COMMENT '{_esc(comment)}'")
        spark.sql(f"COMMENT ON SCHEMA `{cat}`.`{schema}` IS '{_esc(comment)}'")
    vschema, vname = VOLUME
    spark.sql(f"CREATE VOLUME IF NOT EXISTS `{cat}`.`{vschema}`.`{vname}` COMMENT 'ADLS-style landing zone: source "
              "systems drop CSV / Parquet files here under <feed>/batch=<batch_id>/ (the framework reads them as the "
              "SOURCE layer of file-based datasets).'")
    for t in estate.tables:
        fq = f"`{cat}`.`{SCHEMAS[t.key][0]}`.`{t.name}`"
        cols = ",\n  ".join(f"`{c}` {typ} COMMENT '{_esc(cm)}'" for c, typ, cm in t.columns)
        cluster = f" CLUSTER BY ({', '.join(f'`{c}`' for c in t.cluster_by)})" if t.cluster_by else ""
        spark.sql(f"CREATE OR REPLACE TABLE {fq} (\n  {cols}\n) USING DELTA{cluster} COMMENT '{_esc(t.comment)}'")
        names = [c for c, _, _ in t.columns]
        data = []
        for r in t.rows:
            row = []
            for c in names:
                v = r.get(c)
                if isinstance(v, str) and "{catalog}" in v:
                    v = v.replace("{catalog}", cat)
                row.append(v)
            data.append(tuple(row))
        ddl = ", ".join(f"`{c}` {typ}" for c, typ, _ in t.columns)
        if data:
            spark.createDataFrame(data, schema=ddl).write.mode("append").saveAsTable(fq)
        print(f"{fq}: {len(data)} rows")
    base = f"/Volumes/{cat}/{vschema}/{vname}"
    for feed in {f.relpath.split("/")[0] for f in estate.files}:
        path = f"{base}/{feed}"
        if os.path.exists(path):
            shutil.rmtree(path)
    for f in estate.files:
        target = f"{base}/{f.relpath}"
        os.makedirs(os.path.dirname(target), exist_ok=True)
        names = [c for c, _, _ in f.columns]
        if f.fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(names)
            for r in f.rows:
                w.writerow(["" if r.get(c) is None else r.get(c) for c in names])
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(buf.getvalue())
        else:
            import pyarrow as pa
            import pyarrow.parquet as pq

            types = {"string": pa.string(), "double": pa.float64(), "date": pa.date32(), "bigint": pa.int64(),
                     "int": pa.int32()}
            schema = pa.schema([(c, types[t]) for c, t, _ in f.columns])
            table = pa.Table.from_pylist([{c: r.get(c) for c in names} for r in f.rows], schema=schema)
            pq.write_table(table, target)
        print(f"{target}: {len(f.rows)} rows")
    print(f"estate scenario {args.scenario}: {len(estate.tables)} tables, {len(estate.files)} files")


if __name__ == "__main__":
    main()
