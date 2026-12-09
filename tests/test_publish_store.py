import json

from recon import publish, schema, seed_config
from recon.summary import alerts_for, summarize_units


def test_publish_sql_overwrites_every_table_and_writes_the_marker_last():
    rows = seed_config.seed_rows("cat")
    stmts = publish.publish_sql("`cat`.`s`", rows, 7, "a@b.com", [3, 4], "note with 'quote'")
    assert len(stmts) == 7
    assert all(s.startswith("INSERT OVERWRITE TABLE") for s in stmts[:6])
    assert stmts[-1].startswith("INSERT INTO `cat`.`s`.`cfg_version`")
    assert "\\'quote\\'" in stmts[-1] and "'3,4'" in stmts[-1]
    assert '"cfg_column_map": 50' in stmts[-1]


def test_literals():
    assert publish.lit(None, "str") == "NULL"
    assert publish.lit(True, "bool") == "true"
    assert publish.lit("a'b\\c", "str") == "'a\\'b\\\\c'"
    assert publish.lit(2.5, "float") == "CAST(2.5 AS DOUBLE)"


def test_ddl_has_comments_and_nested_types():
    ddl = schema.create_sql("`c`.`s`.`recon_check_result`", schema.TABLES["recon_check_result"])
    assert "checks` array<struct<check_type: string" in ddl and "findings: array<struct<column_name: string" in ddl
    assert "COMMENT 'Reconciliation results" in ddl
    row = schema.to_row(schema.CHECK, {"check_type": "X", "findings": [{"column_name": "a", "affected": 1}]})
    assert row[0] == "X" and row[-1][0][0] == "a"


def _unit(ds, pair, statuses, severity="HIGH"):
    return {"dataset_id": ds, "layer_pair": pair, "checks": [
        {"check_type": f"C{i}", "status": s, "severity": severity, "classification": "DISCREPANCY" if s != "PASS" else "MATCH",
         "root_cause": f"rc {i}"} for i, s in enumerate(statuses)]}


def test_summary_and_alert_rules():
    units = [_unit("A", "SRC_LND", ["PASS", "FAIL"]), _unit("B", "SLV_DQ", ["WARNING"], "MEDIUM"),
             _unit("C", "BRZ_SLV", ["FAIL"], "LOW"), _unit("D", "SRC_SLV", ["ERROR"], "MEDIUM")]
    s = summarize_units(units)
    assert s["checks"] == 5 and s["n_fail"] == 2 and s["n_error"] == 1 and s["result"] == "FAIL"
    alerts = alerts_for("r1", units, {"A": "MEDIUM", "B": "MEDIUM", "C": "LOW", "D": "CRITICAL"}, None)
    ids = {a["alert_id"] for a in alerts}
    assert ids == {"r1|A|SRC_LND", "r1|D|SRC_SLV"}           # LOW check on LOW dataset and warnings never alert
    assert next(a for a in alerts if a["dataset_id"] == "D")["severity"] == "CRITICAL"
