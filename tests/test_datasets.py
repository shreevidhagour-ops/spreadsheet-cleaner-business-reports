"""Dataset files exist, load, have the right columns and sizes."""

from __future__ import annotations

import pandas as pd

import config as C
import schemas as S
from conftest import regenerated, stored_metadata
from io_utils import frames_equivalent, read_excel_raw
from rules import load_raw_csv, whitespace_mask

EXPECTED_COLUMNS = {
    "retail_sales": S.RETAIL_COLUMNS,
    "retail_validation": S.RETAIL_COLUMNS,
    "student_management": S.STUDENT_COLUMNS,
    "inventory_management": S.INVENTORY_COLUMNS,
}
ID_PATTERNS = {
    "retail_sales": r"^ORD-\d{6}$",
    "retail_validation": r"^ORD-\d{6}$",
    "student_management": r"^STU-\d{4}$",
    "inventory_management": r"^PRD-\d{5}$",
}


def test_project_layout_exists():
    for folder in (C.DEMO_DIR, C.VALIDATION_DIR, C.FIXTURES_DIR, C.METADATA_DIR):
        assert folder.is_dir(), folder


def test_all_files_exist(spec):
    for path in (spec.csv_path, spec.xlsx_path, spec.metadata_path):
        assert path.is_file(), f"missing {path}"
        assert path.stat().st_size > 0


def test_csv_loads_with_expected_columns(spec):
    df = load_raw_csv(spec.csv_path)
    assert list(df.columns) == EXPECTED_COLUMNS[spec.name]
    assert len(df) > 0


def test_csv_loads_with_default_pandas_settings(spec):
    """A plain read_csv (what a typical user would do) must also work."""
    df = pd.read_csv(spec.csv_path)
    assert list(df.columns) == EXPECTED_COLUMNS[spec.name]


def test_excel_loads_with_expected_columns(spec):
    df = read_excel_raw(spec.xlsx_path)
    assert list(df.columns) == EXPECTED_COLUMNS[spec.name]
    assert len(df) == len(load_raw_csv(spec.csv_path))


def test_excel_matches_generated_data(spec):
    """Every cell in the .xlsx equals the generated value (numbers as floats)."""
    df, _ = regenerated(spec.name)
    assert frames_equivalent(read_excel_raw(spec.xlsx_path), df)


def test_excel_preserves_whitespace_anomalies(spec):
    """Excel must not silently strip the injected leading/trailing spaces."""
    excel = read_excel_raw(spec.xlsx_path)
    meta = stored_metadata(spec.name)
    for col, issues in meta["formatting_issues_per_column"].items():
        text = excel[col].astype("string")
        assert int(whitespace_mask(text).sum()) == issues["leading_trailing_whitespace"], col


def test_row_count_in_intended_range(spec):
    lo, hi = C.SIZE_RANGES[spec.name]
    n = len(load_raw_csv(spec.csv_path))
    assert lo <= n <= hi, f"{spec.name}: {n} rows not in [{lo}, {hi}]"


def test_row_count_matches_plan(spec):
    plan = spec.plan
    expected = plan["base_rows"] + plan["exact_duplicates"] + plan["conflicting_duplicates"]
    assert len(load_raw_csv(spec.csv_path)) == expected


def test_ids_present_and_well_formed(spec):
    df = load_raw_csv(spec.csv_path)
    ids = df[EXPECTED_COLUMNS[spec.name][0]]
    assert ids.notna().all()
    assert ids.str.match(ID_PATTERNS[spec.name]).all()


def test_no_entirely_blank_rows(spec):
    df = load_raw_csv(spec.csv_path)
    assert not df.isna().all(axis=1).any()
