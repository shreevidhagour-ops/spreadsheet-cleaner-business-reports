"""Profiling and business summaries.

Two layers, kept separate:

* **Generic profiling** works on any DataFrame: shape, missing values,
  duplicates, numeric statistics, categorical distributions and date ranges.
* **Domain summaries** (retail, students, inventory) compute business
  metrics.  They take a column-name mapping, so files whose headers differ
  from SmartSheet's defaults can still be summarised.  Metrics whose columns
  are absent are skipped and listed in ``BusinessSummary.notes``.

Domain summaries are meant for *cleaned* data.  If text columns are passed,
numbers and dates are parsed on the fly and unparseable values are ignored.

Every function leaves its input unchanged.  Money values are rounded to two
decimals; ``None`` is returned where a statistic is undefined (e.g. the mean
of an empty column).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from typing import Sequence

import pandas as pd

from .schema import (
    DEFAULT_DATE_FORMATS,
    is_text_series,
    missing_mask,
    parse_dates,
    parse_numeric,
    to_python,
)
from .validators import detect_duplicate_rows, detect_missing_values, detect_repeated_ids


class AnalysisError(ValueError):
    """The data does not have what an analysis needs."""


def _r2(x) -> float | None:
    x = to_python(x)
    return None if x is None else round(float(x), 2)


def _sorted_dict(series: pd.Series, money: bool = False) -> dict:
    return {str(k): (_r2(v) if money else int(v)) for k, v in sorted(series.items(), key=lambda kv: str(kv[0]))}


def _date_str(x) -> str | None:
    return None if pd.isna(x) else pd.Timestamp(x).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
# Generic profiling
# --------------------------------------------------------------------------- #
def dataset_overview(df: pd.DataFrame) -> dict:
    """Rows, columns, cell counts and column types."""
    cells = int(df.size)
    missing = int(sum(missing_mask(df[c]).sum() for c in df.columns))
    return {
        "rows": int(len(df)),
        "columns": int(df.shape[1]),
        "cells": cells,
        "missing_cells": missing,
        "missing_percentage": round(100 * missing / cells, 2) if cells else 0.0,
        "duplicate_rows": detect_duplicate_rows(df).duplicate_rows,
        "numeric_columns": [str(c) for c in _numeric_columns(df)],
        "date_columns": [str(c) for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])],
        "text_columns": [str(c) for c in df.columns if is_text_series(df[c])],
        "memory_bytes": int(df.memory_usage(deep=True).sum()),
    }


def missing_value_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Per-column missing counts and percentages, most-missing first."""
    out = detect_missing_values(df)
    return out.sort_values(["total_missing", "column"], ascending=[False, True],
                           kind="stable").reset_index(drop=True)


def duplicate_summary(df: pd.DataFrame, id_column: str | None = None) -> dict:
    """Exact duplicate rows, and repeated IDs when an ID column is given."""
    dup = detect_duplicate_rows(df)
    out = {"duplicate_rows": dup.duplicate_rows, "duplicate_groups": dup.duplicate_groups,
           "duplicate_percentage": round(100 * dup.duplicate_rows / len(df), 2) if len(df) else 0.0}
    if id_column is not None:
        ids = detect_repeated_ids(df, id_column)
        out.update({"id_column": id_column, "repeated_id_rows": ids.repeated_rows,
                    "repeated_ids": ids.repeated_ids, "conflicting_id_rows": ids.conflicting,
                    "missing_ids": ids.missing_ids})
    return out


def _numeric_columns(df: pd.DataFrame) -> list:
    return [c for c in df.columns
            if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]


NUMERIC_STAT_COLUMNS = ["column", "count", "missing", "mean", "std", "min", "q1", "median",
                        "q3", "max", "sum", "zeros", "negatives"]


