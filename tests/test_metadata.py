"""Metadata must match the generated files, and expected results must hold up
under checks that do not reuse the profiler / cleaner being tested."""

from __future__ import annotations

import csv
import json
from datetime import datetime

import pandas as pd
import pytest

import schemas as S
from conftest import SPEC_BY_NAME, regenerated, stored_metadata
from generate_datasets import build_metadata
from io_utils import sha256_file
from rules import RULES, load_raw_csv

PROFILE_KEYS = [
    "duplicate_row_count", "duplicate_id_count", "missing_values_per_column",
    "invalid_values_per_column", "formatting_issues_per_column",
]
REQUIRED_METADATA_KEYS = [
    "dataset", "seed", "original_row_count", "duplicate_row_count",
    "missing_values_per_column", "invalid_values_per_column",
    "expected_row_count_after_cleaning", "expected_summary_statistics",
    "cleaning_assumptions", "cleaning_steps", "csv_sha256",
]

# Which injected problems make a row unusable under the documented cleaning
# rules.  Kept here, separate from rules.py, as an independent statement of
# the expected row count:  expected = original - sum(these counts).
ROW_REMOVING_ANOMALIES = {
    "retail": [
        "duplicate_row_count",
        "missing_values_per_column.Order_Date",
        "missing_values_per_column.Quantity",
        "missing_values_per_column.Unit_Price",
        "invalid_values_per_column.Order_Date.unparseable_date",
        "invalid_values_per_column.Quantity.non_positive",
    ],
    "students": [
        "duplicate_id_count",  # covers exact duplicates as well
        "missing_values_per_column.Student_Name",
        "missing_values_per_column.Fee_Paid",
        "missing_values_per_column.Admission_Date",
        "invalid_values_per_column.Attendance_Percentage.out_of_range",
        "invalid_values_per_column.Total_Fee.negative",
        "invalid_values_per_column.Fee_Paid.negative",
        "invalid_values_per_column.Admission_Date.unparseable_date",
    ],
    "inventory": [
        "duplicate_id_count",
        "missing_values_per_column.Product_Name",
        "missing_values_per_column.Unit_Cost",
        "missing_values_per_column.Stock_Quantity",
        "invalid_values_per_column.Unit_Cost.non_positive",
        "invalid_values_per_column.Selling_Price.non_positive",
        "invalid_values_per_column.Selling_Price.non_numeric",
        "invalid_values_per_column.Stock_Quantity.negative",
    ],
}


