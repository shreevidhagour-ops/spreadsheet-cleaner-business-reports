"""Edge-case fixtures are created correctly and described accurately."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

import config as C
import schemas as S
from fixtures import NULL_COLUMNS, REMOVED_REQUIRED_COLUMNS, describe_fixture

FIXTURE_FILES = [
    "empty.csv", "header_only.csv", "all_null_columns.csv", "only_duplicates.csv",
    "invalid_dates.csv", "invalid_numeric.csv", "missing_required_columns.csv",
]


def path(name):
    return C.FIXTURES_DIR / name


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_fixture_exists(name):
    assert path(name).is_file()


def test_manifest_lists_every_fixture(fixture_manifest):
    assert [f["file"] for f in fixture_manifest["fixtures"]] == FIXTURE_FILES


def test_manifest_matches_files_on_disk(fixture_manifest):
    for entry in fixture_manifest["fixtures"]:
        data = path(entry["file"]).read_bytes()
        rebuilt = describe_fixture(entry["file"], data, entry["description"],
                                   entry["expected_handling"])
        assert rebuilt == entry, entry["file"]


def test_empty_csv():
    assert path("empty.csv").stat().st_size == 0
    with pytest.raises(pd.errors.EmptyDataError):
        pd.read_csv(path("empty.csv"))


def test_header_only_csv():
    df = pd.read_csv(path("header_only.csv"))
    assert list(df.columns) == S.RETAIL_COLUMNS
    assert len(df) == 0


def test_all_null_columns():
    df = pd.read_csv(path("all_null_columns.csv"), dtype=str)
    assert len(df) > 0
    for col in NULL_COLUMNS:
        assert df[col].isna().all(), col
    others = [c for c in df.columns if c not in NULL_COLUMNS]
    assert df[others].notna().all().all()


def test_only_duplicates():
    df = pd.read_csv(path("only_duplicates.csv"), dtype=str)
    assert len(df) == 25
    assert len(df.drop_duplicates()) == 1


def test_invalid_dates(fixture_manifest):
    df = pd.read_csv(path("invalid_dates.csv"), dtype=str)

    def is_iso(value) -> bool:
        try:
            datetime.strptime(value, "%Y-%m-%d")
            return len(value) == 10
        except (TypeError, ValueError):
            return False

    invalid = int(sum(1 for v in df["Order_Date"] if pd.notna(v) and not is_iso(v)))
    valid = int(sum(1 for v in df["Order_Date"] if is_iso(v)))
    entry = next(f for f in fixture_manifest["fixtures"] if f["file"] == "invalid_dates.csv")
    assert invalid == entry["invalid_order_date_count"]
    assert invalid > 10 and valid > 0  # a realistic mix, not all-or-nothing
    assert df["Order_Date"].isna().sum() > 0


def test_invalid_numeric():
    df = pd.read_csv(path("invalid_numeric.csv"), dtype=str)
    for col in ("Quantity", "Unit_Price", "Total_Amount"):
        coerced = pd.to_numeric(df[col], errors="coerce")
        bad = df[col].notna() & coerced.isna()
        assert bad.sum() >= 3, col
        assert coerced.notna().sum() > 0, col
    # Default pandas inference cannot make these columns numeric.
    default = pd.read_csv(path("invalid_numeric.csv"))
    for col in ("Quantity", "Unit_Price", "Total_Amount"):
        assert not pd.api.types.is_numeric_dtype(default[col]), col


def test_missing_required_columns():
    df = pd.read_csv(path("missing_required_columns.csv"), dtype=str)
    missing = [c for c in S.RETAIL_COLUMNS if c not in df.columns]
    assert missing == REMOVED_REQUIRED_COLUMNS
    assert len(df) > 0