def numeric_statistics(df: pd.DataFrame, columns: Sequence[str] | None = None) -> pd.DataFrame:
    """Descriptive statistics for numeric columns.

    By default every numeric-typed column is included.  Columns named in
    ``columns`` are parsed as numbers even if stored as text (unparseable
    values are excluded from the statistics and counted as missing).
    """
    if columns is None:
        columns = _numeric_columns(df)
    else:
        absent = [c for c in columns if c not in df.columns]
        if absent:
            raise AnalysisError(f"Columns not found: {', '.join(absent)}.")
    rows = []
    for col in columns:
        v = parse_numeric(df[col])
        known = v.dropna()
        n = len(known)
        rows.append({
            "column": str(col), "count": n, "missing": int(len(v) - n),
            "mean": _round(known.mean()) if n else None,
            "std": _round(known.std()) if n > 1 else None,
            "min": _round(known.min()) if n else None,
            "q1": _round(known.quantile(0.25)) if n else None,
            "median": _round(known.median()) if n else None,
            "q3": _round(known.quantile(0.75)) if n else None,
            "max": _round(known.max()) if n else None,
            "sum": _round(known.sum()) if n else 0.0,
            "zeros": int((known == 0).sum()), "negatives": int((known < 0).sum()),
        })
    return pd.DataFrame(rows, columns=NUMERIC_STAT_COLUMNS)


def _round(x, digits: int = 4):
    x = to_python(x)
    return None if x is None or (isinstance(x, float) and math.isinf(x)) else round(float(x), digits)


def categorical_distribution(df: pd.DataFrame, column: str, top_n: int | None = None,
                             include_missing: bool = True) -> pd.DataFrame:
    """Value counts with percentages, most frequent first (ties alphabetical).

    With ``top_n``, the remaining values are grouped as ``(other)``; missing
    cells appear as ``(missing)`` when ``include_missing`` is True.
    """
    if column not in df.columns:
        raise AnalysisError(f"Column '{column}' was not found.")
    s = df[column]
    missing = missing_mask(s)
    counts = s[~missing].astype(str).value_counts()
    table = pd.DataFrame({"value": counts.index, "count": counts.to_numpy()})
    table = table.sort_values(["count", "value"], ascending=[False, True], kind="stable")
    if top_n is not None and len(table) > top_n:
        other = int(table["count"].iloc[top_n:].sum())
        table = pd.concat([table.iloc[:top_n],
                           pd.DataFrame({"value": ["(other)"], "count": [other]})])
    if include_missing and missing.any():
        table = pd.concat([table, pd.DataFrame({"value": ["(missing)"],
                                                "count": [int(missing.sum())]})])
    total = len(s) if include_missing else int((~missing).sum())
    table["percentage"] = (100 * table["count"] / total).round(2) if total else 0.0
    return table.reset_index(drop=True)


def categorical_summary(df: pd.DataFrame, columns: Sequence[str] | None = None,
                        max_unique: int = 30, top_n: int = 20) -> dict[str, pd.DataFrame]:
    """Distributions for text columns with at most ``max_unique`` distinct values.

    High-cardinality columns (IDs, names) are skipped unless named in ``columns``.
    """
    if columns is None:
        columns = [c for c in df.columns if is_text_series(df[c])
                   and df[c][~missing_mask(df[c])].astype(str).nunique() <= max_unique]
    return {str(c): categorical_distribution(df, c, top_n=top_n) for c in columns}


DATE_RANGE_COLUMNS = ["column", "valid", "missing_or_invalid", "earliest", "latest", "span_days"]


def date_range_analysis(df: pd.DataFrame, columns: Sequence[str] | None = None,
                        formats: Sequence[str] = DEFAULT_DATE_FORMATS) -> pd.DataFrame:
    """Earliest / latest date and span per date column.

    Datetime-typed columns are included automatically; text columns named in
    ``columns`` are parsed with ``formats``.
    """
    if columns is None:
        columns = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
    rows = []
    for col in columns:
        if col not in df.columns:
            raise AnalysisError(f"Column '{col}' was not found.")
        d = parse_dates(df[col], formats)
        known = d.dropna()
        rows.append({
            "column": str(col), "valid": int(len(known)),
            "missing_or_invalid": int(len(d) - len(known)),
            "earliest": _date_str(known.min()) if len(known) else None,
            "latest": _date_str(known.max()) if len(known) else None,
            "span_days": int((known.max() - known.min()).days) if len(known) else None,
        })
    return pd.DataFrame(rows, columns=DATE_RANGE_COLUMNS)


