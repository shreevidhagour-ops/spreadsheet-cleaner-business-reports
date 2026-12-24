"""Edge-case upload fixtures for testing how the future app handles bad files.

Each builder returns the exact file bytes.  The manifest describing the
fixtures is computed by parsing those same bytes (``describe_fixture``), so
the recorded counts always match what is written to disk.
"""

from __future__ import annotations

import io

import pandas as pd

import schemas as S
from generators import generate_retail_sales
from io_utils import dataframe_to_csv_bytes
from rules import non_numeric_mask, unparseable_date_mask

# A tiny anomaly-free retail plan, used as the base for most fixtures.
_CLEAN_PLAN = {
    "base_rows": 20,
    "exact_duplicates": 0,
    "conflicting_duplicates": 0,
    "order_id_start": 900001,
    "customer_id_range": (9000, 9099),
    "date_range": ("2025-06-01", "2025-06-30"),
    "anomalies": {"missing": {}, "invalid": {}, "whitespace": {}, "capitalization": {}},
}

NULL_COLUMNS = ["Customer_ID", "Payment_Method", "City"]
REMOVED_REQUIRED_COLUMNS = ["Order_Date", "Quantity", "Total_Amount"]

# 20 Order_Date values: 5 valid ISO dates and 15 problems (impossible dates,
# non-ISO formats, text, blanks).  Non-ISO formats count as invalid because
# the cleaning rules accept YYYY-MM-DD only.
_DATE_VALUES = [
    "2025-06-01", "2025-02-30", "2025-13-01", "31/12/2025", "12/31/2025",
    "2025-06-02", "2025.06.15", "June 5 2025", "not a date", "TBD",
    "2025-06-03", "0000-00-00", None, "2025-04-31", "20250615",
    "2025-06-04", "yesterday", "2025-6-5x", None, "2025-06-05",
]

# 20 rows of numeric columns with assorted non-numeric content.
_QUANTITY_VALUES = ["2", "ten", "3", "1", "two", "4", "-", "5", "1", "3 units",
                    "2", "1", "x", "6", "2", "1", "N/A", "3", "1", "2"]
_UNIT_PRICE_VALUES = ["799", "Rs. 499", "1,299", "$45", "abc", "899", "349", "?", "649",
                      "1099", "free", "299", "549", "two hundred", "199", "749", "899",
                      "1399", "", "249"]
_TOTAL_VALUES = ["1598", "error", "3897", "45", "n.a.", "3596", "1745", "7.5.0", "649",
                 "3297", "0", "#", "549", "1200", "398", "749", "--", "4197", "", "498"]


def _clean_sample(seed: int) -> pd.DataFrame:
    df, _ = generate_retail_sales(seed, _CLEAN_PLAN)
    return df


def build_fixtures(seed: int) -> dict[str, tuple[bytes, str, str]]:
    """Return {file name: (bytes, description, expected handling)}."""
    sample = _clean_sample(seed)

    all_null = sample.head(12).copy()
    for col in NULL_COLUMNS:
        all_null[col] = None

    only_dupes = pd.concat([sample.head(1)] * 25, ignore_index=True)

    bad_dates = sample.copy()
    bad_dates["Order_Date"] = _DATE_VALUES

    # Numeric columns hold text here, as they would in a badly exported sheet.
    bad_numbers = sample.astype(object).copy()
    bad_numbers["Quantity"] = _QUANTITY_VALUES
    bad_numbers["Unit_Price"] = [v if v != "" else None for v in _UNIT_PRICE_VALUES]
    bad_numbers["Total_Amount"] = [v if v != "" else None for v in _TOTAL_VALUES]

    missing_cols = sample.drop(columns=REMOVED_REQUIRED_COLUMNS)

    header_only = (",".join(S.RETAIL_COLUMNS) + "\n").encode("utf-8")

    return {
        "empty.csv": (
            b"",
            "Zero-byte file.",
            "Reject the upload with a clear 'file is empty' message.",
        ),
        "header_only.csv": (
            header_only,
            "Retail header row with no data rows.",
            "Accept the schema but report that there are no records to clean.",
        ),
        "all_null_columns.csv": (
            dataframe_to_csv_bytes(all_null),
            f"12 retail rows where {', '.join(NULL_COLUMNS)} are entirely empty.",
            "Flag the fully empty columns; offer to drop them or fill them.",
        ),
        "only_duplicates.csv": (
            dataframe_to_csv_bytes(only_dupes),
            "One retail row repeated 25 times.",
            "Duplicate removal should leave exactly one row.",
        ),
        "invalid_dates.csv": (
            dataframe_to_csv_bytes(bad_dates),
            "20 retail rows; Order_Date mixes valid ISO dates, impossible dates, "
            "non-ISO formats, text and blanks.",
            "Flag every non YYYY-MM-DD value; never guess day/month order.",
        ),
        "invalid_numeric.csv": (
            dataframe_to_csv_bytes(bad_numbers),
            "20 retail rows; Quantity, Unit_Price and Total_Amount contain text, "
            "currency symbols, thousand separators and blanks.",
            "Report non-numeric cells per column instead of crashing.",
        ),
        "missing_required_columns.csv": (
            dataframe_to_csv_bytes(missing_cols),
            f"20 retail rows without the {', '.join(REMOVED_REQUIRED_COLUMNS)} columns.",
            "Reject or warn, naming the missing required columns.",
        ),
    }


def describe_fixture(name: str, data: bytes, description: str, handling: str) -> dict:
    """Build a manifest entry by parsing the fixture's bytes exactly as they
    will be written to disk (the tests re-check this against the real file)."""
    entry = {
        "file": name,
        "description": description,
        "expected_handling": handling,
        "size_bytes": len(data),
    }
    if not data:
        entry.update({"row_count": None, "columns": [], "loads_with_pandas": False,
                      "pandas_error": "EmptyDataError"})
        return entry

    df = pd.read_csv(io.BytesIO(data), dtype=str)
    entry.update({
        "loads_with_pandas": True,
        "row_count": int(len(df)),
        "columns": list(df.columns),
        "missing_required_columns": [c for c in S.RETAIL_COLUMNS if c not in df.columns],
        "entirely_null_columns": [c for c in df.columns if len(df) and df[c].isna().all()],
        "duplicate_row_count": int(df.duplicated().sum()),
        "missing_values_per_column": {c: int(df[c].isna().sum()) for c in df.columns},
    })
    if "Order_Date" in df.columns:
        entry["invalid_order_date_count"] = int(unparseable_date_mask(df["Order_Date"]).sum())
    entry["non_numeric_counts"] = {
        c: int(non_numeric_mask(df[c]).sum())
        for c in ("Quantity", "Unit_Price", "Total_Amount") if c in df.columns
    }
    return entry
