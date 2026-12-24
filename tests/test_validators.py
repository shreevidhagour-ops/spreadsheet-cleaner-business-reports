"""Data-quality validation (src/validators.py)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

import schemas as Sch
from engine_helpers import (
    DATASETS,
    PRESET_FOR,
    assert_unchanged,
    fixture_path,
    loaded_df,
    metadata,
    snapshot,
)
from src.data_loader import load_file
from src.presets import get_preset
from src.schema import CalculatedColumn, ColumnComparison, DatasetSchema, DateRule, NumericRule
from src.validators import (
    detect_calculation_mismatches,
    detect_comparison_violations,
    detect_duplicate_rows,
    detect_formatting_issues,
    detect_invalid_categories,
    detect_invalid_dates,
    detect_invalid_numeric,
    detect_missing_values,
    detect_repeated_ids,
    inspect_column_types,
    spreadsheet_row,
    validate_columns,
    validate_dataset,
)

# Phase 1 rule names that this engine reports under another name, or elsewhere.
RENAMED = {"unparseable_date": "invalid_date"}
CHECKED_ELSEWHERE = {"exceeds_total_fee", "inconsistent_with_amounts", "below_unit_cost"}


@pytest.fixture(scope="module")
def summaries():
    return {(n, ext): validate_dataset(loaded_df(n, ext), get_preset(PRESET_FOR[n]).schema)
            for n in DATASETS for ext in ("csv", "xlsx")}


# --------------------------------------------------------------------------- #
# Cross-check against the Phase 1 metadata (ground truth)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("ext", ["csv", "xlsx"])
@pytest.mark.parametrize("name", DATASETS)
def test_counts_match_phase1_metadata(summaries, name, ext):
    s, meta = summaries[(name, ext)], metadata(name)
    assert s.row_count == meta["original_row_count"]
    assert s.column_count == meta["column_count"]
    assert s.duplicates.duplicate_rows == meta["duplicate_row_count"]
    assert s.repeated_ids.repeated_rows == meta["duplicate_id_count"]
    assert s.missing_values_per_column == meta["missing_values_per_column"]
    for col, rules in meta["invalid_values_per_column"].items():
        for rule, n in rules.items():
            if rule in CHECKED_ELSEWHERE:
                continue
            assert s.invalid_values[col][RENAMED.get(rule, rule)] == n, (col, rule)
    for col, issues in meta["formatting_issues_per_column"].items():
        got = s.formatting_issues.get(col, {})
        assert got.get("leading_trailing_whitespace", 0) == issues["leading_trailing_whitespace"], col
        if col in get_preset(PRESET_FOR[name]).schema.allowed_values and \
                "inconsistent_capitalization" in issues:
            assert got.get("inconsistent_capitalization", 0) == \
                issues["inconsistent_capitalization"], col


def test_student_fee_rule_matches_metadata(summaries):
    s = summaries[("student_management", "csv")]
    expected = metadata("student_management")["invalid_values_per_column"]["Fee_Paid"]
    assert s.comparison_violations == {"Fee_Paid <= Total_Fee": expected["exceeds_total_fee"]}


def test_repeated_ids_split_exact_and_conflicting(summaries):
    """Phase 1 injected 10 exact + 10 conflicting duplicate IDs for students and inventory."""
    for name in ("student_management", "inventory_management"):
        ids = summaries[(name, "csv")].repeated_ids
        plan = metadata(name)["generation_plan"]
        assert ids.exact_copies == plan["exact_duplicates"]
        assert ids.conflicting == plan["conflicting_duplicates"]
        assert ids.missing_ids == 0 and len(ids.positions) == ids.repeated_rows


def test_validation_dataset_reports_its_own_counts(summaries):
    dev, val = summaries[("retail_sales", "csv")], summaries[("retail_validation", "csv")]
    assert val.duplicates.duplicate_rows == 20 and dev.duplicates.duplicate_rows == 50
    assert val.invalid_values["Order_Date"]["invalid_date"] == 9
    assert val.invalid_values["Total_Amount"]["mismatch"] == 11


def test_dataset_issue_list(summaries):
    s = summaries[("retail_sales", "csv")]
    assert s.is_valid and s.error_count == 0 and s.warning_count > 0
    cats = {i.category for i in s.issues}
    assert {"duplicate_rows", "missing_values", "invalid_date", "invalid_non_positive",
            "invalid_mismatch", "invalid_non_canonical", "whitespace", "capitalization"} <= cats
    frame = s.issues_frame()
    assert list(frame.columns) == ["severity", "category", "column", "count", "message"]
    assert len(frame) == len(s.issues)
    dupes = next(i for i in s.issues if i.category == "duplicate_rows")
    assert dupes.count == 50 and "50 row(s)" in dupes.message


def test_summary_is_json_serialisable(summaries):
    s = summaries[("student_management", "csv")]
    data = json.loads(json.dumps(s.to_dict()))
    assert data["overview"]["rows"] == 300 and data["overview"]["repeated_ids"] == 20
    assert data["overview"]["is_valid"] is True
    assert data["invalid_examples"]["Fee_Status"]["non_canonical"]


def test_validate_does_not_modify_input():
    df = loaded_df("inventory_management")
    before = snapshot(df)
    validate_dataset(df, get_preset("inventory").schema)
    assert_unchanged(before, df)


# --------------------------------------------------------------------------- #
# Edge-case fixtures
# --------------------------------------------------------------------------- #
def manifest_entry(fixture_manifest, name):
    return next(f for f in fixture_manifest["fixtures"] if f["file"] == name)


def test_missing_required_columns_fixture_still_fully_reported():
    df = load_file(fixture_path("missing_required_columns.csv")).df
    s = validate_dataset(df, get_preset("retail").schema)
    assert not s.is_valid and s.error_count == 3
    assert s.columns.missing_required == ["Order_Date", "Quantity", "Total_Amount"]
    assert {i.column for i in s.issues if i.category == "missing_column"} == \
        {"Order_Date", "Quantity", "Total_Amount"}
    assert "Quantity" not in s.invalid_values          # absent columns are skipped
    assert "Unit_Price" in s.invalid_values


def test_header_only_fixture_is_an_error():
    df = load_file(fixture_path("header_only.csv")).df
    s = validate_dataset(df, get_preset("retail").schema)
    assert not s.is_valid
    assert [i.category for i in s.issues if i.severity == "error"] == ["no_rows"]
    assert s.duplicates.duplicate_rows == 0 and s.columns.entirely_empty == []


def test_all_null_columns_fixture(fixture_manifest):
    df = load_file(fixture_path("all_null_columns.csv")).df
    s = validate_dataset(df)
    expected = manifest_entry(fixture_manifest, "all_null_columns.csv")["entirely_null_columns"]
    assert s.columns.entirely_empty == expected
    assert {i.column for i in s.issues if i.category == "empty_column"} == set(expected)
    assert not any(i.category == "missing_values" and i.column in expected for i in s.issues)
    assert all(s.column_types[c].inferred_type == "empty" for c in expected)


def test_only_duplicates_fixture(fixture_manifest):
    df = load_file(fixture_path("only_duplicates.csv")).df
    rep = detect_duplicate_rows(df)
    assert rep.duplicate_rows == manifest_entry(fixture_manifest, "only_duplicates.csv")[
        "duplicate_row_count"] == 24
    assert rep.duplicate_groups == 1 and rep.positions == list(range(1, 25))


def test_invalid_dates_fixture(fixture_manifest):
    df = load_file(fixture_path("invalid_dates.csv")).df
    rep = detect_invalid_dates(df, {"Order_Date": DateRule(formats=("%Y-%m-%d",))})["Order_Date"]
    entry = manifest_entry(fixture_manifest, "invalid_dates.csv")
    assert rep.counts["invalid_date"] == entry["invalid_order_date_count"]
    assert "TBD" in rep.examples["invalid_date"] or len(rep.examples["invalid_date"]) == 5


def test_invalid_numeric_fixture(fixture_manifest):
    df = load_file(fixture_path("invalid_numeric.csv")).df
    reps = detect_invalid_numeric(df, ["Quantity", "Unit_Price", "Total_Amount"])
    expected = manifest_entry(fixture_manifest, "invalid_numeric.csv")["non_numeric_counts"]
    assert {c: r.counts["non_numeric"] for c, r in reps.items()} == expected
    types = inspect_column_types(df)
    assert types["Unit_Price"].inferred_type == "text"     # too many bad values to call numeric


# --------------------------------------------------------------------------- #
# Individual checks on small frames
# --------------------------------------------------------------------------- #
def test_validate_columns():
    df = pd.DataFrame({"a": [1], "a.1": [2], "Unnamed: 2": [None], " b": [3], "x": [None]})
    rep = validate_columns(df, required=["a", "c"], expected=["a", " b"])
    assert rep.missing_required == ["c"] and not rep.is_valid
    assert rep.unexpected == ["a.1", "Unnamed: 2", "x"]
    assert rep.unnamed == ["Unnamed: 2"]
    assert rep.possible_duplicates == ["a.1"]
    assert rep.entirely_empty == ["Unnamed: 2", "x"]
    assert rep.untrimmed_names == [" b"]
    assert validate_columns(df).unexpected == []
    assert validate_columns(pd.DataFrame({"a": []})).entirely_empty == []


def test_inspect_column_types():
    df = pd.DataFrame({
        "int": ["1", "2", "3", None], "float": ["1.5", "2", "3", "4"],
        "date": ["2025-01-01", "2025-02-01", "2025-03-01", None],
        "bool": ["yes", "no", "Yes", "N"], "text": ["a", "b", "c", "d"],
        "empty": [None, None, None, "  "], "mostly": ["1", "2", "3", "x"] * 1,
        "typed": [1.0, 2.0, np.nan, 4.0], "flags": [True, False, True, False],
        "stamps": pd.to_datetime(["2025-01-01"] * 4),
    })
    t = inspect_column_types(df, threshold=0.75)
    assert {k: v.inferred_type for k, v in t.items()} == {
        "int": "integer", "float": "float", "date": "date", "bool": "boolean", "text": "text",
        "empty": "empty", "mostly": "integer", "typed": "integer", "flags": "boolean",
        "stamps": "date"}
    assert t["mostly"].is_mixed and t["mostly"].confidence == 0.75
    assert not t["int"].is_mixed and not t["text"].is_mixed
    assert t["int"].non_missing == 3 and t["int"].sample_values == ["1", "2", "3"]
    strict = inspect_column_types(df)
    assert strict["mostly"].inferred_type == "text"


def test_detect_missing_values_counts_blank_text():
    df = pd.DataFrame({"a": ["x", None, "  ", ""], "b": [1, 2, 3, 4]})
    out = detect_missing_values(df).set_index("column")
    assert out.loc["a"].tolist() == [1, 2, 3, 75.0]
    assert out.loc["b", "total_missing"] == 0
    assert detect_missing_values(pd.DataFrame({"a": []}))["missing_percentage"].tolist() == [0.0]


def test_detect_duplicate_rows_subset_and_errors():
    df = pd.DataFrame({"id": [1, 1, 2, 2, 2], "v": ["a", "a", "b", "c", "b"]})
    full = detect_duplicate_rows(df)
    assert (full.duplicate_rows, full.duplicate_groups, full.positions) == (2, 2, [1, 4])
    by_id = detect_duplicate_rows(df, subset=["id"])
    assert by_id.duplicate_rows == 3 and by_id.subset == ["id"]
    with pytest.raises(KeyError, match="nope"):
        detect_duplicate_rows(df, subset=["nope"])
    assert detect_duplicate_rows(df.iloc[:0]).duplicate_rows == 0


def test_detect_repeated_ids():
    df = pd.DataFrame({"id": ["A1", "A1", " A1 ", "B2", None, None, "  "],
                       "v": [1, 1, 2, 3, 4, 4, 5]})
    rep = detect_repeated_ids(df, "id")
    assert rep.repeated_rows == 2 and rep.repeated_ids == 1
    assert rep.exact_copies == 1 and rep.conflicting == 1
    assert rep.missing_ids == 3 and rep.examples == ["A1"] and rep.positions == [1, 2]
    with pytest.raises(KeyError, match="was not found"):
        detect_repeated_ids(df, "missing")


def test_zero_and_negative_are_valid_without_a_rule():
    df = pd.DataFrame({"x": ["-5", "0", "3", "abc"]})
    rep = detect_invalid_numeric(df, ["x"])["x"]
    assert rep.counts == {"non_numeric": 1} and rep.examples == {"non_numeric": ["abc"]}
    ruled = detect_invalid_numeric(df, {"x": NumericRule(min_value=0, min_inclusive=False,
                                                          integer_only=True)})["x"]
    assert ruled.counts == {"non_numeric": 1, "non_positive": 2, "not_integer": 0}
    assert ruled.total == 3 and ruled.positions["non_positive"] == [0, 1]
    assert detect_invalid_numeric(df, ["missing"]) == {}


def test_detect_invalid_dates_with_range():
    df = pd.DataFrame({"d": ["2024-12-31", "2025-06-01", "nope", None]})
    rep = detect_invalid_dates(df, {"d": DateRule(min_date="2025-01-01")})["d"]
    assert rep.counts == {"invalid_date": 1, "out_of_range_date": 1}
    assert detect_invalid_dates(df, ["d"])["d"].counts == {"invalid_date": 1}
    assert detect_invalid_dates(df, ["other"]) == {}


def test_detect_invalid_categories():
    df = pd.DataFrame({"c": ["Red", " Red ", "red", "RED", "Blue", "Grey", None]})
    rep = detect_invalid_categories(df, {"c": ["Red", "Blue"], "absent": ["x"]})["c"]
    assert rep.counts == {"non_canonical": 3, "inconsistent_capitalization": 2}
    assert rep.examples["non_canonical"] == ["red", "RED", "Grey"]


def test_detect_formatting_issues():
    df = pd.DataFrame({"a": [" x", "y", None], "b": ["z", "z", "z"], "n": [1, 2, 3]})
    assert detect_formatting_issues(df) == {"a": 1}
    assert detect_formatting_issues(df, ["b", "missing"]) == {}


def test_comparisons_and_calculations_skip_invalid_inputs():
    df = pd.DataFrame({"paid": ["5", "15", "-1", "x"], "total": ["10", "10", "10", "10"],
                       "qty": ["2", "0", "3", "1"], "price": ["5", "5", "5", "5"],
                       "amount": ["10", "0", "99", "5"]})
    rules = {"paid": NumericRule(min_value=0), "qty": NumericRule(min_value=0, min_inclusive=False)}
    assert detect_comparison_violations(
        df, [ColumnComparison("paid", "<=", "total"), ColumnComparison("x", "<", "y")],
        rules) == {"paid <= total": 1}
    calc = CalculatedColumn("amount", ("qty", "price"))
    assert detect_calculation_mismatches(df, [calc], rules) == {"amount": 1}
    assert detect_calculation_mismatches(df, [CalculatedColumn("z", ("qty", "price"))]) == {}


def test_validate_without_schema_runs_generic_checks():
    df = pd.DataFrame({"a": [" x", " x", "y"], "n": ["1", "1", "two"]})
    s = validate_dataset(df)
    assert s.dataset_name == "dataset" and s.repeated_ids is None
    assert s.duplicates.duplicate_rows == 1 and s.formatting_issues == {
        "a": {"leading_trailing_whitespace": 2}}
    assert s.invalid_values == {}
    assert s.overview()["repeated_ids"] is None


def test_validate_reports_structural_and_mixed_type_issues():
    df = pd.DataFrame({"id": ["1", "1", None, "3", "4", "5", "6", "7", "8", "9", "10"],
                       "num": ["1", "2", "3", "4", "5", "6", "7", "8", "9", "ten", "11"],
                       "Unnamed: 2": ["a"] * 11, "x.1": ["b"] * 11, "x": ["c"] * 11,
                       " pad": ["  "] + ["d"] * 10})
    s = validate_dataset(df, DatasetSchema(name="t", id_column="id",
                                           comparisons=(ColumnComparison("num", "<", "id"),)))
    cats = {i.category for i in s.issues}
    assert {"repeated_ids", "missing_ids", "unnamed_column", "duplicate_column_name",
            "column_name_whitespace", "mixed_types", "rule_violation"} <= cats
    blank = next(i for i in s.issues if i.category == "missing_values" and i.column == " pad")
    assert "contain only spaces" in blank.message


def test_spreadsheet_row():
    assert spreadsheet_row(0) == 2 and spreadsheet_row(np.int64(9)) == 11
