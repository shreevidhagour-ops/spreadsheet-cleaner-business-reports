"""Shared rule types and value parsers (src/schema.py)."""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from src.schema import (
    CalculatedColumn,
    ColumnComparison,
    DatasetSchema,
    DateRule,
    NumericRule,
    blank_mask,
    missing_mask,
    parse_dates,
    parse_numeric,
    strip_text,
    to_python,
    values_differ,
    whitespace_mask,
)


def S(values, dtype=object):
    return pd.Series(values, dtype=dtype)


# --------------------------------------------------------------------------- #
# Numbers
# --------------------------------------------------------------------------- #
def test_parse_numeric_plain_values():
    out = parse_numeric(S(["5", " 7.5 ", "-2", "0", "1e3", None, "", "TBD"]))
    assert out.tolist()[:5] == [5.0, 7.5, -2.0, 0.0, 1000.0]
    assert out.iloc[5:].isna().all()


@pytest.mark.parametrize("text", ["inf", "-inf", "nan", "1,299", "$45", "Rs. 499", "12.5.0",
                                  "0x10", "two"])
def test_parse_numeric_rejects_ambiguous_text_by_default(text):
    assert parse_numeric(S([text])).isna().all()


def test_parse_numeric_opt_in_thousands_and_currency():
    s = S(["1,299", "12,345.50", "1,2,3", "Rs. 499", "$45", "-1,000"])
    out = parse_numeric(s, thousands_separator=",", currency_symbols=("Rs.", "$"))
    assert out.iloc[0] == 1299 and out.iloc[1] == 12345.5 and out.iloc[5] == -1000
    assert np.isnan(out.iloc[2])          # invalid grouping is still rejected
    assert out.iloc[3] == 499 and out.iloc[4] == 45


def test_parse_numeric_typed_and_mixed_columns():
    assert parse_numeric(S([1, 2.5, np.inf], dtype="float64")).tolist()[:2] == [1.0, 2.5]
    assert np.isnan(parse_numeric(S([np.inf], dtype="float64")).iloc[0])
    assert parse_numeric(S([True, False], dtype=bool)).isna().all()
    mixed = parse_numeric(S([3, 2.5, "4", True, object()]))
    assert mixed.tolist()[:3] == [3.0, 2.5, 4.0] and mixed.iloc[3:].isna().all()
    assert parse_numeric(S([1, None], dtype="Int64")).tolist()[0] == 1.0


def test_numeric_rule_labels_and_descriptions():
    assert NumericRule(min_value=0, min_inclusive=False).violation_label == "non_positive"
    assert NumericRule(min_value=0).violation_label == "negative"
    assert NumericRule(min_value=0, max_value=100).violation_label == "out_of_range"
    assert NumericRule(min_value=5, label="too_small").violation_label == "too_small"
    assert NumericRule().describe() == "any number"
    assert NumericRule(min_value=0, max_value=100).describe() == ">= 0 and <= 100"
    assert NumericRule(min_value=0, min_inclusive=False, integer_only=True).describe() == \
        "whole number > 0"
    assert NumericRule(max_value=2.5, max_inclusive=False).describe() == "< 2.5"
    assert not NumericRule().has_range


def test_numeric_rule_rejects_impossible_range():
    with pytest.raises(ValueError, match="greater than"):
        NumericRule(min_value=10, max_value=1)


def test_numeric_rule_violations():
    values = S([-1.0, 0.0, 0.5, 100.0, 101.0, np.nan], dtype="float64")
    assert NumericRule(min_value=0).range_violations(values).tolist() == \
        [True, False, False, False, False, False]
    assert NumericRule(min_value=0, min_inclusive=False).range_violations(values).tolist() == \
        [True, True, False, False, False, False]
    assert NumericRule(max_value=100, max_inclusive=False).range_violations(values).tolist() == \
        [False, False, False, True, True, False]
    assert NumericRule(integer_only=True).integer_violations(values).tolist() == \
        [False, False, True, False, False, False]
    assert not NumericRule().integer_violations(values).any()


def test_no_rule_means_zero_and_negative_are_valid():
    values = parse_numeric(S(["-5", "0", "3"]))
    assert not NumericRule().range_violations(values).any()


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #
def test_parse_dates_iso_and_impossible_dates():
    out = parse_dates(S(["2025-06-01", " 2025-06-02 ", "2025-02-30", "2025-13-01", "TBD", None]))
    assert out.iloc[0] == pd.Timestamp("2025-06-01")
    assert out.iloc[1] == pd.Timestamp("2025-06-02")
    assert out.iloc[2:].isna().all()


def test_parse_dates_never_guesses_day_month_order():
    s = S(["03/04/2025"])
    assert parse_dates(s).isna().all()
    assert parse_dates(s, ["%d/%m/%Y"]).iloc[0] == pd.Timestamp("2025-04-03")
    assert parse_dates(s, ["%m/%d/%Y"]).iloc[0] == pd.Timestamp("2025-03-04")


