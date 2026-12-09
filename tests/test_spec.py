import pytest

from recon import spec


def test_every_transform_renders_with_the_column():
    for code, t in spec.TRANSFORMS.items():
        sql = spec.transform_sql(code, "`X`")
        assert "`X`" in sql, code
        assert "{c}" not in sql


def test_unknown_transform_and_unsafe_custom_expression_are_rejected():
    with pytest.raises(ValueError):
        spec.transform_sql("NOPE", "`x`")
    with pytest.raises(ValueError):
        spec.transform_sql("EXPR:upper(x)", "`x`")              # no {c}
    with pytest.raises(ValueError):
        spec.transform_sql("EXPR:{c}; DROP TABLE t", "`x`")
    with pytest.raises(ValueError):
        spec.transform_sql("EXPR:(SELECT 1) + {c}", "`x`")
    assert spec.transform_sql("EXPR:round({c}, 0)", "`x`") == "round(`x`, 0)"


@pytest.mark.parametrize("expected,actual,verdict", [
    ("decimal(18,2)", "decimal(18,2)", "MATCH"), ("DECIMAL(18, 2)", "decimal(18,2)", "MATCH"),
    ("int", "bigint", "WIDENING"), ("bigint", "int", "INCOMPATIBLE"), ("decimal(12,2)", "decimal(18,2)", "WIDENING"),
    ("decimal(18,2)", "double", "INCOMPATIBLE"), ("decimal(18,2)", "bigint", "INCOMPATIBLE"),
    ("decimal(18,2)", "decimal(18,4)", "INCOMPATIBLE"), ("float", "double", "WIDENING"), ("string", "int", "INCOMPATIBLE"),
    ("date", "timestamp", "WIDENING"), ("long", "bigint", "MATCH"), ("varchar(20)", "string", "MATCH"),
])
def test_type_compatibility(expected, actual, verdict):
    assert spec.compare_types(expected, actual) == verdict


def test_grading_thresholds():
    assert spec.grade(0, 0, 0) == "PASS"
    assert spec.grade(1, 0, 0) == "FAIL"
    assert spec.grade(2, 0, 5) == "WARNING"
    assert spec.grade(6, 0, 5) == "FAIL"
    assert spec.grade(3, None, None) == "PASS"
    assert spec.observed_value(2, 40, "PCT") == 5.0
    assert spec.observed_value(2, 0, "PCT") == 100.0
    assert spec.observed_value(0, 0, "PCT") == 0.0


def test_worst_ordering():
    assert spec.worst(["PASS", "WARNING", "SKIPPED"]) == "WARNING"
    assert spec.worst(["FAIL", "ERROR", "PASS"]) == "ERROR"
    assert spec.worst([]) == "SKIPPED"


def test_catalogue_lists_every_check_on_its_pairs():
    cat = spec.catalogue()
    assert {c["code"] for c in cat["check_types"]} == set(spec.CHECK_TYPES)
    for c in cat["check_types"]:
        assert set(c["pairs"]) <= set(spec.PAIRS)
    assert [p["code"] for p in cat["pairs"]] == list(spec.PAIR_ORDER)


def test_predicate_guard():
    assert spec.predicate_problem("is_deleted = true") is None
    assert spec.predicate_problem("x = 1; drop table y")
    assert spec.predicate_problem("x IN (SELECT 1)")
    assert spec.predicate_problem("")
