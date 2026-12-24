"""Profiling and reference cleaning rules for the SmartSheet datasets.

Everything here works on data loaded back from the *written CSV files* with
every column read as text (``load_raw_csv``), the way an uploaded file arrives.
Metadata is therefore computed from the files on disk, not from in-memory
generator state.

For each dataset there are three functions:

* ``profile_*``  counts duplicates, missing values, invalid values and
                 formatting problems in the raw data;
* ``clean_*``    applies the predefined cleaning operations listed in
                 ``CLEANING_ASSUMPTIONS`` and records the effect of each step;
* ``summarize_*`` computes the expected business summary of the cleaned data.

The future application's cleaning output can be compared against these
reference results.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

import schemas as S

AMOUNT_TOLERANCE = 0.01  # Rupees; totals within this are treated as correct.
LOW_ATTENDANCE_THRESHOLD = 75.0


# --------------------------------------------------------------------------- #
# Generic helpers
# --------------------------------------------------------------------------- #
def load_raw_csv(path: str | Path) -> pd.DataFrame:
    """Load a CSV with every column as text and empty cells as missing."""
    return pd.read_csv(path, dtype=str, keep_default_na=True)


def to_num(s: pd.Series) -> pd.Series:
    """Parse numbers; anything unparseable becomes NaN."""
    return pd.to_numeric(s, errors="coerce")


def parse_dates(s: pd.Series) -> pd.Series:
    """Parse ISO (YYYY-MM-DD) dates; anything else becomes NaT."""
    return pd.to_datetime(s, format=S.DATE_FORMAT, errors="coerce")


def non_numeric_mask(s: pd.Series) -> pd.Series:
    """Cells that hold a value which is not a number."""
    return s.notna() & to_num(s).isna()


def unparseable_date_mask(s: pd.Series) -> pd.Series:
    """Cells that hold a value which is not a valid ISO calendar date."""
    return s.notna() & parse_dates(s).isna()


def whitespace_mask(s: pd.Series) -> pd.Series:
    """Cells with leading or trailing whitespace."""
    return s.notna() & (s != s.str.strip())


def capitalization_mask(s: pd.Series, canonical: list[str] | None = None) -> pd.Series:
    """Cells whose (stripped) text differs from the canonical form only by case.

    With ``canonical`` given, a cell is flagged when it is not in the list but
    its lower-case form matches an entry.  Without it, Title Case is the
    canonical form (used for person names).
    """
    stripped = s.str.strip()
    if canonical is None:
        return s.notna() & (stripped != stripped.str.title())
    lower = {c.lower() for c in canonical}
    return s.notna() & ~stripped.isin(canonical) & stripped.str.lower().isin(lower)


def non_canonical_mask(s: pd.Series, canonical: list[str]) -> pd.Series:
    """Cells whose stripped value is not exactly one of ``canonical``."""
    return s.notna() & ~s.str.strip().isin(canonical)


def canonicalize_case(s: pd.Series, canonical: list[str]) -> pd.Series:
    """Map values to their canonical capitalisation; unknown values unchanged."""
    lookup = {c.lower(): c for c in canonical}
    mapped = s.str.lower().map(lookup)
    return mapped.where(mapped.notna(), s)


def map_synonyms(s: pd.Series, variants: dict[str, list[str]]) -> pd.Series:
    """Map known spellings (case-insensitive) to the canonical label."""
    lookup = {}
    for canonical, alts in variants.items():
        lookup[canonical.lower()] = canonical
        for alt in alts:
            lookup[alt.lower()] = canonical
    mapped = s.str.lower().map(lookup)
    return mapped.where(mapped.notna(), s)


def _count(mask: pd.Series) -> int:
    return int(mask.sum())


def _r2(x) -> float:
    return round(float(x), 2)


def _sorted_dict(series: pd.Series, money: bool = False) -> dict:
    """Series -> JSON-friendly dict with sorted keys."""
    return {str(k): (_r2(v) if money else int(v)) for k, v in sorted(series.items())}


class StepRecorder:
    """Records how many rows each cleaning step removes or modifies."""

    def __init__(self, df: pd.DataFrame) -> None:
        self.steps: list[dict] = []
        self._rows = len(df)

    def removed(self, name: str, df: pd.DataFrame) -> None:
        self.steps.append({"step": name, "rows_before": self._rows,
                           "rows_after": len(df), "rows_removed": self._rows - len(df)})
        self._rows = len(df)

    def modified(self, name: str, n_cells: int) -> None:
        self.steps.append({"step": name, "rows_before": self._rows,
                           "rows_after": self._rows, "rows_removed": 0,
                           "cells_modified": int(n_cells)})


def _base_profile(df: pd.DataFrame, id_column: str) -> dict:
    return {
        "original_row_count": int(len(df)),
        "column_count": int(df.shape[1]),
        "columns": list(df.columns),
        "duplicate_row_count": int(df.duplicated(keep="first").sum()),
        "duplicate_id_column": id_column,
        "duplicate_id_count": int(df[id_column].duplicated(keep="first").sum()),
        "missing_values_per_column": {c: int(df[c].isna().sum()) for c in df.columns},
    }


def _formatting(df: pd.DataFrame, text_cols: list[str],
                case_rules: dict[str, list[str] | None]) -> dict:
    out = {}
    for col in text_cols:
        out[col] = {"leading_trailing_whitespace": _count(whitespace_mask(df[col]))}
        if col in case_rules:
            out[col]["inconsistent_capitalization"] = _count(
                capitalization_mask(df[col], case_rules[col]))
    return out


# --------------------------------------------------------------------------- #
# Dataset A: Retail sales (also used for the validation dataset)
# --------------------------------------------------------------------------- #
RETAIL_TEXT_COLUMNS = ["Order_ID", "Customer_ID", "Product", "Category", "Payment_Method", "City"]

RETAIL_ASSUMPTIONS = [
    "Text cells are stripped of leading/trailing whitespace.",
    "Product, City and Payment_Method are mapped case-insensitively to their canonical spelling.",
    "Category spellings (case variants and known synonyms such as 'Elec', 'Apparel', "
    "'Home/Kitchen', 'Grocery', 'Sport') are mapped to the five canonical categories.",
    "Exact duplicate rows (compared after text normalisation) are removed, keeping the first.",
    "Rows whose Order_Date is missing or not a valid YYYY-MM-DD calendar date are removed.",
    "Rows whose Quantity is missing, non-numeric, zero or negative are removed.",
    "Rows whose Unit_Price is missing, non-numeric, zero or negative are removed.",
    f"Total_Amount is recalculated as Quantity x Unit_Price when it is missing, non-numeric "
    f"or differs from that product by more than {AMOUNT_TOLERANCE}.",
    "Missing Customer_ID, Payment_Method and City are filled with 'Unknown' (rows are kept).",
    "Summary statistics are computed on the cleaned rows; money values are rounded to 2 decimals.",
]


def profile_retail(df: pd.DataFrame) -> dict:
    """Count data-quality problems in a raw retail sales table."""
    q, p, t = to_num(df["Quantity"]), to_num(df["Unit_Price"]), to_num(df["Total_Amount"])
    valid_qp = (q > 0) & (p > 0)
    mismatch = valid_qp & t.notna() & ((q * p - t).abs() > AMOUNT_TOLERANCE)

    profile = _base_profile(df, "Order_ID")
    profile["invalid_values_per_column"] = {
        "Order_Date": {"unparseable_date": _count(unparseable_date_mask(df["Order_Date"]))},
        "Quantity": {"non_numeric": _count(non_numeric_mask(df["Quantity"])),
                     "non_positive": _count(q <= 0)},
        "Unit_Price": {"non_numeric": _count(non_numeric_mask(df["Unit_Price"])),
                       "non_positive": _count(p <= 0)},
        "Total_Amount": {"non_numeric": _count(non_numeric_mask(df["Total_Amount"])),
                         "mismatch": _count(mismatch)},
        "Category": {"non_canonical": _count(non_canonical_mask(df["Category"], S.RETAIL_CATEGORIES))},
    }
    profile["formatting_issues_per_column"] = _formatting(
        df, RETAIL_TEXT_COLUMNS,
        {"Product": S.RETAIL_PRODUCTS, "City": S.CITIES, "Payment_Method": S.PAYMENT_METHODS},
    )
    return profile


def clean_retail(raw: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Apply the predefined retail cleaning operations (see RETAIL_ASSUMPTIONS)."""
    df = raw.copy()
    rec = StepRecorder(df)

    for col in RETAIL_TEXT_COLUMNS:
        df[col] = df[col].str.strip()
    df["Product"] = canonicalize_case(df["Product"], S.RETAIL_PRODUCTS)
    df["City"] = canonicalize_case(df["City"], S.CITIES)
    df["Payment_Method"] = canonicalize_case(df["Payment_Method"], S.PAYMENT_METHODS)
    df["Category"] = map_synonyms(df["Category"], S.RETAIL_CATEGORY_VARIANTS)
    rec.removed("normalise_text", df)

    df = df.drop_duplicates(keep="first")
    rec.removed("remove_exact_duplicates", df)

    df["Order_Date"] = parse_dates(df["Order_Date"])
    df = df[df["Order_Date"].notna()]
    rec.removed("remove_missing_or_invalid_order_date", df)

    df["Quantity"] = to_num(df["Quantity"])
    df = df[df["Quantity"] > 0]
    rec.removed("remove_missing_or_non_positive_quantity", df)

    df["Unit_Price"] = to_num(df["Unit_Price"])
    df = df[df["Unit_Price"] > 0]
    rec.removed("remove_missing_or_non_positive_unit_price", df)

    expected_total = (df["Quantity"] * df["Unit_Price"]).round(2)
    total = to_num(df["Total_Amount"])
    fix = total.isna() | ((total - expected_total).abs() > AMOUNT_TOLERANCE)
    df["Total_Amount"] = total.where(~fix, expected_total)
    rec.modified("recalculate_incorrect_or_missing_total_amount", int(fix.sum()))

    n_filled = 0
    for col in ["Customer_ID", "Payment_Method", "City"]:
        n_filled += int(df[col].isna().sum())
        df[col] = df[col].fillna(S.UNKNOWN)
    rec.modified("fill_missing_customer_payment_city_with_unknown", n_filled)

    df["Quantity"] = df["Quantity"].astype("int64")
    return df.reset_index(drop=True), rec.steps


