from recon import rootcause as rc


def test_scale_error_is_recognised():
    out = rc.analyse_pairs([("2450.00", "24.50"), ("5400.12", "54.00")])
    assert out is None or "×" in out
    assert "decimal-scale" in rc.analyse_pairs([("2450.00", "24.50"), ("100.00", "1.00")])


def test_rounding_case_whitespace_and_nulls():
    assert "rounding" in rc.analyse_pairs([("1234.56", "1235.00"), ("10.40", "10.00")])
    assert "case-only" in rc.analyse_pairs([("EA", "ea")])
    assert "whitespace" in rc.analyse_pairs([("KZOO1", " KZOO1  ")])
    assert "became NULL" in rc.analyse_pairs([("Hospital", None)])
    assert "offset" in rc.analyse_pairs([("10", "15"), ("20", "25"), ("3", "8")])


def test_row_count_text_names_numbers_and_rules():
    m = {"left_count": 46, "right_count": 38, "expected_right_count": 36, "unexplained_diff": 2,
         "explanations": [{"kind": "CDC_DELETE", "id": "E-ORA-CDC", "effect": "removed 6 row(s)", "removed": 6},
                          {"kind": "DEDUPE", "id": "E-X", "effect": "removed 0 row(s)", "removed": 0}], "in_flight_excluded": 0}
    t = rc.row_count("ORACLE Bronze ↔ Silver", m, "FAIL")
    assert "2 more row(s)" in t and "E-ORA-CDC" in t and "E-X" not in t
    ok = rc.row_count("X", {"left_count": 35, "right_count": 32, "expected_right_count": 32, "unexplained_diff": 0,
                            "explanations": [{"kind": "FILTER", "id": "E-DEL", "effect": "removed 3 row(s)", "removed": 3}]}, "PASS")
    assert "fully explained" in ok and "E-DEL" in ok


def test_schema_and_duplicates_text():
    s = rc.schema("P", [{"finding": "CASE_ONLY", "level": "WARNING", "column_name": "billing_country", "object_name": "t",
                         "left_value": "BillingCountry", "right_value": "billingcountry"}])
    assert "case-only" in s and "billingcountry" in s
    d = rc.duplicates("BUSINESS", {"duplicate_groups": 2, "surplus_rows": 2, "key_columns": ["name", "country"],
                                   "key_type": "BUSINESS", "samples": ["A|US"], "batches": ["B1"]})
    assert "master-data" in d and "B1" in d
