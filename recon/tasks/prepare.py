"""Workflow task 1 — prepare: ensure the framework tables/views, validate the published configuration, open the run.

Fails fast (task FAILED, nothing else runs) when the published configuration is missing or invalid."""
import sys

_root = next((sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == "--root"), None)
if _root and _root not in sys.path:
    sys.path.insert(0, _root)

import json  # noqa: E402

from recon import config as cfgmod  # noqa: E402
from recon.store import Store, now_utc  # noqa: E402
from recon.tasks.common import dataset_filter, job_ids, parse, spark_session  # noqa: E402


def main() -> None:
    args = parse()
    spark = spark_session()
    store = Store(spark, args.catalog, args.schema)
    started = now_utc()
    store.ensure()
    version, rows = store.load_config()
    problems = cfgmod.validate(rows)
    if problems:
        msg = f"published config v{version} is invalid: " + "; ".join(problems[:20])
        store.audit(args.run_id, "prepare", None, "TASK_FAILED", "FAILED", started, message=msg)
        raise RuntimeError(msg)
    cfg = cfgmod.build(rows, version)
    wanted = dataset_filter(args.datasets)
    datasets = [d for d in cfg.datasets if wanted is None or d in wanted]
    if not datasets:
        raise RuntimeError(f"no active dataset matches {args.datasets!r}")
    job_id, run_id_int = job_ids(args.run_id, args.job_id)
    store.start_run({"run_id": args.run_id, "run_date": started.date(), "job_id": job_id, "job_run_id": run_id_int,
                     "trigger_type": (args.trigger or "SCHEDULED").upper(), "requested_by": args.requested_by or None,
                     "mode": (args.mode or "auto").lower(), "dataset_filter": args.datasets or "*",
                     "config_version": version, "started_at": started, "status": "RUNNING",
                     "datasets": len(datasets), "message": f"config v{version}; datasets: {', '.join(sorted(datasets))}",
                     "config_snapshot": json.dumps(rows, default=str, sort_keys=True)})
    store.audit(args.run_id, "prepare", None, "RUN_STARTED", "OK", started, ok=len(datasets),
                message=f"config v{version} valid; {len(datasets)} dataset(s)")
    print(f"run {args.run_id}: config v{version}, datasets {sorted(datasets)}")


if __name__ == "__main__":
    main()