def test_parse_dates_formats_tried_in_order_and_datetime_default():
    out = parse_dates(S(["2025-06-01 10:30:00", "01.06.2025"]), ["%Y-%m-%d %H:%M:%S", "%d.%m.%Y"])
    assert out.iloc[0] == pd.Timestamp("2025-06-01 10:30") and out.iloc[1] == pd.Timestamp("2025-06-01")
    assert parse_dates(S(["2025-06-01 10:30:00"])).iloc[0] == pd.Timestamp("2025-06-01 10:30")


def test_parse_dates_native_objects_and_typed_columns():
    out = parse_dates(S([datetime(2025, 1, 2, 3, 4), date(2025, 1, 3), 45000, "2025-01-04"]))
    assert out.iloc[0] == pd.Timestamp("2025-01-02 03:04")
    assert out.iloc[1] == pd.Timestamp("2025-01-03")
    assert pd.isna(out.iloc[2])                    # numbers are not dates
    assert out.iloc[3] == pd.Timestamp("2025-01-04")
    typed = pd.Series(pd.to_datetime(["2025-01-01"]))
    pd.testing.assert_series_equal(parse_dates(typed), typed)


def test_parse_dates_requires_a_format():
    with pytest.raises(ValueError):
        parse_dates(S(["2025-01-01"]), [])


def test_date_rule_range():
    rule = DateRule(min_date="2025-01-01", max_date="2025-12-31")
    values = rule.parse(S(["2024-12-31", "2025-06-01", "2026-01-01", None]))
    assert rule.range_violations(values).tolist() == [True, False, True, False]
    assert rule.has_range and not DateRule().has_range
    assert "%Y-%m-%d" in DateRule().describe()


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
def test_text_masks_and_strip():
    s = S(["  a ", "b", "   ", "", None, 5])
    assert blank_mask(s).tolist() == [False, False, True, True, False, False]
    assert missing_mask(s).tolist() == [False, False, True, True, True, False]
    assert whitespace_mask(s).tolist() == [True, False, False, False, False, False]
    assert strip_text(s).tolist()[:2] == ["a", "b"] and strip_text(s).iloc[5] == 5
    typed = pd.Series([" x "], dtype="str")
    assert strip_text(typed).tolist() == ["x"]
    numbers = pd.Series([1.0])
    assert strip_text(numbers).tolist() == [1.0]


def test_values_differ_treats_missing_as_equal():
    a = S(["x", None, np.nan, "y", 1])
    b = S(["x", np.nan, None, "z", 1.0])
    assert values_differ(a, b).tolist() == [False, False, False, True, False]


# --------------------------------------------------------------------------- #
# Cross-column rules and schema
# --------------------------------------------------------------------------- #
def test_column_comparison():
    rule = ColumnComparison("Paid", "<=", "Total")
    assert rule.name == "Paid <= Total"
    left, right = S([5, 15, np.nan, 10], "float64"), S([10, 10, 10, np.nan], "float64")
    assert rule.violations(left, right).tolist() == [False, True, False, False]
    with pytest.raises(ValueError, match="unknown operator"):
        ColumnComparison("a", "=>", "b")


@pytest.mark.parametrize("op,expected", [("<", [False, True]), (">", [True, False]),
                                         (">=", [True, False]), ("==", [True, True]),
                                         ("!=", [False, False])])
def test_column_comparison_operators(op, expected):
    left, right = S([1.0, 2.0], "float64"), S([2.0, 1.0], "float64")
    assert ColumnComparison("a", op, "b").violations(left, right).tolist() == expected


def test_calculated_column():
    calc = CalculatedColumn("Total", ("Qty", "Price"))
    assert calc.name == "Total = Qty x Price"
    factors = {"Qty": S([2, 3, np.nan], "float64"), "Price": S([1.005, 10, 5], "float64")}
    expected = calc.expected(factors)
    assert expected.iloc[0] == 2.01 and expected.iloc[1] == 30 and np.isnan(expected.iloc[2])
    target = S([2.01, 31, 10], "float64")
    assert calc.mismatches(target, expected).tolist() == [False, True, False]
    total = CalculatedColumn("T", ("a", "b"), operation="sum", decimals=None)
    assert total.name == "T = a + b"
    assert total.expected({"a": S([1.0]), "b": S([2.5])}).tolist() == [3.5]
    with pytest.raises(ValueError):
        CalculatedColumn("T", ("a", "b"), operation="divide")
    with pytest.raises(ValueError):
        CalculatedColumn("T", ("a",))


def test_dataset_schema_expected_columns():
    schema = DatasetSchema(required_columns=("a", "b"), optional_columns=("b", "c"))
    assert schema.expected_columns == ["a", "b", "c"]
    assert DatasetSchema().expected_columns == []


@pytest.mark.parametrize("value,expected", [
    (None, None), (pd.NaT, None), (float("nan"), None), (np.float64("nan"), None),
    (np.int64(3), 3), (np.float64(2.5), 2.5), (np.bool_(True), True), (pd.NA, None),
    (pd.Timestamp("2025-01-01"), datetime(2025, 1, 1)), ("x", "x"), ([1], [1]),
])
def test_to_python(value, expected):
    out = to_python(value)
    assert out == expected and type(out) is type(expected)
