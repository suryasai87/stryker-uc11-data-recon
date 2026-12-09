"""Domain rules: four-eyes, onboarding proposal, summary shape, data-model declarations."""
import re

import pytest

from estate import generate as g
from recon import schema as rschema


def test_four_eyes():
    from backend.core.errors import Conflict
    from backend.domain import configsvc
    from backend.domain.roles import Principal

    steward = Principal("s@x.com", None, False, None, ["DATA_STEWARD"], "DATA_STEWARD", None, [])
    admin = Principal("a@x.com", None, True, "deployer", ["RECON_ADMIN"], "RECON_ADMIN", None, [])
    assert configsvc._four_eyes(steward, "other@x.com", None) is None
    with pytest.raises(Conflict):
        configsvc._four_eyes(steward, "s@x.com", "please")
    with pytest.raises(Conflict):
        configsvc._four_eyes(admin, "a@x.com", None)
    assert configsvc._four_eyes(admin, "a@x.com", "demo: single operator") == "demo: single operator"


def test_permissions_follow_the_role_hierarchy():
    from backend.core.identity import Actor
    from backend.domain import roles

    p = roles.principal(Actor("nobody@x.com"))
    assert p.effective_role == "VIEWER" and not p.can("triage.comment")
    assert set(roles.PERMISSIONS) >= {"config.approve", "run.trigger", "admin.roles"}
    assert roles.RANK["RECON_ADMIN"] > roles.RANK["DATA_STEWARD"] > roles.RANK["DATA_ENGINEER"] > roles.RANK["SOURCE_OWNER"]


def test_onboarding_proposal_maps_price_list_layers():
    from backend.domain import onboarding

    objects = {"SOURCE": {"batch_column": "batch"}, "LANDING": {"batch_column": "_batch_id"},
               "BRONZE": {"batch_column": "_batch_id"}, "SILVER": {"batch_column": "_batch_id"}}
    t = {f"{x.key}.{x.name}": x for x in g.build("day1").tables}
    src = [{"name": c, "type": ty} for c, ty, _ in [f for f in g.build("day1").files if f.fmt == "parquet"][0].columns] + [{"name": "batch", "type": "string"}]
    schemas = {"SOURCE": src,
               "LANDING": [{"name": c, "type": ty} for c, ty, _ in t["landing.adls_price_list"].columns],
               "BRONZE": [{"name": c, "type": ty} for c, ty, _ in t["bronze.adls_price_list"].columns],
               "SILVER": [{"name": c, "type": ty} for c, ty, _ in t["silver.price_list"].columns]}
    prop = onboarding.propose(objects, ["price_list_id", "sku", "customer_tier"], schemas)
    names = [c["canonical_name"] for c in prop["columns"]]
    assert names == ["price_list_id", "sku", "currency", "list_price", "valid_from", "valid_to", "customer_tier"]
    lp = next(c for c in prop["columns"] if c["canonical_name"] == "list_price")
    assert lp["canonical_type"] == "decimal(12,2)" and lp["landing_transform"] == "TO_DECIMAL_2" and lp["src_type"] == "double"
    vf = next(c for c in prop["columns"] if c["canonical_name"] == "valid_from")
    assert vf["landing_transform"] == "TO_DATE"
    assert sum(c["is_primary_key"] for c in prop["columns"]) == 3
    assert onboarding.snake("BillingCountry") == "billing_country" and onboarding.snake("AMOUNT_DUE") == "amount_due"


def test_summary_shape():
    from backend.domain import results

    units = [{"dataset_id": "A.T", "system_id": "A", "layer_pair": "SRC_LND", "status": "FAIL", "left_count": 10, "right_count": 8,
              "unexplained_diff": -2, "window_kind": "FULL", "n_pass": 1, "n_warning": 0, "n_fail": 1, "n_error": 0, "n_checks": 2,
              "checks": [{"check_type": "KEY_RECON", "status": "FAIL", "severity": "CRITICAL", "observed": 2, "classification": "DISCREPANCY",
                          "root_cause": "x", "metrics": {"missing_count": 2}, "findings": []},
                         {"check_type": "SCHEMA", "status": "PASS", "severity": "HIGH", "observed": 0, "classification": "MATCH",
                          "root_cause": "ok", "metrics": {}, "findings": [{"column_name": "c", "finding": "CASE_ONLY", "level": "WARNING"}]}]},
             {"dataset_id": "A.T", "system_id": "A", "layer_pair": "LND_BRZ", "status": "PASS", "left_count": 8, "right_count": 8,
              "unexplained_diff": 0, "window_kind": "FULL", "n_pass": 1, "n_warning": 0, "n_fail": 0, "n_error": 0, "n_checks": 1, "checks": []}]
    s = results.summarize({"run_id": "r", "checks": 3, "n_pass": 2, "n_fail": 1}, units)
    assert s["by_dataset"][0]["status"] == "FAIL" and s["by_source"][0]["system_id"] == "A"
    assert s["layer_counts"][0]["source"] == 10 and s["layer_counts"][0]["bronze"] == 8
    assert s["top_issues"][0]["check_type"] == "KEY_RECON" and s["record_issues"][0]["missing"] == 2
    assert s["schema_diffs"][0]["finding"] == "CASE_ONLY"


def _uc_tables() -> dict[str, set[str]]:
    out = {}
    for t in g.build("day2").tables:
        out[f"{g.SCHEMAS[t.key][0]}.{t.name}"] = {c for c, _, _ in t.columns}
    for name, s in {**rschema.TABLES, **rschema.config_tables()}.items():
        out[f"stryker_uc11_data_recon.{name}"] = {f[0] for f in s["fields"]}
    return out


def _pg_tables() -> dict[str, set[str]]:
    from backend.core import migrations
    from backend.domain import pgschema  # noqa: F401 — registers the DDL

    text = "\n".join(sql for _, sql in migrations._registry)
    out = {}
    for m in re.finditer(r"CREATE TABLE IF NOT EXISTS \{app_schema\}\.(\w+) \((.*?)\);", text, re.S):
        cols = {line.strip().split()[0] for line in re.split(r",\s*(?![^()]*\))", m.group(2)) if line.strip()}
        out[f"lb_stryker_uc11_data_recon.{m.group(1)}"] = cols
    return out


def test_every_table_is_in_exactly_one_declared_domain():
    from backend.domain import platform

    ids = {d[0] for d in platform.DOMAINS}
    for full in list(_uc_tables()) + list(_pg_tables()):
        schema, table = full.rsplit(".", 1)
        assert platform.domain_of(schema, table) in ids - {"other"}, full


def test_declared_relationships_point_at_real_tables_and_columns():
    from backend.domain import platform

    tables = {**_uc_tables(), **_pg_tables()}
    for r in platform.relationships():
        for end, cols in ((r["from_table"], r["from_columns"]), (r["to_table"], r["to_columns"])):
            assert end in tables, (r["id"], end)
            for c in cols:
                assert c in tables[end], (r["id"], end, c)


def test_architecture_has_outside_systems_and_flows():
    from backend.domain import platform

    arch = platform.architecture({"source": 4, "landing": 8})
    outside = [n for n in arch["nodes"] if n["zone"] == "outside"]
    assert {n["id"] for n in outside} == {"sap", "sfdc", "oracle", "jde", "adls"}
    ids = {n["id"] for n in arch["nodes"]}
    assert all(e["from"] in ids and e["to"] in ids for e in arch["edges"])