def date_distribution(df: pd.DataFrame, column: str, freq: str = "M",
                      formats: Sequence[str] = DEFAULT_DATE_FORMATS) -> pd.DataFrame:
    """Row counts per period (``M`` month, ``Q`` quarter, ``Y`` year, ``W`` week)."""
    if column not in df.columns:
        raise AnalysisError(f"Column '{column}' was not found.")
    if freq not in ("D", "W", "M", "Q", "Y"):
        raise AnalysisError("freq must be one of D, W, M, Q, Y.")
    d = parse_dates(df[column], formats).dropna()
    periods = d.dt.to_period(freq).astype(str)
    counts = periods.value_counts().sort_index()
    return pd.DataFrame({"period": counts.index, "count": counts.to_numpy()})


@dataclass
class AnalysisResult:
    overview: dict
    missing_values: pd.DataFrame
    duplicates: dict
    numeric_statistics: pd.DataFrame
    categorical: dict[str, pd.DataFrame]
    date_ranges: pd.DataFrame


def analyze_dataframe(df: pd.DataFrame, *, id_column: str | None = None,
                      date_columns: Sequence[str] | None = None,
                      max_unique: int = 30) -> AnalysisResult:
    """Run all generic profiling in one call."""
    if id_column is not None and id_column not in df.columns:
        raise AnalysisError(f"ID column '{id_column}' was not found.")
    return AnalysisResult(
        overview=dataset_overview(df),
        missing_values=missing_value_summary(df),
        duplicates=duplicate_summary(df, id_column),
        numeric_statistics=numeric_statistics(df),
        categorical=categorical_summary(df, max_unique=max_unique),
        date_ranges=date_range_analysis(df, date_columns),
    )


# --------------------------------------------------------------------------- #
# Domain summaries
# --------------------------------------------------------------------------- #
@dataclass
class BusinessSummary:
    """Headline metrics (JSON-friendly) and supporting tables."""

    domain: str
    metrics: dict
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _resolve(df: pd.DataFrame, mapping, required: Sequence[str], domain: str) -> dict[str, str | None]:
    cols = {f.name: getattr(mapping, f.name) for f in fields(mapping)}
    absent = [cols[k] for k in required if cols[k] not in df.columns]
    if absent:
        raise AnalysisError(
            f"A {domain} summary needs these columns, which were not found: {', '.join(absent)}.")
    return {k: (v if v in df.columns else None) for k, v in cols.items()}


def _skip(notes: list[str], metric: str, column: str) -> None:
    notes.append(f"Skipped {metric}: column '{column}' is not present.")


@dataclass(frozen=True)
class RetailColumns:
    order_id: str = "Order_ID"
    order_date: str = "Order_Date"
    customer_id: str = "Customer_ID"
    product: str = "Product"
    category: str = "Category"
    quantity: str = "Quantity"
    unit_price: str = "Unit_Price"
    total_amount: str = "Total_Amount"
    payment_method: str = "Payment_Method"
    city: str = "City"