def summarize_retail(df: pd.DataFrame) -> dict:
    """Expected business summary of cleaned retail data."""
    revenue = df["Total_Amount"]
    by_city = df.groupby("City")["Total_Amount"].sum()
    by_product_qty = df.groupby("Product")["Quantity"].sum()
    known_customers = df.loc[df["Customer_ID"] != S.UNKNOWN, "Customer_ID"]
    return {
        "row_count": int(len(df)),
        "total_revenue": _r2(revenue.sum()),
        "average_order_value": _r2(revenue.mean()),
        "median_order_value": _r2(revenue.median()),
        "total_quantity": int(df["Quantity"].sum()),
        "unique_customers": int(known_customers.nunique()),
        "order_date_min": df["Order_Date"].min().strftime(S.DATE_FORMAT),
        "order_date_max": df["Order_Date"].max().strftime(S.DATE_FORMAT),
        "orders_by_category": _sorted_dict(df["Category"].value_counts()),
        "revenue_by_category": _sorted_dict(df.groupby("Category")["Total_Amount"].sum(), money=True),
        "revenue_by_payment_method": _sorted_dict(
            df.groupby("Payment_Method")["Total_Amount"].sum(), money=True),
        "top_city_by_revenue": str(by_city.idxmax()),
        "top_product_by_quantity": str(by_product_qty.idxmax()),
    }


