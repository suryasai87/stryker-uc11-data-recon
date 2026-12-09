"""Workflow task 7 — summarize & alert (run_if ALL_DONE): finalize the run's Pass/Warning/Fail outcome, raise alerts
for failed critical checks, advance incremental watermarks and enforce result retention."""
import sys

_root = next((sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == "--root"), None)
if _root and _root not in sys.path:
    sys.path.insert(0, _root)

from recon import config as cfgmod  # noqa: E402
from recon import spec  # noqa: E402
from recon.store import Store, alerts_for, now_utc, summarize_units  # noqa: E402
from recon.tasks.common import parse, spark_session  # noqa: E402


def main() -> None:
    args = parse()
    spark = spark_session()
    store = Store(spark, args.catalog, args.schema)
    started = now_utc()
    run = store.run_row(args.run_id)
    if run is None:
        raise RuntimeError(f"run {args.run_id} does not exist (prepare failed)")
    units = store.units(args.run_id)
    version, rows = store.run_config(run)
    cfg = cfgmod.build(rows, version)
    expected_pairs = {(d, p) for d in cfg.datasets for p in spec.PAIR_ORDER
                      if (run.get("dataset_filter") in (None, "*") or d in run["dataset_filter"].split(","))}
    got = {(u["dataset_id"], u["layer_pair"]) for u in units}
    missing_pairs = sorted({p for _, p in expected_pairs - got})
    s = summarize_units(units)
    status = "SUCCEEDED" if not missing_pairs and not s["n_error"] else ("FAILED" if not units else "PARTIAL")
    message = (f"{s['checks']} checks: {s['n_pass']} pass, {s['n_warning']} warning, {s['n_fail']} fail, "
               f"{s['n_error']} error, {s['n_skipped']} skipped; {s['n_expected']} expected difference(s)")
    if missing_pairs:
        message += f"; task(s) without results: {', '.join(missing_pairs)}"
    ended = now_utc()
    store.finalize_run(args.run_id, {"ended_at": ended, "status": status, "result": s["result"],
                                     "units": s["units"], "checks": s["checks"], "n_pass": s["n_pass"],
                                     "n_warning": s["n_warning"], "n_fail": s["n_fail"], "n_error": s["n_error"],
                                     "n_skipped": s["n_skipped"], "n_expected": s["n_expected"], "message": message})
    criticality = {d: c.criticality for d, c in cfg.datasets.items()}
    alerts = alerts_for(args.run_id, units, criticality, ended)
    if status != "SUCCEEDED":
        alerts.append({"alert_id": f"{args.run_id}|RUN", "run_id": args.run_id, "dataset_id": None, "layer_pair": None,
                       "severity": "CRITICAL" if status == "FAILED" else "HIGH",
                       "title": f"Reconciliation run {args.run_id} finished {status}", "message": message,
                       "created_at": ended})
    store.append("recon_alert", alerts)
    marks = []
    for u in units:
        if u["status"] in ("ERROR", "SKIPPED") or not u.get("window_batches"):
            continue
        marks.append({"dataset_id": u["dataset_id"], "layer_pair": u["layer_pair"],
                      "last_batch_id": max(u["window_batches"]), "last_watermark": u.get("window_wm_to"),
                      "last_run_id": args.run_id, "updated_at": ended})
    store.advance_watermarks(marks)
    trimmed = store.retention(max(1, int(args.retention_runs)))
    store.audit(args.run_id, "summarize_alert", None, "RUN_FINALIZED", "OK" if status == "SUCCEEDED" else status,
                started, ok=s["units"], errors=s["n_error"],
                message=f"{message}; result {s['result']}; {len(alerts)} alert(s); watermarks advanced for "
                        f"{len(marks)} unit(s); retention removed {trimmed}")
    print(f"run {args.run_id}: {status} / {s['result']} — {message}")


if __name__ == "__main__":
    main()