def retail_sales_summary(df: pd.DataFrame, columns: RetailColumns = RetailColumns(),
                         unknown_label: str = "Unknown", top_n: int = 10) -> BusinessSummary:
    """Revenue, order value, customers and breakdowns for retail sales.

    Requires the total-amount column; other metrics are computed when their
    columns exist.  ``unknown_label`` customers are not counted as unique
    customers.
    """
    c = _resolve(df, columns, ["total_amount"], "retail sales")
    notes: list[str] = []
    revenue = parse_numeric(df[c["total_amount"]])
    m: dict = {
        "row_count": int(len(df)),
        "total_revenue": _r2(revenue.sum()),
        "average_order_value": _r2(revenue.mean()),
        "median_order_value": _r2(revenue.median()),
    }
    tables: dict[str, pd.DataFrame] = {}
    qty = parse_numeric(df[c["quantity"]]) if c["quantity"] else None
    if qty is not None:
        m["total_quantity"] = int(qty.sum())
    else:
        _skip(notes, "total_quantity", columns.quantity)
    if c["customer_id"]:
        cust = df[c["customer_id"]]
        m["unique_customers"] = int(cust[present(cust) & (cust != unknown_label)].nunique())
    else:
        _skip(notes, "unique_customers", columns.customer_id)
    if c["order_date"]:
        dates = parse_dates(df[c["order_date"]])
        m["order_date_min"] = _date_str(dates.min())
        m["order_date_max"] = _date_str(dates.max())
        month = dates.dt.to_period("M").astype(str).where(dates.notna())
        by_month = revenue.groupby(month).agg(["count", "sum"])
        tables["revenue_by_month"] = pd.DataFrame({
            "month": by_month.index, "orders": by_month["count"].astype(int).to_numpy(),
            "revenue": by_month["sum"].round(2).to_numpy()})
    else:
        _skip(notes, "order date range", columns.order_date)

    def breakdown(key: str, label: str) -> pd.DataFrame:
        g = pd.DataFrame({"key": df[c[key]], "revenue": revenue,
                          "quantity": qty if qty is not None else 0}).groupby("key")
        t = pd.DataFrame({label: g.size().index, "orders": g.size().to_numpy(),
                          "quantity": g["quantity"].sum().to_numpy(),
                          "revenue": g["revenue"].sum().round(2).to_numpy()})
        total = t["revenue"].sum()
        t["revenue_share_percentage"] = (100 * t["revenue"] / total).round(2) if total else 0.0
        return t.sort_values(["revenue", label], ascending=[False, True]).reset_index(drop=True)

    if c["category"]:
        m["orders_by_category"] = _sorted_dict(df[c["category"]].value_counts())
        m["revenue_by_category"] = _sorted_dict(revenue.groupby(df[c["category"]]).sum(), money=True)
        tables["revenue_by_category"] = breakdown("category", "category")
    else:
        _skip(notes, "category breakdown", columns.category)
    if c["payment_method"]:
        m["revenue_by_payment_method"] = _sorted_dict(
            revenue.groupby(df[c["payment_method"]]).sum(), money=True)
        tables["revenue_by_payment_method"] = breakdown("payment_method", "payment_method")
    else:
        _skip(notes, "payment breakdown", columns.payment_method)
    if c["city"]:
        by_city = revenue.groupby(df[c["city"]]).sum()
        m["top_city_by_revenue"] = str(by_city.idxmax()) if len(by_city) else None
        tables["revenue_by_city"] = breakdown("city", "city")
    else:
        _skip(notes, "city breakdown", columns.city)
    if c["product"] and qty is not None:
        by_qty = qty.groupby(df[c["product"]]).sum()
        m["top_product_by_quantity"] = str(by_qty.idxmax()) if len(by_qty) else None
        top = breakdown("product", "product").sort_values(
            ["quantity", "product"], ascending=[False, True]).head(top_n)
        tables["top_products"] = top.reset_index(drop=True)
    elif not c["product"]:
        _skip(notes, "product breakdown", columns.product)
    return BusinessSummary("retail", m, tables, notes)


def present(s: pd.Series) -> pd.Series:
    return ~missing_mask(s)


@dataclass(frozen=True)
class StudentColumns:
    student_id: str = "Student_ID"
    student_name: str = "Student_Name"
    class_name: str = "Class"
    subject: str = "Subject"
    attendance: str = "Attendance_Percentage"
    total_fee: str = "Total_Fee"
    fee_paid: str = "Fee_Paid"
    fee_status: str = "Fee_Status"
    admission_date: str = "Admission_Date"