# --------------------------------------------------------------------------- #
# Dataset B: Student management
# --------------------------------------------------------------------------- #
STUDENT_TEXT_COLUMNS = ["Student_ID", "Student_Name", "Class", "Subject", "Fee_Status"]

STUDENT_ASSUMPTIONS = [
    "Text cells are stripped of leading/trailing whitespace.",
    "Student_Name is converted to Title Case; Class and Subject are mapped "
    "case-insensitively to their canonical spelling.",
    "Fee_Status spellings (case variants and synonyms such as 'Fully Paid', 'Pending', "
    "'Due', 'Part Paid') are mapped to Paid / Partial / Unpaid.",
    "Exact duplicate rows are removed, then remaining rows that repeat a Student_ID "
    "are removed (first occurrence kept).",
    "Rows with a missing Student_Name are removed.",
    "Rows whose Attendance_Percentage is present but non-numeric or outside 0-100 are "
    "removed; missing attendance is kept and excluded from attendance averages.",
    "Rows whose Total_Fee or Fee_Paid is missing, non-numeric or negative, or where "
    "Fee_Paid exceeds Total_Fee, are removed.",
    "Rows whose Admission_Date is missing or not a valid YYYY-MM-DD date are removed.",
    "Missing Subject is filled with 'Unknown'.",
    "Fee_Status is re-derived from the amounts: Paid if Fee_Paid == Total_Fee, Unpaid if "
    "Fee_Paid == 0, otherwise Partial.",
]


