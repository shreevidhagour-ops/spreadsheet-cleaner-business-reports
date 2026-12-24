"""Configurable cleaning (src/data_cleaner.py)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from conftest import SPEC_BY_NAME
from engine_helpers import DATASETS, PRESET_FOR, assert_unchanged, loaded_df, metadata, snapshot
from io_utils import frames_equivalent
from rules import RULES, load_raw_csv
from src.data_cleaner import (
    CleaningConfig,
    CleaningConfigError,
    MissingValueRule,
    apply_canonical_values,
    apply_category_mapping,
    blank_to_missing,
    clean_dataframe,
    convert_dates,
    convert_numeric,
    handle_missing_values,
    identify_invalid_values,
    recalculate_column,
    remove_duplicate_rows,
    remove_repeated_ids,
    standardize_capitalization,
    strip_whitespace,
    validate_config,
)
from src.presets import get_preset
from src.schema import CalculatedColumn, ColumnComparison, DateRule, NumericRule


# --------------------------------------------------------------------------- #
# Presets reproduce the Phase 1 expected results
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("ext", ["csv", "xlsx"])
@pytest.mark.parametrize("name", DATASETS)
def test_preset_cleaning_matches_phase1_reference(name, ext):
    """Same rows and same cell values as the Phase 1 reference cleaner."""
    spec = SPEC_BY_NAME[name]
    reference, _ = RULES[spec.kind]["clean"](load_raw_csv(spec.csv_path))
    result = clean_dataframe(loaded_df(name, ext), get_preset(PRESET_FOR[name]).cleaning)
    assert len(result.cleaned) == metadata(name)["expected_row_count_after_cleaning"]
    assert frames_equivalent(result.cleaned, reference)


@pytest.mark.parametrize("name", DATASETS)
def test_preset_cleaning_report_is_consistent(name):
    df = loaded_df(name)
    result = clean_dataframe(df, get_preset(PRESET_FOR[name]).cleaning)
    steps = result.steps
    assert steps[0].rows_before == len(df) and steps[-1].rows_after == len(result.cleaned)
    for prev, cur in zip(steps, steps[1:]):
        assert prev.rows_after == cur.rows_before
    assert sum(s.rows_removed for s in steps) == result.rows_removed == len(result.removed_rows)
    assert result.removed_rows["source_row"].is_unique
    meta = metadata(name)
    removed_dupes = sum(s.rows_removed for s in steps
                        if s.name in ("remove_duplicate_rows", "remove_repeated_ids"))
    assert removed_dupes == meta["duplicate_id_count"] or removed_dupes == meta["duplicate_row_count"]
    assert result.summary()["rows_after"] == meta["expected_row_count_after_cleaning"]
    assert result.warnings == [] and result.unrecognized_values == {}


def test_retail_report_details():
    result = clean_dataframe(loaded_df("retail_sales"), get_preset("retail").cleaning)
    inv = result.invalid_values
    plan = metadata("retail_sales")["generation_plan"]["anomalies"]["invalid"]
    assert (inv["problem"] == "invalid_date").sum() == plan["Order_Date.unparseable_date"]
    assert (inv["problem"] == "non_positive").sum() == plan["Quantity.non_positive"]
    recalculated = inv[inv["action"] == "recalculated"]
    step = next(s for s in result.steps if s.name == "recalculate")
    assert step.cells_changed == len(recalculated) > 0
    assert set(recalculated["problem"]) <= {"missing", "calculation_mismatch"}
    whitespace = next(s for s in result.steps if s.name == "strip_whitespace")
    assert whitespace.cells_changed == 20 + 15 + 10
    fills = sum(s.cells_changed for s in result.steps if s.name == "missing_fill_value")
    assert fills == int(result.cleaned[["Customer_ID", "Payment_Method", "City"]]
                        .eq("Unknown").sum().sum())


@pytest.mark.parametrize("name", DATASETS)
def test_cleaning_never_modifies_the_input(name):
    df = loaded_df(name)
    before = snapshot(df)
    result = clean_dataframe(df, get_preset(PRESET_FOR[name]).cleaning)
    assert_unchanged(before, df)
    assert result.cleaned is not df
    assert result.original_shape == before.shape


# --------------------------------------------------------------------------- #
# Every public operation returns a new frame and leaves its input alone
# --------------------------------------------------------------------------- #
@pytest.fixture
def messy():
    return pd.DataFrame({
        "id": ["A1", "A1", "B2", "C3", "C3", None],
        "name": ["  alice ", "  alice ", "BOB", "carol", "carol jones", "dave"],
        "cat": ["elec", "elec", "Clothes", "Unknown thing", "ELECTRONICS", None],
        "qty": ["2", "2", "-1", "x", "0", ""],
        "when": ["2025-01-01", "2025-01-01", "2025-02-30", "2025-03-01", None, "01/02/2025"],
    }, index=[10, 11, 12, 13, 14, 15])


OPERATIONS = [
    lambda d: strip_whitespace(d),
    lambda d: blank_to_missing(d),
    lambda d: standardize_capitalization(d, {"name": "title"}),
    lambda d: apply_category_mapping(d, "cat", {"elec": "Electronics"}),
    lambda d: apply_canonical_values(d, "name", ["Alice"]),
    lambda d: remove_duplicate_rows(d),
    lambda d: remove_repeated_ids(d, "id"),
    lambda d: convert_numeric(d, "qty", NumericRule(min_value=0), "remove_row"),
    lambda d: convert_dates(d, "when", DateRule(), "set_missing"),
    lambda d: handle_missing_values(d, "cat", MissingValueRule("fill_value", "Unknown")),
    lambda d: identify_invalid_values(d, {"qty": NumericRule()}, {"when": DateRule()}),
    lambda d: clean_dataframe(d, CleaningConfig(numeric_columns={"qty": NumericRule()})),
]


@pytest.mark.parametrize("op", OPERATIONS)
def test_operations_do_not_modify_input(messy, op):
    before = snapshot(messy)
    op(messy)
    assert_unchanged(before, messy)


# --------------------------------------------------------------------------- #
# Text operations
# --------------------------------------------------------------------------- #
def test_strip_whitespace_counts_only_changed_text(messy):
    out, n = strip_whitespace(messy)
    assert n == 2 and out.loc[10, "name"] == "alice"
    numeric = pd.DataFrame({"x": [1.0, 2.0], "t": [" a", "b"]})
    out2, n2 = strip_whitespace(numeric)
    assert n2 == 1 and out2["x"].tolist() == [1.0, 2.0]
    with pytest.raises(CleaningConfigError, match="not found"):
        strip_whitespace(numeric, ["nope"])


def test_blank_to_missing(messy):
    out, n = blank_to_missing(messy)
    assert n == 1 and pd.isna(out.loc[15, "qty"])
    _, none = blank_to_missing(pd.DataFrame({"a": ["x"]}))
    assert none == 0


@pytest.mark.parametrize("mode,expected", [
    ("lower", ["mixed case", "ünï"]), ("upper", ["MIXED CASE", "ÜNÏ"]),
    ("title", ["Mixed Case", "Ünï"]), ("sentence", ["Mixed case", "Ünï"]),
])
def test_standardize_capitalization(mode, expected):
    df = pd.DataFrame({"t": ["mIxEd CaSe", "üNÏ"], "n": [1, 2]})
    out, n = standardize_capitalization(df, {"t": mode})
    assert out["t"].tolist() == expected and n == 2


def test_capitalization_errors_and_non_text():
    df = pd.DataFrame({"t": ["a"], "n": [1]})
    with pytest.raises(CleaningConfigError, match="Unknown capitalisation mode"):
        standardize_capitalization(df, {"t": "shout"})
    with pytest.raises(CleaningConfigError, match="not found"):
        standardize_capitalization(df, {"zzz": "lower"})
    out, n = standardize_capitalization(df, {"n": "upper"})
    assert n == 0 and out["n"].tolist() == [1]


def test_category_mapping_only_changes_listed_labels(messy):
    mapping = {"elec": "Electronics", "Clothes": "Clothing"}
    out, n = apply_category_mapping(messy, "cat", mapping)
    # Case variants of a mapping target are normalised too; unknown labels are not.
    assert out["cat"].tolist()[:5] == ["Electronics", "Electronics", "Clothing", "Unknown thing",
                                       "Electronics"]
    assert n == 4
    out_ci, _ = apply_category_mapping(pd.DataFrame({"c": [" ELEC ", "electronics"]}), "c",
                                       {"Elec": "Electronics"})
    assert out_ci["c"].tolist() == ["Electronics", "Electronics"]
    out_cs, n_cs = apply_category_mapping(pd.DataFrame({"c": ["ELEC", "Elec"]}), "c",
                                          {"Elec": "Electronics"}, case_sensitive=True)
    assert out_cs["c"].tolist() == ["ELEC", "Electronics"] and n_cs == 1


def test_canonical_values():
    df = pd.DataFrame({"city": ["pune", " MUMBAI ", "Pune", "Paris", None]})
    out, n = apply_canonical_values(df, "city", ["Pune", "Mumbai"])
    assert out["city"].tolist()[:4] == ["Pune", "Mumbai", "Pune", "Paris"] and n == 2


# --------------------------------------------------------------------------- #
# Duplicates
# --------------------------------------------------------------------------- #
def test_remove_duplicate_rows_keeps_first(messy):
    out, n = remove_duplicate_rows(messy)
    assert n == 1 and list(out.index) == [10, 12, 13, 14, 15]
    out2, n2 = remove_duplicate_rows(messy, subset=["id"])
    assert n2 == 2
    with pytest.raises(CleaningConfigError):
        remove_duplicate_rows(messy, subset=["nope"])


def test_remove_repeated_ids_keeps_first_and_rows_without_id():
    df = pd.DataFrame({"id": ["A", " A", "B", None, None], "v": [1, 2, 3, 4, 5]})
    out, n = remove_repeated_ids(df, "id")
    assert n == 1 and out["v"].tolist() == [1, 3, 4, 5]


# --------------------------------------------------------------------------- #
# Type conversion and invalid values
# --------------------------------------------------------------------------- #
def test_convert_numeric_without_rule_keeps_zero_and_negative():
    df = pd.DataFrame({"x": ["-5", "0", "2.5", "abc", None]})
    out, bad = convert_numeric(df, "x")
    assert out["x"].tolist()[:3] == [-5.0, 0.0, 2.5] and out["x"].iloc[3:].isna().all()
    assert bad.to_dict("records") == [{"source_row": 5, "column": "x", "value": "abc",
                                       "problem": "non_numeric", "action": "set_missing"}]


def test_convert_numeric_actions():
    df = pd.DataFrame({"x": ["3", "0", "-1", "abc", "2.5", None]})
    rule = NumericRule(min_value=0, min_inclusive=False, integer_only=True)

    removed, bad = convert_numeric(df, "x", rule, "remove_row")
    assert removed["x"].tolist() == [3, None] or removed["x"].iloc[0] == 3
    assert str(removed["x"].dtype) == "Int64" and len(removed) == 2
    assert sorted(bad["problem"]) == ["non_numeric", "non_positive", "non_positive", "not_integer"]

    missing, _ = convert_numeric(df, "x", rule, "set_missing")
    assert len(missing) == 6 and missing["x"].notna().sum() == 1

    flagged, flags = convert_numeric(df, "x", rule, "flag")
    assert flagged["x"].tolist() == df["x"].tolist()       # left as text: has 'abc'
    assert set(flags["action"]) == {"flag"}
    clean_text = pd.DataFrame({"x": ["1", "-2"]})
    converted, _ = convert_numeric(clean_text, "x", NumericRule(min_value=0), "flag")
    assert converted["x"].tolist() == [1.0, -2.0]           # converted, violation only flagged
    with pytest.raises(CleaningConfigError, match="Unknown invalid-value action"):
        convert_numeric(df, "x", rule, "explode")


def test_convert_numeric_opt_in_formats():
    df = pd.DataFrame({"p": ["1,299", "Rs. 499", "x"]})
    out, bad = convert_numeric(df, "p", NumericRule(thousands_separator=",", currency_symbols=("Rs.",)))
    assert out["p"].tolist()[:2] == [1299.0, 499.0] and len(bad) == 1


def test_convert_dates_actions():
    df = pd.DataFrame({"d": ["2025-01-05", "2025-02-30", "05/01/2025", None]})
    out, bad = convert_dates(df, "d")
    assert out["d"].iloc[0] == pd.Timestamp("2025-01-05") and out["d"].iloc[1:].isna().all()
    assert len(bad) == 2 and set(bad["problem"]) == {"invalid_date"}
    removed, _ = convert_dates(df, "d", DateRule(), "remove_row")
    assert len(removed) == 2
    flagged, _ = convert_dates(df, "d", DateRule(), "flag")
    assert flagged["d"].tolist() == df["d"].tolist()
    dayfirst, bad2 = convert_dates(df, "d", DateRule(formats=("%Y-%m-%d", "%d/%m/%Y")))
    assert dayfirst["d"].iloc[2] == pd.Timestamp("2025-01-05") and len(bad2) == 1
    ok, _ = convert_dates(pd.DataFrame({"d": ["2025-01-01"]}), "d", DateRule(), "flag")
    assert pd.api.types.is_datetime64_any_dtype(ok["d"])


def test_identify_invalid_values_lists_cells_without_changing_them(messy):
    out = identify_invalid_values(
        messy, {"qty": NumericRule(min_value=0)}, {"when": DateRule()},
        {"cat": ["Electronics", "Clothing"]})
    assert set(out["action"]) == {"none"}
    by_problem = out.groupby("problem").size().to_dict()
    assert by_problem["non_numeric"] == 1 and by_problem["negative"] == 1
    assert by_problem["invalid_date"] == 2 and by_problem["not_in_allowed_values"] == 5
    assert out["source_row"].is_monotonic_increasing
    assert identify_invalid_values(messy).empty
    with pytest.raises(CleaningConfigError):
        identify_invalid_values(messy, {"zzz": NumericRule()})


# --------------------------------------------------------------------------- #
# Missing values
# --------------------------------------------------------------------------- #
def frame(values, dtype=None):
    return pd.DataFrame({"v": pd.Series(values, dtype=dtype)})


def test_missing_drop_and_keep():
    out, removed, filled = handle_missing_values(frame([1.0, None, 3.0]), "v",
                                                 MissingValueRule("drop_row"))
    assert (removed, filled, out["v"].tolist()) == (1, 0, [1.0, 3.0])
    out, removed, filled = handle_missing_values(frame([1.0, None]), "v", MissingValueRule())
    assert (removed, filled) == (0, 0) and len(out) == 2


def test_missing_fills():
    nums = frame([1.0, None, 2.0, 6.0])
    assert handle_missing_values(nums, "v", MissingValueRule("fill_mean"))[0]["v"].tolist() == \
        [1.0, 3.0, 2.0, 6.0]
    assert handle_missing_values(nums, "v", MissingValueRule("fill_median"))[0]["v"].iloc[1] == 2.0
    ints = frame([1, None, 2], dtype="Int64")
    filled, _, n = handle_missing_values(ints, "v", MissingValueRule("fill_mean"))
    assert filled["v"].iloc[1] == 2 and n == 1        # 1.5 rounds to 2 for whole numbers
    text = frame(["b", "a", "a", "b", None, "  "], dtype="str")
    out, _, n = handle_missing_values(text, "v", MissingValueRule("fill_mode"))
    assert n == 2 and out["v"].tolist()[4:] == ["a", "a"]   # tie broken alphabetically
    out, _, n = handle_missing_values(text, "v", MissingValueRule("fill_value", "Unknown"))
    assert out["v"].iloc[4] == "Unknown" and n == 2
    out, _, _ = handle_missing_values(frame([1.0, None]), "v", MissingValueRule("fill_value", 0))
    assert out["v"].tolist() == [1.0, 0.0]
    mixed, _, _ = handle_missing_values(frame(["a", None], dtype="str"), "v",
                                        MissingValueRule("fill_value", 0))
    assert mixed["v"].tolist() == ["a", 0]


def test_missing_fill_errors_and_no_data():
    with pytest.raises(CleaningConfigError, match="Cannot fill numeric column"):
        handle_missing_values(frame([1.0, None]), "v", MissingValueRule("fill_value", "x"))
    with pytest.raises(CleaningConfigError, match="needs a numeric column"):
        handle_missing_values(frame(["a", None]), "v", MissingValueRule("fill_mean"))
    for strategy in ("fill_mean", "fill_mode"):
        out, _, n = handle_missing_values(frame([None, None], dtype="float64"), "v",
                                          MissingValueRule(strategy))
        assert n == 0 and out["v"].isna().all()
    with pytest.raises(ValueError, match="unknown missing-value strategy"):
        MissingValueRule("guess")
    with pytest.raises(ValueError, match="needs a value"):
        MissingValueRule("fill_value")


def test_recalculate_column():
    df = pd.DataFrame({"q": ["2", "3", "x", "1"], "p": ["5", "10", "4", "2"],
                       "t": ["10", "31", "1", None]})
    out, n = recalculate_column(df, CalculatedColumn("t", ("q", "p")))
    assert out["t"].tolist() == [10.0, 30.0, 1.0, 2.0] and n == 2   # bad factor row untouched


# --------------------------------------------------------------------------- #
# The pipeline
# --------------------------------------------------------------------------- #
def test_default_pipeline_is_conservative(messy):
    result = clean_dataframe(messy)
    assert [s.name for s in result.steps] == ["strip_whitespace", "blank_to_missing",
                                              "remove_duplicate_rows"]
    assert len(result.cleaned) == 5
    # No category or capitalisation changes and no numeric judgement without config.
    assert result.cleaned["qty"].tolist()[:4] == ["2", "-1", "x", "0"]
    assert "BOB" in set(result.cleaned["name"])
    assert list(result.cleaned.index) == list(range(5))


def test_full_pipeline_records_everything(messy):
    config = CleaningConfig(
        category_mappings={"cat": {"elec": "Electronics", "Clothes": "Clothing"}},
        canonical_values={"cat": ["Electronics", "Clothing"]},
        capitalization={"name": "title"},
        id_column="id", remove_repeated_ids=True,
        numeric_columns={"qty": NumericRule(min_value=0)},
        date_columns={"when": DateRule()},
        missing_values={"cat": MissingValueRule("fill_value", "Unknown")},
    )
    result = clean_dataframe(messy, config)
    out = result.cleaned
    assert out["id"].tolist()[:3] == ["A1", "B2", "C3"] and pd.isna(out["id"].iloc[3])
    assert out["name"].tolist() == ["Alice", "Bob", "Carol", "Dave"]
    assert out["cat"].tolist() == ["Electronics", "Clothing", "Unknown thing", "Unknown"]
    assert out["qty"].iloc[0] == 2.0 and out["qty"].iloc[1:].isna().all()
    assert out["when"].tolist()[::2] == [pd.Timestamp("2025-01-01"), pd.Timestamp("2025-03-01")]
    assert out["when"].iloc[1::2].isna().all()
    assert result.unrecognized_values == {"cat": {"Unknown thing": 1}}
    assert any("Unknown thing" in w for w in result.warnings)
    removed = result.removed_rows.set_index("source_row")["removed_by_step"].to_dict()
    assert removed == {3: "remove_duplicate_rows", 6: "remove_repeated_ids"}
    assert result.removed_rows.columns.tolist()[:2] == ["source_row", "removed_by_step"]
    found = list(result.invalid_values[["source_row", "column", "value", "problem"]]
                 .itertuples(index=False, name=None))
    assert found == [(4, "qty", "-1", "negative"), (4, "when", "2025-02-30", "invalid_date"),
                     (5, "qty", "x", "non_numeric"), (7, "when", "01/02/2025", "invalid_date")]
    assert set(result.invalid_values["action"]) == {"set_missing"}
    summary = result.summary()
    assert summary["rows_before"] == 6 and summary["rows_after"] == 4
    assert summary["rows_removed"] == 2 and summary["cells_changed"] == result.cells_changed > 0

    strict = clean_dataframe(messy, CleaningConfig(
        numeric_columns={"qty": NumericRule(min_value=0)}, invalid_actions={"qty": "remove_row"}))
    gone = strict.removed_rows.set_index("source_row")["removed_by_step"].to_dict()
    assert gone == {3: "remove_duplicate_rows", 4: "convert_numeric", 5: "convert_numeric"}
    frame_ = result.steps_frame()
    assert list(frame_.columns) == ["name", "column", "description", "rows_before", "rows_after",
                                    "rows_removed", "cells_changed"]


def test_duplicates_removed_before_filters():
    """The first row for an ID is the one judged: a later valid copy is not kept
    in place of an invalid first occurrence."""
    df = pd.DataFrame({"id": ["A", "A"], "qty": ["-1", "5"]})
    config = CleaningConfig(id_column="id", remove_repeated_ids=True,
                            numeric_columns={"qty": NumericRule(min_value=0)},
                            default_invalid_action="remove_row")
    assert clean_dataframe(df, config).cleaned.empty


def test_comparison_rule_remove_or_flag():
    df = pd.DataFrame({"paid": ["5", "15", None], "total": ["10", "10", "10"]})
    base = dict(numeric_columns={"paid": NumericRule(), "total": NumericRule()},
                comparisons=(ColumnComparison("paid", "<=", "total"),))
    removed = clean_dataframe(df, CleaningConfig(**base))
    assert removed.cleaned["paid"].tolist()[0] == 5.0 and len(removed.cleaned) == 2
    flagged = clean_dataframe(df, CleaningConfig(**base, comparison_action="flag"))
    assert len(flagged.cleaned) == 3
    assert flagged.invalid_values["problem"].tolist() == ["breaks rule paid <= total"]
    text_cols = clean_dataframe(df, CleaningConfig(comparisons=base["comparisons"]))
    assert len(text_cols.cleaned) == 2      # text columns are compared as numbers


def test_date_comparison():
    df = pd.DataFrame({"start": ["2025-01-05", "2025-02-01"], "end": ["2025-01-10", "2025-01-01"]})
    config = CleaningConfig(date_columns={"start": DateRule(), "end": DateRule()},
                            comparisons=(ColumnComparison("start", "<=", "end"),))
    assert len(clean_dataframe(df, config).cleaned) == 1


def test_default_missing_rule_and_calculations():
    df = pd.DataFrame({"q": ["2", "3", None], "p": ["5", "5", "5"], "t": [None, "16", "1"]})
    config = CleaningConfig(numeric_columns={"q": NumericRule(), "p": NumericRule()},
                            default_missing_rule=MissingValueRule("drop_row"),
                            missing_values={"t": MissingValueRule("keep")},
                            calculated_columns=(CalculatedColumn("t", ("q", "p")),))
    result = clean_dataframe(df, config)
    assert result.cleaned["t"].tolist() == [10.0, 15.0]
    assert sorted(result.invalid_values["problem"]) == ["calculation_mismatch", "missing"]


def test_flag_action_warns_when_column_stays_text():
    df = pd.DataFrame({"n": ["1", "x"], "d": ["2025-01-01", "nope"]})
    result = clean_dataframe(df, CleaningConfig(numeric_columns={"n": NumericRule()},
                                                date_columns={"d": DateRule()},
                                                default_invalid_action="flag"))
    assert len(result.warnings) == 2 and result.cleaned["n"].tolist() == ["1", "x"]


def test_reset_index_false_keeps_original_positions():
    df = pd.DataFrame({"a": ["x", "x", "y"]}, index=["r1", "r2", "r3"])
    result = clean_dataframe(df, CleaningConfig(reset_index=False))
    assert list(result.cleaned.index) == [0, 2]
    assert list(df.index) == ["r1", "r2", "r3"]
    assert result.removed_rows["source_row"].tolist() == [3]


def test_text_columns_option():
    df = pd.DataFrame({"a": [" x "], "b": [" y "]})
    result = clean_dataframe(df, CleaningConfig(text_columns=["a"]))
    assert result.cleaned.iloc[0].tolist() == ["x", " y "]


def test_unrecognized_ignores_fill_values():
    df = pd.DataFrame({"c": ["Red", None, "Pink"]})
    config = CleaningConfig(canonical_values={"c": ["Red"]},
                            missing_values={"c": MissingValueRule("fill_value", "Unknown")})
    assert clean_dataframe(df, config).unrecognized_values == {"c": {"Pink": 1}}


def test_empty_and_header_only_frames():
    empty = pd.DataFrame({"a": pd.Series([], dtype="str"), "n": pd.Series([], dtype="str")})
    result = clean_dataframe(empty, CleaningConfig(numeric_columns={"n": NumericRule()}))
    assert result.cleaned.empty and result.rows_removed == 0
    assert result.removed_rows.empty and result.invalid_values.empty


def test_config_validation_lists_every_problem(messy):
    config = CleaningConfig(
        text_columns=["zz1"], category_mappings={"zz2": {}}, canonical_values={"zz3": []},
        capitalization={"name": "loud"}, duplicate_subset=["zz4"], remove_repeated_ids=True,
        numeric_columns={"qty": NumericRule()}, date_columns={"qty": DateRule()},
        missing_values={"zz5": MissingValueRule()}, invalid_actions={"qty": "nuke"},
        comparisons=(ColumnComparison("zz6", "<", "qty"),),
        calculated_columns=(CalculatedColumn("zz7", ("qty", "qty")),),
        comparison_action="ignore",
    )
    with pytest.raises(CleaningConfigError) as err:
        clean_dataframe(messy, config)
    msg = str(err.value)
    for fragment in ("zz1", "zz2", "zz3", "zz4", "zz5", "zz6", "zz7", "'loud'", "'nuke'",
                     "both numeric and date: qty", "id_column is not",
                     "comparison_action"):
        assert fragment in msg, fragment
    with pytest.raises(CleaningConfigError, match="id_column: column"):
        validate_config(messy, CleaningConfig(id_column="nope", remove_repeated_ids=True))
    validate_config(messy, CleaningConfig())
