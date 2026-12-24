"""The validation dataset must be independent of the development dataset."""

from __future__ import annotations

import pandas as pd

import config as C
from conftest import SPEC_BY_NAME, stored_metadata
from rules import load_raw_csv

DEV, VAL = SPEC_BY_NAME["retail_sales"], SPEC_BY_NAME["retail_validation"]


def _load(spec) -> pd.DataFrame:
    return load_raw_csv(spec.csv_path)


def test_validation_stored_separately():
    assert VAL.csv_path.parent == C.VALIDATION_DIR
    assert VAL.xlsx_path.parent == C.VALIDATION_DIR
    assert DEV.csv_path.parent == C.DEMO_DIR
    assert VAL.metadata_path != DEV.metadata_path


def test_different_seeds():
    assert VAL.seed != DEV.seed
    assert stored_metadata("retail_validation")["seed"] != stored_metadata("retail_sales")["seed"]


def test_no_shared_order_ids():
    assert set(_load(DEV)["Order_ID"]).isdisjoint(set(_load(VAL)["Order_ID"]))


def test_no_shared_customers():
    dev = set(_load(DEV)["Customer_ID"].dropna().str.strip())
    val = set(_load(VAL)["Customer_ID"].dropna().str.strip())
    assert dev.isdisjoint(val)


def test_no_identical_rows():
    """No validation row equals any development row."""
    dev_rows = set(_load(DEV).fillna("").itertuples(index=False, name=None))
    val_rows = set(_load(VAL).fillna("").itertuples(index=False, name=None))
    assert dev_rows.isdisjoint(val_rows)


def test_no_shared_rows_ignoring_order_id():
    """Even with the ID removed, rows do not coincide (not a relabelled copy)."""
    cols = ["Order_Date", "Customer_ID", "Product", "Quantity", "City"]
    dev_rows = set(_load(DEV)[cols].fillna("").itertuples(index=False, name=None))
    val_rows = set(_load(VAL)[cols].fillna("").itertuples(index=False, name=None))
    assert dev_rows.isdisjoint(val_rows)


def test_different_calendar_years():
    def years(spec):
        dates = pd.to_datetime(_load(spec)["Order_Date"], format="%Y-%m-%d", errors="coerce")
        return set(dates.dropna().dt.year)
    assert years(DEV) == {2025}
    assert years(VAL) == {2026}


def test_validation_has_controlled_issues():
    meta = stored_metadata("retail_validation")
    assert meta["duplicate_row_count"] > 0
    assert sum(meta["missing_values_per_column"].values()) > 0
    invalid = meta["invalid_values_per_column"]
    assert invalid["Order_Date"]["unparseable_date"] > 0
    assert invalid["Quantity"]["non_positive"] > 0
    assert invalid["Total_Amount"]["mismatch"] > 0
    assert invalid["Category"]["non_canonical"] > 0


def test_validation_expected_results_are_its_own():
    dev, val = stored_metadata("retail_sales"), stored_metadata("retail_validation")
    assert val["files"]["csv"].startswith("data/validation/")
    assert val["csv_sha256"] != dev["csv_sha256"]
    assert val["original_row_count"] != dev["original_row_count"]
    assert (val["expected_summary_statistics"]["total_revenue"]
            != dev["expected_summary_statistics"]["total_revenue"])