def _derive_fee_status(total: pd.Series, paid: pd.Series) -> pd.Series:
    return pd.Series(np.select([paid == total, paid == 0], ["Paid", "Unpaid"], "Partial"),
                     index=total.index)


def profile_students(df: pd.DataFrame) -> dict:
    """Count data-quality problems in a raw student table."""
    att = to_num(df["Attendance_Percentage"])
    total, paid = to_num(df["Total_Fee"]), to_num(df["Fee_Paid"])
    amounts_ok = (total >= 0) & (paid >= 0) & (paid <= total)
    status = map_synonyms(df["Fee_Status"].str.strip(), S.FEE_STATUS_VARIANTS)
    inconsistent = amounts_ok & status.isin(S.FEE_STATUSES) & (status != _derive_fee_status(total, paid))

    profile = _base_profile(df, "Student_ID")
    profile["invalid_values_per_column"] = {
        "Attendance_Percentage": {
            "non_numeric": _count(non_numeric_mask(df["Attendance_Percentage"])),
            "out_of_range": _count((att < 0) | (att > 100)),
        },
        "Total_Fee": {"non_numeric": _count(non_numeric_mask(df["Total_Fee"])),
                      "negative": _count(total < 0)},
        "Fee_Paid": {"non_numeric": _count(non_numeric_mask(df["Fee_Paid"])),
                     "negative": _count(paid < 0),
                     "exceeds_total_fee": _count((paid >= 0) & (total >= 0) & (paid > total))},
        "Admission_Date": {"unparseable_date": _count(unparseable_date_mask(df["Admission_Date"]))},
        "Fee_Status": {"non_canonical": _count(non_canonical_mask(df["Fee_Status"], S.FEE_STATUSES)),
                       "inconsistent_with_amounts": _count(inconsistent)},
    }
    profile["formatting_issues_per_column"] = _formatting(
        df, STUDENT_TEXT_COLUMNS,
        {"Student_Name": None, "Class": S.CLASSES, "Subject": S.SUBJECTS},
    )
    return profile


