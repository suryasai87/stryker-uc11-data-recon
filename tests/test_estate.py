"""The simulated estate: deterministic, ≤ 100 rows per table, and every planted defect really exists in the data."""
from estate import generate as g


def tables(scenario):
    return {f"{t.key}.{t.name}": t for t in g.build(scenario).tables}


def test_deterministic_and_bounded():
    a, b = g.build("day1"), g.build("day1")
    assert [(t.name, t.rows) for t in a.tables] == [(t.name, t.rows) for t in b.tables]
    for sc in ("day1", "day2"):
        for t in g.build(sc).tables:
            assert 1 <= len(t.rows) <= 100, (sc, t.name, len(t.rows))
        for f in g.build(sc).files:
            assert len(f.rows) <= 100


def test_sap_missing_lines_and_rounding_are_planted():
    t = tables("day1")
    src = {(r["VBELN"], r["POSNR"]) for r in t["src_sap.vbap"].rows}
    land = {(r["VBELN"], r["POSNR"]) for r in t["landing.sap_vbap"].rows}
    assert src - land == g.SAP_MISSING
    slv = {(r["order_id"], f"{r['line_no']:06d}"): r for r in t["silver.sales_order_item"].rows}
    src_rows = {(r["VBELN"], r["POSNR"]): r for r in t["src_sap.vbap"].rows}
    for k in g.SAP_ROUNDED:
        assert slv[k]["net_value"] != src_rows[k]["NETWR"]
        assert slv[k]["net_value"] == slv[k]["net_value"].quantize(1)


def test_day2_adds_schema_evolution_batch_and_fixes_casing():
    d1, d2 = tables("day1"), tables("day2")
    assert "ZZUDI_DI" not in [c for c, _, _ in d1["src_sap.vbap"].columns]
    assert "ZZUDI_DI" in [c for c, _, _ in d2["src_sap.vbap"].columns]
    assert "billingcountry" in [c for c, _, _ in d1["landing.sfdc_account"].columns]
    assert "BillingCountry" in [c for c, _, _ in d2["landing.sfdc_account"].columns]
    assert {r["batch_id"] for r in d2["landing.batch_control"].rows} == {g.B1, g.B2}


def test_sfdc_type_drift_soft_deletes_and_business_duplicates():
    t = tables("day1")
    assert dict((c, ty) for c, ty, _ in t["bronze.sfdc_account"].columns)["AnnualRevenue"] == "bigint"
    assert sum(r["IsDeleted"] for r in t["src_sfdc.account"].rows) == 3
    slv = t["silver.customer_account"].rows
    keys = [(r["account_name"], r["billing_country"]) for r in slv]
    assert len(keys) - len(set(keys)) == 2
    assert sum(r["industry"] is None for r in slv) == 3


def test_oracle_cdc_log_and_silver_duplicates():
    t = tables("day1")
    ops = [r["OP_TYPE"] for r in t["landing.oracle_ra_customer_trx_all"].rows]
    assert ops.count("D") == 3 and ops.count("U") == 4
    ids = [r["trx_id"] for r in t["silver.ar_invoice"].rows]
    assert len(ids) - len(set(ids)) == 2
    assert dict((c, ty) for c, ty, _ in t["bronze.oracle_ra_customer_trx_all"].columns)["AMOUNT_DUE_ORIGINAL"] == "double"


def test_jde_scale_error_and_missing_landing_column():
    t = tables("day1")
    assert "SDTDAY" not in [c for c, _, _ in t["landing.jde_f4211"].columns]
    src = {(r["SDDOCO"], r["SDLNID"]): r for r in t["src_jde.f4211"].rows}
    for r in t["silver.jde_sales_order_line"].rows:
        k = (r["order_number"], int(r["line_number"] * 1000))
        expected = (src[k]["SDAEXP"] / 100)
        if k in g.JDE_SCALED:
            assert abs(float(r["extended_amount"]) - expected / 100) < 0.01
        else:
            assert abs(float(r["extended_amount"]) - expected) < 0.01


def test_adls_rejects_and_zero_filter():
    t = tables("day1")
    files = g.build("day1").files
    inv = [f for f in files if f.relpath.startswith("inventory_snapshot")][0]
    assert len(inv.rows) == 30
    assert len(t["landing.adls_inventory_snapshot"].rows) == 28
    assert len(t["landing.adls_inventory_snapshot_rejects"].rows) == 2
    assert len(t["silver.inventory_position"].rows) == 25


def test_planted_oracle_is_complete():
    p = g.build("day1").planted
    assert len(p) == len({x["defect_id"] for x in p}) >= 20
    assert {x["dataset_id"] for x in p} >= {"SAP.VBAP", "SFDC.ACCOUNT", "ORACLE.AR_INVOICE", "JDE.F4211",
                                            "ADLS.INVENTORY_SNAPSHOT", "ADLS.PRICE_LIST"}
