from recon import window as w

B = [{"batch_id": "B20261208_0600", "extract_wm_from": None, "extract_wm_to": "2026-12-08T05:00:00", "status": "LOADED"},
     {"batch_id": "B20261209_0600", "extract_wm_from": "2026-12-08 05:00:00", "extract_wm_to": "2026-12-09 05:00:00", "status": "LOADED"}]


def test_no_batch_control_is_full():
    win = w.resolve("INCREMENTAL", "auto", [], None)
    assert win.kind == "FULL" and win.batches is None
    assert w.layer_predicate(win, True, True) is None


def test_full_snapshot_uses_latest_batch_and_cutoff():
    win = w.resolve("FULL", "auto", B, "B20261208_0600")
    assert win.kind == "SNAPSHOT" and win.batches == ["B20261209_0600"] and win.wm_to == "2026-12-09 05:00:00"
    assert w.layer_predicate(win, True, False) == "_batch IN ('B20261209_0600')"
    assert w.layer_predicate(win, False, True) == "_wm <= timestamp'2026-12-09 05:00:00'"


def test_first_incremental_run_is_full_then_windowed_then_empty():
    first = w.resolve("INCREMENTAL", "auto", B, None)
    assert first.kind == "FULL" and first.batches == ["B20261208_0600", "B20261209_0600"]
    nxt = w.resolve("INCREMENTAL", "auto", B, "B20261208_0600")
    assert nxt.kind == "INCREMENTAL" and nxt.batches == ["B20261209_0600"]
    assert nxt.wm_from == "2026-12-08 05:00:00" and nxt.wm_to == "2026-12-09 05:00:00"
    assert w.layer_predicate(nxt, False, True) == "_wm > timestamp'2026-12-08 05:00:00' AND _wm <= timestamp'2026-12-09 05:00:00'"
    empty = w.resolve("INCREMENTAL", "auto", B, "B20261209_0600")
    assert empty.kind == "EMPTY" and w.layer_predicate(empty, True, True) == "1 = 0"


def test_mode_full_forces_every_batch_and_failed_batches_are_ignored():
    rows = B + [{"batch_id": "B20261210_0600", "extract_wm_from": "x", "extract_wm_to": "y", "status": "FAILED"}]
    win = w.resolve("INCREMENTAL", "full", rows, "B20261209_0600")
    assert win.kind == "FULL" and win.batches == ["B20261208_0600", "B20261209_0600"]


def test_sql_in_escapes_quotes():
    assert w.sql_in(["a'b"]) == "'a\\'b'"
