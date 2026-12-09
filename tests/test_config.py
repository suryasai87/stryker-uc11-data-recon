import copy

from recon import config, seed_config

CAT = "test_catalog"


def rows():
    return copy.deepcopy(seed_config.seed_rows(CAT))


def test_sample_configuration_is_valid_and_resolves():
    r = rows()
    assert config.validate(r) == []
    cfg = config.build(r, 1)
    assert set(cfg.datasets) == {"SAP.VBAP", "SFDC.ACCOUNT", "ORACLE.AR_INVOICE", "JDE.F4211", "ADLS.INVENTORY_SNAPSHOT"}
    for ds in cfg.datasets.values():
        assert ds.pk(), ds.dataset_id
        assert set(ds.layers) == {"SOURCE", "LANDING", "BRONZE", "SILVER"}
        assert len(ds.rules) >= 20


def test_catalog_placeholder_is_resolved():
    r = rows()
    names = [lo["object_name"] for lo in r["layer_object"]]
    assert all(CAT in n for n in names)
    assert all("{catalog}" not in n for n in names)


def test_dataset_override_replaces_the_default_rule():
    cfg = config.build(rows(), 1)
    sap_hash = [x for x in cfg.datasets["SAP.VBAP"].rules if x.check_type == "HASH_RECON"]
    assert [x.rule_id for x in sap_hash] == ["R-SAP-SS-HASH"]
    adls_val = [x for x in cfg.datasets["ADLS.INVENTORY_SNAPSHOT"].rules if x.check_type == "COLUMN_VALUE"]
    assert adls_val[0].severity == "LOW" and adls_val[0].fail == 5
    sfdc_pk_bk = [x for x in cfg.datasets["SFDC.ACCOUNT"].rules if x.check_type == "DUPLICATE_KEY"]
    assert {x.params.get("key_type") for x in sfdc_pk_bk} == {"PRIMARY", "BUSINESS"}


def test_inactive_dataset_rule_disables_the_check():
    r = rows()
    r["rule"].append({"rule_id": "R-OFF", "dataset_id": "JDE.F4211", "layer_pair": "SRC_SLV", "check_type": "HASH_RECON",
                      "severity": "HIGH", "warn_threshold": 0, "fail_threshold": 0, "threshold_unit": "ABS",
                      "params": None, "is_active": False, "description": "disable"})
    cfg = config.build(r, 1)
    assert not [x for x in cfg.datasets["JDE.F4211"].rules if x.check_type == "HASH_RECON"]


def test_end_to_end_pair_composes_left_rules_of_every_hop_only():
    cfg = config.build(rows(), 1)
    ora = cfg.datasets["ORACLE.AR_INVOICE"]
    assert {e.expected_id for e in ora.expected_for("SRC_SLV")} == {"E-ORA-CDC", "E-ORA-LATEST"}
    assert {e.expected_id for e in ora.expected_for("SRC_LND")} == {"E-ORA-CDC-L", "E-ORA-LOG-L"}
    adls = cfg.datasets["ADLS.INVENTORY_SNAPSHOT"]
    assert {e.expected_id for e in adls.expected_for("SRC_SLV")} == {"E-ADLS-REJ", "E-ADLS-ZERO"}


def test_validation_catches_broken_configuration():
    r = rows()
    r["column_map"][1]["src_transform"] = "NOT_A_TRANSFORM"
    r["rule"].append({"rule_id": "R-BAD", "dataset_id": "*", "layer_pair": "SRC_LND", "check_type": "DUPLICATE_EXACT",
                      "severity": "HIGH", "warn_threshold": 5, "fail_threshold": 1, "threshold_unit": "ABS",
                      "params": None, "is_active": True, "description": ""})
    r["layer_object"] = [lo for lo in r["layer_object"] if not (lo["dataset_id"] == "JDE.F4211" and lo["layer"] == "BRONZE")]
    for c in r["column_map"]:
        if c["dataset_id"] == "ADLS.INVENTORY_SNAPSHOT":
            c["is_primary_key"] = False
    errs = " | ".join(config.validate(r))
    assert "unknown transform" in errs
    assert "does not run on SRC_LND" in errs
    assert "fail_threshold must be ≥ warn_threshold" in errs
    assert "no layer object for BRONZE" in errs
    assert "declares no primary key" in errs


def test_coerce_normalises_types():
    e = config.ENTITIES["rule"]
    out = config.coerce(e, {"rule_id": " R1 ", "warn_threshold": "2", "is_active": "true", "params": {"b": 1, "a": 2}})
    assert out["rule_id"] == "R1" and out["warn_threshold"] == 2.0 and out["is_active"] is True
    assert out["params"] == '{"a":2,"b":1}'