def clean_students(raw: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Apply the predefined student cleaning operations (see STUDENT_ASSUMPTIONS)."""
    df = raw.copy()
    rec = StepRecorder(df)

    for col in STUDENT_TEXT_COLUMNS:
        df[col] = df[col].str.strip()
    df["Student_Name"] = df["Student_Name"].str.title()
    df["Class"] = canonicalize_case(df["Class"], S.CLASSES)
    df["Subject"] = canonicalize_case(df["Subject"], S.SUBJECTS)
    df["Fee_Status"] = map_synonyms(df["Fee_Status"], S.FEE_STATUS_VARIANTS)
    rec.removed("normalise_text", df)

    df = df.drop_duplicates(keep="first")
    rec.removed("remove_exact_duplicates", df)
    df = df.drop_duplicates(subset="Student_ID", keep="first")
    rec.removed("remove_duplicate_student_ids", df)

    df = df[df["Student_Name"].notna()]
    rec.removed("remove_missing_student_name", df)

    att = to_num(df["Attendance_Percentage"])
    bad_att = df["Attendance_Percentage"].notna() & (att.isna() | (att < 0) | (att > 100))
    df = df[~bad_att]
    df["Attendance_Percentage"] = to_num(df["Attendance_Percentage"])
    rec.removed("remove_invalid_attendance", df)

    total, paid = to_num(df["Total_Fee"]), to_num(df["Fee_Paid"])
    df = df[(total >= 0) & (paid >= 0) & (paid <= total)]
    df["Total_Fee"] = to_num(df["Total_Fee"]).astype("int64")
    df["Fee_Paid"] = to_num(df["Fee_Paid"]).astype("int64")
    rec.removed("remove_missing_or_invalid_fee_values", df)

    df["Admission_Date"] = parse_dates(df["Admission_Date"])
    df = df[df["Admission_Date"].notna()]
    rec.removed("remove_missing_or_invalid_admission_date", df)

    n_subject = int(df["Subject"].isna().sum())
    df["Subject"] = df["Subject"].fillna(S.UNKNOWN)
    rec.modified("fill_missing_subject_with_unknown", n_subject)

    derived = _derive_fee_status(df["Total_Fee"], df["Fee_Paid"])
    rec.modified("rederive_fee_status_from_amounts", int((df["Fee_Status"] != derived).sum()))
    df["Fee_Status"] = derived
    return df.reset_index(drop=True), rec.steps


def summarize_students(df: pd.DataFrame) -> dict:
    """Expected summary of cleaned student data."""
    att = df["Attendance_Percentage"]
    billed, collected = int(df["Total_Fee"].sum()), int(df["Fee_Paid"].sum())
    return {
        "row_count": int(len(df)),
        "average_attendance_percentage": _r2(att.mean()),
        "students_missing_attendance": int(att.isna().sum()),
        "low_attendance_count_below_75": int((att < LOW_ATTENDANCE_THRESHOLD).sum()),
        "total_fee_billed": billed,
        "total_fee_collected": collected,
        "total_fee_outstanding": billed - collected,
        "collection_rate_percentage": _r2(100 * collected / billed),
        "fee_status_counts": _sorted_dict(df["Fee_Status"].value_counts()),
        "students_per_class": _sorted_dict(df["Class"].value_counts()),
        "students_per_subject": _sorted_dict(df["Subject"].value_counts()),
        "admission_date_min": df["Admission_Date"].min().strftime(S.DATE_FORMAT),
        "admission_date_max": df["Admission_Date"].max().strftime(S.DATE_FORMAT),
    }


# --------------------------------------------------------------------------- #
# Dataset C: Inventory management
# --------------------------------------------------------------------------- #
INVENTORY_TEXT_COLUMNS = ["Product_ID", "Product_Name", "Category", "Supplier"]

INVENTORY_ASSUMPTIONS = [
    "Text cells are stripped of leading/trailing whitespace.",
    "Product_Name and Supplier are mapped case-insensitively to their canonical spelling.",
    "Category spellings (case variants and synonyms such as 'Stationary', 'Office Supplies', "
    "'HW', 'Cleaning') are mapped to the five canonical categories.",
    "Exact duplicate rows are removed, then remaining rows that repeat a Product_ID are "
    "removed (first occurrence kept).",
    "Rows with a missing Product_Name are removed.",
    "Rows whose Unit_Cost or Selling_Price is missing, non-numeric, zero or negative are removed.",
    "Rows whose Stock_Quantity is missing, non-numeric or negative are removed (zero is valid).",
    "Missing Category and Supplier are filled with 'Unknown'; missing Reorder_Level is kept "
    "and such rows are excluded from reorder checks.",
    "Inventory value = Stock_Quantity x Unit_Cost; margin % = (Selling_Price - Unit_Cost) / "
    "Selling_Price x 100.",
]


def profile_inventory(df: pd.DataFrame) -> dict:
    """Count data-quality problems in a raw inventory table."""
    stock, reorder = to_num(df["Stock_Quantity"]), to_num(df["Reorder_Level"])
    cost, price = to_num(df["Unit_Cost"]), to_num(df["Selling_Price"])

    profile = _base_profile(df, "Product_ID")
    profile["invalid_values_per_column"] = {
        "Stock_Quantity": {"non_numeric": _count(non_numeric_mask(df["Stock_Quantity"])),
                           "negative": _count(stock < 0)},
        "Unit_Cost": {"non_numeric": _count(non_numeric_mask(df["Unit_Cost"])),
                      "non_positive": _count(cost <= 0)},
        "Selling_Price": {"non_numeric": _count(non_numeric_mask(df["Selling_Price"])),
                          "non_positive": _count(price <= 0),
                          "below_unit_cost": _count((cost > 0) & (price > 0) & (price < cost))},
        "Reorder_Level": {"non_numeric": _count(non_numeric_mask(df["Reorder_Level"])),
                          "negative": _count(reorder < 0)},
        "Category": {"non_canonical": _count(non_canonical_mask(df["Category"], S.INVENTORY_CATEGORIES))},
    }
    profile["formatting_issues_per_column"] = _formatting(
        df, INVENTORY_TEXT_COLUMNS,
        {"Product_Name": S.INVENTORY_PRODUCT_NAMES, "Supplier": S.SUPPLIERS},
    )
    return profile


def clean_inventory(raw: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Apply the predefined inventory cleaning operations (see INVENTORY_ASSUMPTIONS)."""
    df = raw.copy()
    rec = StepRecorder(df)

    for col in INVENTORY_TEXT_COLUMNS:
        df[col] = df[col].str.strip()
    df["Product_Name"] = canonicalize_case(df["Product_Name"], S.INVENTORY_PRODUCT_NAMES)
    df["Supplier"] = canonicalize_case(df["Supplier"], S.SUPPLIERS)
    df["Category"] = map_synonyms(df["Category"], S.INVENTORY_CATEGORY_VARIANTS)
    rec.removed("normalise_text", df)

    df = df.drop_duplicates(keep="first")
    rec.removed("remove_exact_duplicates", df)
    df = df.drop_duplicates(subset="Product_ID", keep="first")
    rec.removed("remove_duplicate_product_ids", df)

    df = df[df["Product_Name"].notna()]
    rec.removed("remove_missing_product_name", df)

    df = df[(to_num(df["Unit_Cost"]) > 0) & (to_num(df["Selling_Price"]) > 0)]
    df["Unit_Cost"] = to_num(df["Unit_Cost"])
    df["Selling_Price"] = to_num(df["Selling_Price"])
    rec.removed("remove_missing_or_invalid_prices", df)

    df = df[to_num(df["Stock_Quantity"]) >= 0]
    df["Stock_Quantity"] = to_num(df["Stock_Quantity"]).astype("int64")
    rec.removed("remove_missing_or_negative_stock", df)

    n_filled = int(df["Category"].isna().sum() + df["Supplier"].isna().sum())
    df["Category"] = df["Category"].fillna(S.UNKNOWN)
    df["Supplier"] = df["Supplier"].fillna(S.UNKNOWN)
    df["Reorder_Level"] = to_num(df["Reorder_Level"])
    rec.modified("fill_missing_category_supplier_with_unknown", n_filled)
    return df.reset_index(drop=True), rec.steps


def summarize_inventory(df: pd.DataFrame) -> dict:
    """Expected summary of cleaned inventory data."""
    value_cost = df["Stock_Quantity"] * df["Unit_Cost"]
    value_retail = df["Stock_Quantity"] * df["Selling_Price"]
    margin = (df["Selling_Price"] - df["Unit_Cost"]) / df["Selling_Price"] * 100
    known_reorder = df["Reorder_Level"].notna()
    return {
        "row_count": int(len(df)),
        "total_stock_units": int(df["Stock_Quantity"].sum()),
        "inventory_value_at_cost": _r2(value_cost.sum()),
        "inventory_value_at_selling_price": _r2(value_retail.sum()),
        "potential_gross_profit": _r2(value_retail.sum() - value_cost.sum()),
        "average_margin_percentage": _r2(margin.mean()),
        "items_at_or_below_reorder_level": int(
            (known_reorder & (df["Stock_Quantity"] <= df["Reorder_Level"])).sum()),
        "items_out_of_stock": int((df["Stock_Quantity"] == 0).sum()),
        "items_missing_reorder_level": int((~known_reorder).sum()),
        "products_per_category": _sorted_dict(df["Category"].value_counts()),
        "stock_value_by_category": _sorted_dict(
            value_cost.groupby(df["Category"]).sum(), money=True),
        "products_per_supplier": _sorted_dict(df["Supplier"].value_counts()),
    }


# --------------------------------------------------------------------------- #
# Registry used by the generation script and the tests
# --------------------------------------------------------------------------- #
RULES: dict[str, dict[str, Callable | list[str]]] = {
    "retail": {"profile": profile_retail, "clean": clean_retail,
               "summarize": summarize_retail, "assumptions": RETAIL_ASSUMPTIONS},
    "students": {"profile": profile_students, "clean": clean_students,
                 "summarize": summarize_students, "assumptions": STUDENT_ASSUMPTIONS},
    "inventory": {"profile": profile_inventory, "clean": clean_inventory,
                  "summarize": summarize_inventory, "assumptions": INVENTORY_ASSUMPTIONS},
}
