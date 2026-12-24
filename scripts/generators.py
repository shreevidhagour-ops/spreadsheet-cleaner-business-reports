"""Seeded generators for the SmartSheet synthetic datasets.

Each public ``generate_*`` function:

1. builds ``base_rows`` clean, internally consistent records;
2. injects the anomalies listed in the dataset plan (see ``config.py``),
   each one on its own disjoint set of rows;
3. appends exact and conflicting duplicates of clean rows;
4. shuffles the rows so problems are not grouped together;
5. returns ``(dataframe, injection_log)``.

All randomness comes from one ``numpy.random.Generator`` built from the seed,
so the same seed and plan always produce identical output.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

import numpy as np
import pandas as pd

import schemas as S
from anomalies import (
    RowAllocator,
    case_variant,
    empty_injection_log,
    log_count,
    pick,
    whitespace_variant,
)

# An injector mutates one cell (or a few related cells) of row ``i``.
Injector = Callable[[pd.DataFrame, int, np.random.Generator], None]


# --------------------------------------------------------------------------- #
# Shared machinery
# --------------------------------------------------------------------------- #
def _random_dates(rng: np.random.Generator, n: int, start: str, end: str) -> list[str]:
    """Return ``n`` uniformly random ISO dates between ``start`` and ``end``."""
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    offsets = rng.integers(0, (d1 - d0).days + 1, size=n)
    return [(d0 + timedelta(days=int(o))).strftime(S.DATE_FORMAT) for o in offsets]


def _apply_plan(
    df: pd.DataFrame,
    plan: dict,
    rng: np.random.Generator,
    invalid_injectors: dict[tuple[str, str], Injector],
    conflicting_variant: Injector | None,
) -> tuple[pd.DataFrame, dict]:
    """Inject every anomaly in ``plan`` into ``df`` and add duplicates.

    ``df`` must hold clean data with a RangeIndex and object dtypes.
    """
    log = empty_injection_log()
    alloc = RowAllocator(rng, len(df))
    anomalies = plan["anomalies"]

    # 1. Missing values
    for column, k in anomalies["missing"].items():
        rows = alloc.take(k)
        df.loc[rows, column] = None
        log_count(log, "missing_values_per_column", column, None, k)

    # 2. Invalid values (dataset-specific injectors)
    for (column, rule), k in anomalies["invalid"].items():
        inject = invalid_injectors[(column, rule)]
        for i in alloc.take(k):
            inject(df, i, rng)
        log_count(log, "invalid_values_per_column", column, rule, k)

    # 3. Leading / trailing whitespace
    for column, k in anomalies["whitespace"].items():
        for i in alloc.take(k):
            df.at[i, column] = whitespace_variant(df.at[i, column], rng)
        log_count(log, "formatting_issues_per_column", column,
                  "leading_trailing_whitespace", k)

    # 4. Inconsistent capitalisation
    for column, k in anomalies["capitalization"].items():
        for i in alloc.take(k):
            df.at[i, column] = case_variant(df.at[i, column], rng)
        log_count(log, "formatting_issues_per_column", column,
                  "inconsistent_capitalization", k)

    # 5. Duplicates, always copied from rows that are still clean.
    extra = []
    n_exact = plan["exact_duplicates"]
    if n_exact:
        extra.append(df.loc[alloc.take(n_exact)].copy())
    n_conflict = plan["conflicting_duplicates"]
    if n_conflict:
        if conflicting_variant is None:
            raise ValueError("conflicting duplicates requested without a variant function")
        conflicts = df.loc[alloc.take(n_conflict)].copy().reset_index(drop=True)
        for i in range(len(conflicts)):
            conflicting_variant(conflicts, i, rng)
        extra.append(conflicts)
    log["duplicate_row_count"] = n_exact
    log["duplicate_id_count"] = n_exact + n_conflict

    out = pd.concat([df, *extra], ignore_index=True)

    # 6. Shuffle so duplicates and anomalies are spread through the file.
    out = out.iloc[rng.permutation(len(out))].reset_index(drop=True)
    return out, log


def _finalize(df: pd.DataFrame, int_cols: list[str], float_cols: list[str]) -> pd.DataFrame:
    """Give numeric columns proper dtypes (nullable ints, floats)."""
    for col in int_cols:
        df[col] = pd.array(
            [None if v is None or (isinstance(v, float) and np.isnan(v)) else int(v)
             for v in df[col]],
            dtype="Int64",
        )
    for col in float_cols:
        df[col] = pd.to_numeric(df[col]).astype("float64")
    return df


# --------------------------------------------------------------------------- #
# Dataset A: Retail sales
# --------------------------------------------------------------------------- #
def _retail_base(rng: np.random.Generator, plan: dict) -> pd.DataFrame:
    n = plan["base_rows"]
    lo, hi = plan["customer_id_range"]
    categories = S.RETAIL_CATEGORIES

    cat_idx = rng.integers(0, len(categories), size=n)
    prod_idx = rng.integers(0, 5, size=n)
    products = [S.RETAIL_CATALOG[categories[c]][p] for c, p in zip(cat_idx, prod_idx)]
    # Small baskets are more common than large ones.
    qty_weights = np.array([30, 22, 15, 10, 8, 5, 4, 3, 2, 1], dtype=float)
    quantity = rng.choice(np.arange(1, 11), size=n, p=qty_weights / qty_weights.sum())
    pay_weights = np.array([15, 25, 18, 30, 8, 4], dtype=float)
    payment = rng.choice(len(S.PAYMENT_METHODS), size=n, p=pay_weights / pay_weights.sum())
    city = rng.integers(0, len(S.CITIES), size=n)

    df = pd.DataFrame({
        "Order_ID": [f"ORD-{plan['order_id_start'] + i}" for i in range(n)],
        "Order_Date": _random_dates(rng, n, *plan["date_range"]),
        "Customer_ID": [f"CUST-{int(c)}" for c in rng.integers(lo, hi + 1, size=n)],
        "Product": [p for p, _ in products],
        "Category": [categories[c] for c in cat_idx],
        "Quantity": [int(q) for q in quantity],
        "Unit_Price": [price for _, price in products],
        "Total_Amount": [round(int(q) * price, 2) for q, (_, price) in zip(quantity, products)],
        "Payment_Method": [S.PAYMENT_METHODS[p] for p in payment],
        "City": [S.CITIES[c] for c in city],
    }, dtype=object)
    return df


def _retail_injectors() -> dict[tuple[str, str], Injector]:
    def bad_date(df, i, rng):
        df.at[i, "Order_Date"] = pick(rng, S.INVALID_DATE_STRINGS)

    def non_positive_qty(df, i, rng):
        # Total_Amount is left as recorded, as a broken source system would.
        df.at[i, "Quantity"] = pick(rng, [0, 0, -1, -2, -3, -5])

    def wrong_total(df, i, rng):
        factor = pick(rng, [0.5, 0.9, 1.1, 1.25, 2.0, 10.0])
        df.at[i, "Total_Amount"] = round(df.at[i, "Total_Amount"] * factor, 2)

    def bad_category(df, i, rng):
        df.at[i, "Category"] = pick(rng, S.RETAIL_CATEGORY_VARIANTS[df.at[i, "Category"]])

    return {
        ("Order_Date", "unparseable_date"): bad_date,
        ("Quantity", "non_positive"): non_positive_qty,
        ("Total_Amount", "mismatch"): wrong_total,
        ("Category", "non_canonical"): bad_category,
    }


def generate_retail_sales(seed: int, plan: dict) -> tuple[pd.DataFrame, dict]:
    """Generate a retail sales dataset (development or validation plan)."""
    rng = np.random.default_rng(seed)
    df = _retail_base(rng, plan)
    df, log = _apply_plan(df, plan, rng, _retail_injectors(), conflicting_variant=None)
    df = _finalize(df, int_cols=["Quantity"], float_cols=["Unit_Price", "Total_Amount"])
    return df[S.RETAIL_COLUMNS], log


# --------------------------------------------------------------------------- #
# Dataset B: Student management
# --------------------------------------------------------------------------- #
def _fictional_name(rng: np.random.Generator) -> str:
    """Invent a two-part name from random syllables, e.g. 'Velor Tamikan'."""
    def part() -> str:
        k = int(rng.integers(2, 4))
        return "".join(pick(rng, S.NAME_SYLLABLES) for _ in range(k)).capitalize()
    return f"{part()} {part()}"


def _student_base(rng: np.random.Generator, plan: dict) -> pd.DataFrame:
    n = plan["base_rows"]
    classes = [pick(rng, S.CLASSES) for _ in range(n)]
    statuses = rng.choice(S.FEE_STATUSES, size=n, p=[0.55, 0.30, 0.15])
    attendance = np.clip(rng.normal(85, 8, size=n), 50, 100).round(1)

    total_fee, fee_paid = [], []
    for cls, status in zip(classes, statuses):
        fee = S.CLASS_FEES[cls]
        if status == "Paid":
            paid = fee
        elif status == "Unpaid":
            paid = 0
        else:  # Partial: strictly between 0 and the full fee, in steps of 500
            paid = int(round(fee * rng.uniform(0.2, 0.9) / 500) * 500)
            paid = min(max(paid, 500), fee - 500)
        total_fee.append(fee)
        fee_paid.append(paid)

    return pd.DataFrame({
        "Student_ID": [f"STU-{1001 + i}" for i in range(n)],
        "Student_Name": [_fictional_name(rng) for _ in range(n)],
        "Class": classes,
        "Subject": [pick(rng, S.SUBJECTS) for _ in range(n)],
        "Attendance_Percentage": [float(a) for a in attendance],
        "Total_Fee": total_fee,
        "Fee_Paid": fee_paid,
        "Fee_Status": [str(s) for s in statuses],
        "Admission_Date": _random_dates(rng, n, *plan["date_range"]),
    }, dtype=object)


def _student_injectors() -> dict[tuple[str, str], Injector]:
    def bad_attendance(df, i, rng):
        if rng.random() < 0.6:
            df.at[i, "Attendance_Percentage"] = round(float(rng.uniform(100.5, 135)), 1)
        else:
            df.at[i, "Attendance_Percentage"] = round(float(rng.uniform(-25, -0.5)), 1)

    def negative_total_fee(df, i, rng):
        df.at[i, "Total_Fee"] = -int(df.at[i, "Total_Fee"])

    def negative_fee_paid(df, i, rng):
        df.at[i, "Fee_Paid"] = -500 * int(rng.integers(1, 21))

    def bad_date(df, i, rng):
        df.at[i, "Admission_Date"] = pick(rng, S.INVALID_DATE_STRINGS)

    def bad_status(df, i, rng):
        df.at[i, "Fee_Status"] = pick(rng, S.FEE_STATUS_VARIANTS[df.at[i, "Fee_Status"]])

    return {
        ("Attendance_Percentage", "out_of_range"): bad_attendance,
        ("Total_Fee", "negative"): negative_total_fee,
        ("Fee_Paid", "negative"): negative_fee_paid,
        ("Admission_Date", "unparseable_date"): bad_date,
        ("Fee_Status", "non_canonical"): bad_status,
    }


def _student_conflict(df: pd.DataFrame, i: int, rng: np.random.Generator) -> None:
    """Same Student_ID, different (valid) subject and attendance."""
    others = [s for s in S.SUBJECTS if s != df.at[i, "Subject"]]
    df.at[i, "Subject"] = pick(rng, others)
    new_att = round(float(rng.uniform(55, 100)), 1)
    if new_att == df.at[i, "Attendance_Percentage"]:
        new_att = round(new_att - 1.0, 1)
    df.at[i, "Attendance_Percentage"] = new_att


def generate_student_management(seed: int, plan: dict) -> tuple[pd.DataFrame, dict]:
    """Generate a student management dataset with fictional students."""
    rng = np.random.default_rng(seed)
    df = _student_base(rng, plan)
    df, log = _apply_plan(df, plan, rng, _student_injectors(), _student_conflict)
    df = _finalize(df, int_cols=["Total_Fee", "Fee_Paid"],
                   float_cols=["Attendance_Percentage"])
    return df[S.STUDENT_COLUMNS], log


# --------------------------------------------------------------------------- #
# Dataset C: Inventory management
# --------------------------------------------------------------------------- #
def _inventory_base(rng: np.random.Generator, plan: dict) -> pd.DataFrame:
    n = plan["base_rows"]
    names, categories, costs, prices = [], [], [], []
    for _ in range(n):
        category = pick(rng, S.INVENTORY_CATEGORIES)
        noun, (lo, hi) = pick(rng, S.INVENTORY_CATALOG[category])
        cost = round(float(rng.uniform(lo, hi)), 2)
        names.append(f"{pick(rng, S.INVENTORY_ADJECTIVES)} {noun}")
        categories.append(category)
        costs.append(cost)
        prices.append(round(cost * float(rng.uniform(1.15, 1.8)), 2))

    return pd.DataFrame({
        "Product_ID": [f"PRD-{10001 + i}" for i in range(n)],
        "Product_Name": names,
        "Category": categories,
        "Stock_Quantity": [int(v) for v in rng.integers(0, 501, size=n)],
        "Unit_Cost": costs,
        "Selling_Price": prices,
        "Supplier": [pick(rng, S.SUPPLIERS) for _ in range(n)],
        "Reorder_Level": [int(v) for v in rng.integers(10, 101, size=n)],
    }, dtype=object)


def _inventory_injectors() -> dict[tuple[str, str], Injector]:
    def negative_stock(df, i, rng):
        df.at[i, "Stock_Quantity"] = -int(rng.integers(1, 51))

    def bad_cost(df, i, rng):
        df.at[i, "Unit_Cost"] = pick(rng, [0.0, -float(df.at[i, "Unit_Cost"])])

    def bad_price(df, i, rng):
        df.at[i, "Selling_Price"] = pick(rng, [0.0, -float(df.at[i, "Selling_Price"])])

    def text_price(df, i, rng):
        df.at[i, "Selling_Price"] = pick(rng, S.NON_NUMERIC_PRICE_STRINGS)

    def bad_category(df, i, rng):
        df.at[i, "Category"] = pick(rng, S.INVENTORY_CATEGORY_VARIANTS[df.at[i, "Category"]])

    return {
        ("Stock_Quantity", "negative"): negative_stock,
        ("Unit_Cost", "non_positive"): bad_cost,
        ("Selling_Price", "non_positive"): bad_price,
        ("Selling_Price", "non_numeric"): text_price,
        ("Category", "non_canonical"): bad_category,
    }


def _inventory_conflict(df: pd.DataFrame, i: int, rng: np.random.Generator) -> None:
    """Same Product_ID, different (valid) stock count."""
    old = int(df.at[i, "Stock_Quantity"])
    df.at[i, "Stock_Quantity"] = (old + int(rng.integers(1, 100))) % 501


def generate_inventory_management(seed: int, plan: dict) -> tuple[pd.DataFrame, dict]:
    """Generate an inventory dataset.

    ``Selling_Price`` intentionally stays an object column because it contains
    some non-numeric text, as an exported spreadsheet often does.
    """
    rng = np.random.default_rng(seed)
    df = _inventory_base(rng, plan)
    df, log = _apply_plan(df, plan, rng, _inventory_injectors(), _inventory_conflict)
    df = _finalize(df, int_cols=["Stock_Quantity", "Reorder_Level"], float_cols=["Unit_Cost"])
    return df[S.INVENTORY_COLUMNS], log