def flatten(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(flatten(v, f"{prefix}{k}."))
        else:
            out[prefix + k] = v
    return out


# --------------------------------------------------------------------------- #
# Metadata is complete and in sync with the files
# --------------------------------------------------------------------------- #
def test_metadata_has_required_fields(spec):
    meta = stored_metadata(spec.name)
    for key in REQUIRED_METADATA_KEYS:
        assert key in meta, key
    assert meta["seed"] == spec.seed
    assert len(meta["cleaning_assumptions"]) >= 5


def test_csv_checksum_matches(spec):
    assert stored_metadata(spec.name)["csv_sha256"] == sha256_file(spec.csv_path)


def test_metadata_recomputes_identically_from_file(spec):
    """Rebuilding metadata from the CSV on disk reproduces the JSON exactly."""
    _, log = regenerated(spec.name)
    rebuilt = build_metadata(spec, spec.csv_path.read_bytes(), log)
    assert json.loads(json.dumps(rebuilt)) == stored_metadata(spec.name)


# --------------------------------------------------------------------------- #
# Counts checked with plain pandas (not rules.py)
# --------------------------------------------------------------------------- #
def test_row_and_duplicate_counts_plain_pandas(spec):
    df = pd.read_csv(spec.csv_path, dtype=str)
    meta = stored_metadata(spec.name)
    assert meta["original_row_count"] == len(df)
    assert meta["column_count"] == df.shape[1]
    assert meta["duplicate_row_count"] == int(df.duplicated().sum())
    id_col = meta["duplicate_id_column"]
    assert meta["duplicate_id_count"] == int(df[id_col].duplicated().sum())


def test_missing_counts_plain_pandas(spec):
    df = pd.read_csv(spec.csv_path, dtype=str)
    expected = {c: int(n) for c, n in df.isna().sum().items()}
    assert stored_metadata(spec.name)["missing_values_per_column"] == expected


# --------------------------------------------------------------------------- #
# Profiler vs ground truth (what the generator says it injected)
# --------------------------------------------------------------------------- #
def test_profile_matches_injection_log(spec):
    meta = stored_metadata(spec.name)
    detected = {k: v for k, v in flatten({k: meta[k] for k in PROFILE_KEYS}).items() if v}
    injected = {k: v for k, v in flatten(meta["injected_anomalies"]).items() if v}
    assert detected == injected


def test_every_planned_anomaly_is_present(spec):
    """Each anomaly type in the plan actually appears in the data."""
    meta = stored_metadata(spec.name)
    anomalies = spec.plan["anomalies"]
    for col, n in anomalies["missing"].items():
        assert meta["missing_values_per_column"][col] == n
    for (col, rule), n in anomalies["invalid"].items():
        assert meta["invalid_values_per_column"][col][rule] == n
    for section, rule in (("whitespace", "leading_trailing_whitespace"),
                          ("capitalization", "inconsistent_capitalization")):
        for col, n in anomalies[section].items():
            assert meta["formatting_issues_per_column"][col][rule] == n


def test_expected_row_count_from_injection_log(spec):
    meta = stored_metadata(spec.name)
    injected = flatten(meta["injected_anomalies"])
    removed = sum(injected.get(k, 0) for k in ROW_REMOVING_ANOMALIES[spec.kind])
    assert meta["expected_row_count_after_cleaning"] == meta["original_row_count"] - removed


def test_cleaning_steps_add_up(spec):
    meta = stored_metadata(spec.name)
    steps = meta["cleaning_steps"]
    assert steps[0]["rows_before"] == meta["original_row_count"]
    assert steps[-1]["rows_after"] == meta["expected_row_count_after_cleaning"]
    for prev, cur in zip(steps, steps[1:]):
        assert prev["rows_after"] == cur["rows_before"]
    assert sum(s["rows_removed"] for s in steps) == (
        meta["original_row_count"] - meta["expected_row_count_after_cleaning"])


# --------------------------------------------------------------------------- #
# Cleaned output satisfies the documented assumptions
# --------------------------------------------------------------------------- #
@pytest.fixture
def cleaned(spec):
    df, _ = RULES[spec.kind]["clean"](load_raw_csv(spec.csv_path))
    return df


def test_cleaned_data_has_no_duplicates_or_padding(spec, cleaned):
    id_col = stored_metadata(spec.name)["duplicate_id_column"]
    assert not cleaned.duplicated().any()
    assert not cleaned[id_col].duplicated().any()
    for col in cleaned.select_dtypes(include=["object", "string"]).columns:
        values = cleaned[col].dropna().astype(str)
        assert (values == values.str.strip()).all(), col


def test_cleaned_data_invariants(spec, cleaned):
    if spec.kind == "retail":
        assert set(cleaned["Category"]) <= set(S.RETAIL_CATEGORIES)
        assert set(cleaned["Product"]) <= set(S.RETAIL_PRODUCTS)
        assert set(cleaned["City"]) <= set(S.CITIES) | {S.UNKNOWN}
        assert (cleaned["Quantity"] > 0).all() and (cleaned["Unit_Price"] > 0).all()
        diff = (cleaned["Quantity"] * cleaned["Unit_Price"] - cleaned["Total_Amount"]).abs()
        assert (diff <= 0.01).all()
        assert cleaned[["Order_Date", "Customer_ID", "Payment_Method", "City"]].notna().all().all()
    elif spec.kind == "students":
        assert set(cleaned["Fee_Status"]) <= set(S.FEE_STATUSES)
        assert set(cleaned["Class"]) <= set(S.CLASSES)
        att = cleaned["Attendance_Percentage"].dropna()
        assert ((att >= 0) & (att <= 100)).all()
        assert ((cleaned["Fee_Paid"] >= 0) & (cleaned["Fee_Paid"] <= cleaned["Total_Fee"])).all()
    else:
        assert set(cleaned["Category"]) <= set(S.INVENTORY_CATEGORIES) | {S.UNKNOWN}
        assert set(cleaned["Supplier"]) <= set(S.SUPPLIERS) | {S.UNKNOWN}
        assert (cleaned["Stock_Quantity"] >= 0).all()
        assert (cleaned["Unit_Cost"] > 0).all() and (cleaned["Selling_Price"] > 0).all()


def test_student_status_variants_agree_with_amounts():
    """Generator sanity: once spellings are normalised, every status matches its amounts."""
    meta = stored_metadata("student_management")
    assert meta["invalid_values_per_column"]["Fee_Status"]["inconsistent_with_amounts"] == 0


# --------------------------------------------------------------------------- #
# Independent oracle for retail expected results.
# Plain Python + csv module, row by row, no pandas and no rules.py code.
# --------------------------------------------------------------------------- #
def _retail_oracle(path) -> dict:
    products = {p.lower(): p for p in S.RETAIL_PRODUCTS}
    cities = {c.lower(): c for c in S.CITIES}
    payments = {p.lower(): p for p in S.PAYMENT_METHODS}
    categories = {}
    for canonical, alts in S.RETAIL_CATEGORY_VARIANTS.items():
        for name in [canonical, *alts]:
            categories[name.lower()] = canonical

    def number(text):
        try:
            return float(text)
        except ValueError:
            return None

    seen, totals, by_category = set(), [], {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            r = {k: v.strip() for k, v in row.items()}
            for col, lookup in (("Product", products), ("City", cities),
                                ("Payment_Method", payments), ("Category", categories)):
                r[col] = lookup.get(r[col].lower(), r[col])
            key = tuple(r.values())
            if key in seen:
                continue
            seen.add(key)
            try:
                datetime.strptime(r["Order_Date"], "%Y-%m-%d")
            except ValueError:
                continue
            q, p = number(r["Quantity"]), number(r["Unit_Price"])
            if q is None or p is None or q <= 0 or p <= 0:
                continue
            totals.append(round(q * p, 2))
            by_category[r["Category"]] = by_category.get(r["Category"], 0) + 1
    return {"rows": len(totals), "revenue": round(sum(totals), 2), "by_category": by_category}


@pytest.mark.parametrize("name", ["retail_sales", "retail_validation"])
def test_retail_expected_results_match_independent_oracle(name):
    oracle = _retail_oracle(SPEC_BY_NAME[name].csv_path)
    meta = stored_metadata(name)
    summary = meta["expected_summary_statistics"]
    assert meta["expected_row_count_after_cleaning"] == oracle["rows"]
    assert summary["total_revenue"] == pytest.approx(oracle["revenue"], abs=0.01)
    assert summary["orders_by_category"] == dict(sorted(oracle["by_category"].items()))