def student_summary(df: pd.DataFrame, columns: StudentColumns = StudentColumns(),
                    low_attendance_threshold: float = 75.0) -> BusinessSummary:
    """Attendance and fee collection metrics for student records.

    Missing attendance is excluded from the average and counted separately.
    Collection rate = fees collected / fees billed x 100.
    """
    c = _resolve(df, columns, ["attendance", "total_fee", "fee_paid"], "student")
    notes: list[str] = []
    att = parse_numeric(df[c["attendance"]])
    billed_s, paid_s = parse_numeric(df[c["total_fee"]]), parse_numeric(df[c["fee_paid"]])
    billed, collected = float(billed_s.sum()), float(paid_s.sum())
    m: dict = {
        "row_count": int(len(df)),
        "average_attendance_percentage": _r2(att.mean()),
        "students_missing_attendance": int(att.isna().sum()),
        f"low_attendance_count_below_{low_attendance_threshold:g}":
            int((att < low_attendance_threshold).sum()),
        "total_fee_billed": _int_or_float(billed),
        "total_fee_collected": _int_or_float(collected),
        "total_fee_outstanding": _int_or_float(billed - collected),
        "collection_rate_percentage": _r2(100 * collected / billed) if billed else None,
    }
    tables: dict[str, pd.DataFrame] = {}
    if c["fee_status"]:
        m["fee_status_counts"] = _sorted_dict(df[c["fee_status"]].value_counts())
        tables["fee_status"] = categorical_distribution(df, c["fee_status"])
    else:
        _skip(notes, "fee status counts", columns.fee_status)
    if c["class_name"]:
        m["students_per_class"] = _sorted_dict(df[c["class_name"]].value_counts())
        g = pd.DataFrame({"cls": df[c["class_name"]], "att": att, "billed": billed_s,
                          "paid": paid_s}).groupby("cls")
        t = pd.DataFrame({
            "class": g.size().index, "students": g.size().to_numpy(),
            "average_attendance": g["att"].mean().round(2).to_numpy(),
            "fee_billed": g["billed"].sum().to_numpy(),
            "fee_collected": g["paid"].sum().to_numpy(),
        })
        t["fee_outstanding"] = t["fee_billed"] - t["fee_collected"]
        t["collection_rate_percentage"] = (100 * t["fee_collected"] / t["fee_billed"]
                                           .where(t["fee_billed"] != 0)).round(2)
        tables["by_class"] = t.sort_values("class", key=_natural_key).reset_index(drop=True)
    else:
        _skip(notes, "class breakdown", columns.class_name)
    if c["subject"]:
        m["students_per_subject"] = _sorted_dict(df[c["subject"]].value_counts())
    else:
        _skip(notes, "subject breakdown", columns.subject)
    if c["admission_date"]:
        dates = parse_dates(df[c["admission_date"]])
        m["admission_date_min"] = _date_str(dates.min())
        m["admission_date_max"] = _date_str(dates.max())
    else:
        _skip(notes, "admission date range", columns.admission_date)

    low = att < low_attendance_threshold
    keep = [x for x in (c["student_id"], c["student_name"], c["class_name"]) if x]
    low_table = df.loc[low, keep].copy()
    low_table["attendance_percentage"] = att[low]
    tables["low_attendance"] = low_table.sort_values("attendance_percentage").reset_index(drop=True)
    owing = paid_s < billed_s
    owe_table = df.loc[owing, keep].copy()
    owe_table["outstanding"] = (billed_s - paid_s)[owing]
    tables["outstanding_fees"] = owe_table.sort_values(
        "outstanding", ascending=False, kind="stable").reset_index(drop=True)
    return BusinessSummary("students", m, tables, notes)


def _int_or_float(x: float):
    return int(x) if float(x).is_integer() else round(x, 2)


def _natural_key(s: pd.Series) -> pd.Series:
    """Sort 'Grade 10' after 'Grade 9'."""
    import re
    return s.map(lambda v: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(v))])


