"""Workflow tasks 2–6 — evaluate one layer pair (SRC_LND | LND_BRZ | BRZ_SLV | SRC_SLV | SLV_DQ) for every active
dataset, in parallel threads, with per-dataset retries and exception isolation. Results append to Delta."""
import sys

_root = next((sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == "--root"), None)
if _root and _root not in sys.path:
    sys.path.insert(0, _root)

from concurrent.futures import ThreadPoolExecutor  # noqa: E402

from recon import config as cfgmod  # noqa: E402
from recon import spec  # noqa: E402
from recon import window as winmod  # noqa: E402
from recon.engine import batch_rows, evaluate_unit  # noqa: E402
from recon.store import Store, now_utc  # noqa: E402
from recon.tasks.common import dataset_filter, parse, spark_session  # noqa: E402


def main() -> None:
    args = parse([("--pair", "SRC_LND")])
    pair = args.pair
    if pair not in spec.PAIRS:
        raise ValueError(f"unknown layer pair {pair}")
    task_key = spec.PAIRS[pair].task_key
    spark = spark_session()
    store = Store(spark, args.catalog, args.schema)
    started = now_utc()
    run = store.run_row(args.run_id)
    if run is None:
        raise RuntimeError(f"run {args.run_id} was not opened by the prepare task")
    version, rows = store.run_config(run)
    cfg = cfgmod.build(rows, version)
    wanted = dataset_filter(args.datasets)
    datasets = [d for d in cfg.datasets.values() if wanted is None or d.dataset_id in wanted]
    marks = store.watermarks()
    windows = {}
    for ds in datasets:
        windows[ds.dataset_id] = winmod.resolve(ds.load_type, args.mode, batch_rows(spark, ds),
                                                marks.get((ds.dataset_id, pair)))
    run_date = started.date()

    def one(ds):
        return evaluate_unit(spark, ds, pair, windows[ds.dataset_id], args.run_id, run_date, task_key)

    with ThreadPoolExecutor(max_workers=max(1, int(args.max_workers))) as pool:
        results = list(pool.map(one, datasets))
    units = [u for u, _ in results]
    details = [d for _, d in results if d]
    store.append("recon_check_result", units)
    store.append("recon_failure_detail", details)
    errors = [u for u in units if u["error"]]
    retries = sum(max(0, (u["attempts"] or 1) - 1) for u in units)
    status = "OK" if not errors else ("FAILED" if len(errors) == len(units) else "PARTIAL")
    summary = ", ".join(f"{u['dataset_id']}={u['status']}" for u in units)
    store.audit(args.run_id, task_key, pair, "TASK_COMPLETED" if status != "FAILED" else "TASK_FAILED", status,
                started, ok=len(units) - len(errors), errors=len(errors), retries=retries,
                message=summary + ("; errors: " + " | ".join(f"{u['dataset_id']}: {u['error'][:300]}" for u in errors)
                                   if errors else ""))
    print(f"{pair}: {summary}")
    if units and len(errors) == len(units):
        raise RuntimeError(f"{pair}: every dataset errored — " + errors[0]["error"][:500])


if __name__ == "__main__":
    main()