@dataclass(frozen=True)
class InventoryColumns:
    product_id: str = "Product_ID"
    product_name: str = "Product_Name"
    category: str = "Category"
    stock_quantity: str = "Stock_Quantity"
    unit_cost: str = "Unit_Cost"
    selling_price: str = "Selling_Price"
    supplier: str = "Supplier"
    reorder_level: str = "Reorder_Level"


def inventory_summary(df: pd.DataFrame, columns: InventoryColumns = InventoryColumns()) -> BusinessSummary:
    """Stock value, margins and reorder status for inventory records.

    Inventory value = stock x unit cost.  Margin % = (price - cost) / price x 100,
    averaged over items with a positive price.  Items with no reorder level
    are excluded from reorder checks and counted separately.
    """
    c = _resolve(df, columns, ["stock_quantity", "unit_cost", "selling_price"], "inventory")
    notes: list[str] = []
    stock = parse_numeric(df[c["stock_quantity"]])
    cost, price = parse_numeric(df[c["unit_cost"]]), parse_numeric(df[c["selling_price"]])
    value_cost, value_price = stock * cost, stock * price
    margin = ((price - cost) / price.where(price > 0) * 100)
    m: dict = {
        "row_count": int(len(df)),
        "total_stock_units": int(stock.sum()),
        "inventory_value_at_cost": _r2(value_cost.sum()),
        "inventory_value_at_selling_price": _r2(value_price.sum()),
        "potential_gross_profit": _r2(value_price.sum() - value_cost.sum()),
        "average_margin_percentage": _r2(margin.mean()),
    }
    tables: dict[str, pd.DataFrame] = {}
    if c["reorder_level"]:
        reorder = parse_numeric(df[c["reorder_level"]])
        known = reorder.notna()
        at_or_below = known & stock.notna() & (stock <= reorder)
        m["items_at_or_below_reorder_level"] = int(at_or_below.sum())
        keep = [x for x in (c["product_id"], c["product_name"], c["category"], c["supplier"]) if x]
        t = df.loc[at_or_below, keep].copy()
        t["stock_quantity"] = stock[at_or_below]
        t["reorder_level"] = reorder[at_or_below]
        t["shortfall"] = t["reorder_level"] - t["stock_quantity"]
        tables["reorder_list"] = t.sort_values(["shortfall"], ascending=False,
                                               kind="stable").reset_index(drop=True)
    else:
        _skip(notes, "reorder checks", columns.reorder_level)
    m["items_out_of_stock"] = int((stock == 0).sum())
    if c["reorder_level"]:
        m["items_missing_reorder_level"] = int((~known).sum())

    def breakdown(key: str, label: str) -> pd.DataFrame:
        g = pd.DataFrame({"key": df[c[key]], "stock": stock, "vc": value_cost, "vp": value_price,
                          "margin": margin}).groupby("key")
        return pd.DataFrame({
            label: g.size().index, "products": g.size().to_numpy(),
            "stock_units": g["stock"].sum().astype(int).to_numpy(),
            "value_at_cost": g["vc"].sum().round(2).to_numpy(),
            "value_at_selling_price": g["vp"].sum().round(2).to_numpy(),
            "average_margin_percentage": g["margin"].mean().round(2).to_numpy(),
        }).sort_values(["value_at_cost", label], ascending=[False, True]).reset_index(drop=True)

    if c["category"]:
        m["products_per_category"] = _sorted_dict(df[c["category"]].value_counts())
        m["stock_value_by_category"] = _sorted_dict(value_cost.groupby(df[c["category"]]).sum(),
                                                    money=True)
        tables["by_category"] = breakdown("category", "category")
    else:
        _skip(notes, "category breakdown", columns.category)
    if c["supplier"]:
        m["products_per_supplier"] = _sorted_dict(df[c["supplier"]].value_counts())
        tables["by_supplier"] = breakdown("supplier", "supplier")
    else:
        _skip(notes, "supplier breakdown", columns.supplier)
    return BusinessSummary("inventory", m, tables, notes)
