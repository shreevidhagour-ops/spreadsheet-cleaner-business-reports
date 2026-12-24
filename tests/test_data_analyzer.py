"""Profiling and business summaries (src/data_analyzer.py)."""

from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
import pandas as pd
import pytest

from engine_helpers import DATASETS, PRESET_FOR, assert_unchanged, loaded_df, metadata, snapshot
from src.data_analyzer import (
    AnalysisError,
    InventoryColumns,
    RetailColumns,
    StudentColumns,
    analyze_dataframe,
    categorical_distribution,
    categorical_summary,
    dataset_overview,
    date_distribution,
    date_range_analysis,
    duplicate_summary,
    inventory_summary,
    missing_value_summary,
    numeric_statistics,
    retail_sales_summary,
    student_summary,
)
from src.data_cleaner import clean_dataframe
from src.presets import get_preset


@lru_cache(maxsize=None)
def _cleaned(name: str, ext: str = "csv") -> pd.DataFrame:
    return clean_dataframe(loaded_df(name, ext), get_preset(PRESET_FOR[name]).cleaning).cleaned


def cleaned(name: str, ext: str = "csv") -> pd.DataFrame:
    return _cleaned(name, ext).copy()


# --------------------------------------------------------------------------- #
# Business summaries reproduce the Phase 1 expected statistics
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("ext", ["csv", "xlsx"])
@pytest.mark.parametrize("name", DATASETS)
def test_business_metrics_match_phase1_expected_statistics(name, ext):
    summary = get_preset(PRESET_FOR[name]).summary(cleaned(name, ext))
    assert summary.metrics == metadata(name)["expected_summary_statistics"]
    assert summary.notes == []
    json.dumps(summary.metrics)                 # plain Python values only


def test_retail_tables_agree_with_metrics():
    s = retail_sales_summary(cleaned("retail_sales"))
    total = s.metrics["total_revenue"]
    for table in ("revenue_by_category", "revenue_by_payment_method", "revenue_by_city",
                  "revenue_by_month"):
        assert s.tables[table]["revenue"].sum() == pytest.approx(total, abs=0.05), table
    by_cat = s.tables["revenue_by_category"]
    assert by_cat["revenue_share_percentage"].sum() == pytest.approx(100, abs=0.05)
    assert dict(zip(by_cat["category"], by_cat["orders"])) == s.metrics["orders_by_category"]
    assert by_cat["revenue"].is_monotonic_decreasing
    months = s.tables["revenue_by_month"]
    assert len(months) == 12 and months["month"].iloc[0] == "2025-01"
    top = s.tables["top_products"]
    assert len(top) == 10 and top["product"].iloc[0] == s.metrics["top_product_by_quantity"]


def test_retail_metrics_by_hand():
    df = pd.DataFrame({
        "Order_ID": ["O1", "O2", "O3", "O4"],
        "Order_Date": pd.to_datetime(["2025-01-10", "2025-01-20", "2025-02-05", "2025-03-01"]),
        "Customer_ID": ["C1", "C1", "Unknown", "C2"],
        "Product": ["Mug", "Pen", "Mug", "Lamp"], "Category": ["Home", "Office", "Home", "Home"],
        "Quantity": [2, 10, 1, 1], "Unit_Price": [100.0, 5.0, 100.0, 300.0],
        "Total_Amount": [200.0, 50.0, 100.0, 300.0],
        "Payment_Method": ["UPI", "Cash", "UPI", "Cash"], "City": ["Pune", "Delhi", "Pune", "Delhi"],
    })
    m = retail_sales_summary(df).metrics
    assert m["total_revenue"] == 650.0 and m["average_order_value"] == 162.5
    assert m["median_order_value"] == 150.0 and m["total_quantity"] == 14
    assert m["unique_customers"] == 2           # 'Unknown' is not a customer
    assert m["revenue_by_category"] == {"Home": 600.0, "Office": 50.0}
    assert m["revenue_by_payment_method"] == {"Cash": 350.0, "UPI": 300.0}
    assert m["top_city_by_revenue"] == "Delhi" and m["top_product_by_quantity"] == "Pen"
    assert (m["order_date_min"], m["order_date_max"]) == ("2025-01-10", "2025-03-01")


def test_student_metrics_and_tables_by_hand():
    df = pd.DataFrame({
        "Student_ID": ["S1", "S2", "S3", "S4"], "Student_Name": ["A", "B", "C", "D"],
        "Class": ["Grade 10", "Grade 9", "Grade 10", "Grade 9"],
        "Attendance_Percentage": [90.0, 70.0, np.nan, 74.9],
        "Total_Fee": [1000, 1000, 2000, 2000], "Fee_Paid": [1000, 0, 500, 2000],
        "Fee_Status": ["Paid", "Unpaid", "Partial", "Paid"],
    })
    s = student_summary(df)
    m = s.metrics
    assert m["average_attendance_percentage"] == round((90 + 70 + 74.9) / 3, 2)
    assert m["students_missing_attendance"] == 1 and m["low_attendance_count_below_75"] == 2
    assert (m["total_fee_billed"], m["total_fee_collected"], m["total_fee_outstanding"]) == \
        (6000, 3500, 2500)
    assert m["collection_rate_percentage"] == 58.33
    assert m["fee_status_counts"] == {"Paid": 2, "Partial": 1, "Unpaid": 1}
    assert {"Skipped subject breakdown: column 'Subject' is not present.",
            "Skipped admission date range: column 'Admission_Date' is not present."} == set(s.notes)
    by_class = s.tables["by_class"]
    assert by_class["class"].tolist() == ["Grade 9", "Grade 10"]       # natural order
    assert by_class["fee_outstanding"].tolist() == [1000, 1500]
    assert s.tables["low_attendance"]["Student_ID"].tolist() == ["S2", "S4"]
    assert s.tables["outstanding_fees"]["outstanding"].tolist() == [1500, 1000]
    custom = student_summary(df, low_attendance_threshold=80)
    assert custom.metrics["low_attendance_count_below_80"] == 2


def test_inventory_metrics_by_hand_including_zero_stock():
    df = pd.DataFrame({
        "Product_ID": ["P1", "P2", "P3"], "Product_Name": ["A", "B", "C"],
        "Category": ["X", "X", "Y"], "Stock_Quantity": [0, 10, 5],
        "Unit_Cost": [10.0, 20.0, 50.0], "Selling_Price": [20.0, 25.0, 100.0],
        "Supplier": ["S1", "S2", "S1"], "Reorder_Level": [5, 10, np.nan],
    })
    s = inventory_summary(df)
    m = s.metrics
    assert m["total_stock_units"] == 15 and m["items_out_of_stock"] == 1
    assert m["inventory_value_at_cost"] == 450.0 and m["inventory_value_at_selling_price"] == 750.0
    assert m["potential_gross_profit"] == 300.0
    assert m["average_margin_percentage"] == round((50 + 20 + 50) / 3, 2)
    assert m["items_at_or_below_reorder_level"] == 2 and m["items_missing_reorder_level"] == 1
    assert s.tables["reorder_list"]["Product_ID"].tolist() == ["P1", "P2"]
    assert s.tables["reorder_list"]["shortfall"].tolist() == [5, 0]
    assert s.tables["by_category"]["category"].tolist() == ["Y", "X"]


def test_summaries_accept_custom_column_names():
    df = pd.DataFrame({"Amount": ["100", "250.5", "bad"], "Qty": ["1", "2", "3"],
                       "Region": ["N", "S", "N"]})
    s = retail_sales_summary(df, RetailColumns(total_amount="Amount", quantity="Qty", city="Region"))
    assert s.metrics["total_revenue"] == 350.5 and s.metrics["top_city_by_revenue"] == "S"
    assert any("Order_Date" in n for n in s.notes) and any("Product" in n for n in s.notes)
    inv = inventory_summary(pd.DataFrame({"s": [1], "c": [2.0], "p": [3.0]}),
                            InventoryColumns(stock_quantity="s", unit_cost="c", selling_price="p"))
    assert inv.metrics["inventory_value_at_cost"] == 2.0 and len(inv.notes) == 3
    stu = student_summary(pd.DataFrame({"a": [80.0], "t": [10], "f": [5]}),
                          StudentColumns(attendance="a", total_fee="t", fee_paid="f"))
    assert stu.metrics["collection_rate_percentage"] == 50.0


@pytest.mark.parametrize("func,needed", [(retail_sales_summary, "Total_Amount"),
                                         (student_summary, "Attendance_Percentage"),
                                         (inventory_summary, "Stock_Quantity")])
def test_summaries_explain_missing_required_columns(func, needed):
    with pytest.raises(AnalysisError, match=needed):
        func(pd.DataFrame({"other": [1]}))


def test_summaries_on_empty_data():
    empty = cleaned("retail_sales").iloc[:0]
    m = retail_sales_summary(empty).metrics
    assert m["row_count"] == 0 and m["total_revenue"] == 0.0
    assert m["average_order_value"] is None and m["order_date_min"] is None
    assert m["top_city_by_revenue"] is None and m["top_product_by_quantity"] is None
    sm = student_summary(cleaned("student_management").iloc[:0]).metrics
    assert sm["collection_rate_percentage"] is None and sm["average_attendance_percentage"] is None
    im = inventory_summary(cleaned("inventory_management").iloc[:0]).metrics
    assert im["average_margin_percentage"] is None and im["total_stock_units"] == 0


def test_summaries_do_not_modify_input():
    for name in DATASETS:
        df = cleaned(name)
        before = snapshot(df)
        get_preset(PRESET_FOR[name]).summary(df)
        analyze_dataframe(df)
        assert_unchanged(before, df)


# --------------------------------------------------------------------------- #
# Generic profiling
# --------------------------------------------------------------------------- #
@pytest.fixture
def small():
    return pd.DataFrame({
        "n": [1.0, 2.0, 3.0, 4.0, np.nan], "i": pd.array([0, -1, 5, 5, 5], dtype="Int64"),
        "t": ["a", "b", "a", None, "  "], "d": pd.to_datetime(["2025-01-01", "2025-03-15", None,
                                                               "2025-01-20", "2024-12-31"]),
        "flag": [True, False, True, True, False],
    })


def test_dataset_overview(small):
    o = dataset_overview(small)
    assert (o["rows"], o["columns"], o["cells"]) == (5, 5, 25)
    assert o["missing_cells"] == 4 and o["missing_percentage"] == 16.0
    assert o["numeric_columns"] == ["n", "i"] and o["date_columns"] == ["d"]
    assert o["text_columns"] == ["t"] and o["memory_bytes"] > 0
    assert dataset_overview(pd.DataFrame())["missing_percentage"] == 0.0


def test_missing_value_summary_sorted(small):
    out = missing_value_summary(small)
    assert out["column"].tolist()[:3] == ["t", "d", "n"]
    assert out["total_missing"].tolist()[:3] == [2, 1, 1]


def test_duplicate_summary():
    df = pd.DataFrame({"id": ["a", "a", "b", "b"], "v": [1, 1, 2, 3]})
    assert duplicate_summary(df) == {"duplicate_rows": 1, "duplicate_groups": 1,
                                     "duplicate_percentage": 25.0}
    with_ids = duplicate_summary(df, "id")
    assert with_ids["repeated_id_rows"] == 2 and with_ids["conflicting_id_rows"] == 1
    assert duplicate_summary(df.iloc[:0])["duplicate_percentage"] == 0.0


def test_numeric_statistics_match_pandas(small):
    stats = numeric_statistics(small).set_index("column")
    assert list(stats.index) == ["n", "i"]
    n = small["n"].dropna()
    assert stats.loc["n", "count"] == 4 and stats.loc["n", "missing"] == 1
    assert stats.loc["n", "mean"] == n.mean() and stats.loc["n", "std"] == round(n.std(), 4)
    assert (stats.loc["n", "q1"], stats.loc["n", "median"], stats.loc["n", "q3"]) == \
        (n.quantile(0.25), n.median(), n.quantile(0.75))
    assert stats.loc["i", "zeros"] == 1 and stats.loc["i", "negatives"] == 1
    assert stats.loc["i", "sum"] == 14


def test_numeric_statistics_on_text_and_empty_columns():
    df = pd.DataFrame({"x": ["1", "2", "oops"], "e": [None, None, None]})
    stats = numeric_statistics(df, ["x", "e"]).set_index("column")
    assert stats.loc["x", "count"] == 2 and stats.loc["x", "missing"] == 1
    assert pd.isna(stats.loc["e", "mean"]) and pd.isna(stats.loc["e", "std"])
    assert stats.loc["e", "sum"] == 0.0
    single = numeric_statistics(pd.DataFrame({"v": [5.0]}))
    assert pd.isna(single["std"].iloc[0]) and single["mean"].iloc[0] == 5.0
    with pytest.raises(AnalysisError, match="Columns not found: zz"):
        numeric_statistics(df, ["zz"])
    assert numeric_statistics(pd.DataFrame({"t": ["a"]})).empty


def test_categorical_distribution(small):
    dist = categorical_distribution(small, "t")
    assert dist.to_dict("list") == {"value": ["a", "b", "(missing)"], "count": [2, 1, 2],
                                    "percentage": [40.0, 20.0, 40.0]}
    no_missing = categorical_distribution(small, "t", include_missing=False)
    assert no_missing["percentage"].tolist() == [round(200 / 3, 2), round(100 / 3, 2)]
    many = pd.DataFrame({"c": list("aabbbcd")})
    top = categorical_distribution(many, "c", top_n=2)
    assert top["value"].tolist() == ["b", "a", "(other)"] and top["count"].tolist() == [3, 2, 2]
    with pytest.raises(AnalysisError):
        categorical_distribution(small, "zz")
    assert categorical_distribution(pd.DataFrame({"c": [None]}), "c",
                                    include_missing=False)["percentage"].tolist() == []


def test_categorical_summary_skips_high_cardinality():
    df = pd.DataFrame({"id": [f"ID{i}" for i in range(50)], "grp": ["x", "y"] * 25})
    out = categorical_summary(df, max_unique=10)
    assert list(out) == ["grp"]
    assert list(categorical_summary(df, columns=["id"], top_n=5)["id"]["value"])[-1] == "(other)"


def test_date_range_analysis(small):
    out = date_range_analysis(small)
    assert out.to_dict("records") == [{"column": "d", "valid": 4, "missing_or_invalid": 1,
                                       "earliest": "2024-12-31", "latest": "2025-03-15",
                                       "span_days": 74}]
    text = pd.DataFrame({"when": ["2025-01-01", "bad", None]})
    parsed = date_range_analysis(text, ["when"]).iloc[0]
    assert parsed["valid"] == 1 and parsed["missing_or_invalid"] == 2 and parsed["span_days"] == 0
    none = date_range_analysis(pd.DataFrame({"when": ["bad"]}), ["when"]).iloc[0]
    assert none["earliest"] is None and none["span_days"] is None
    with pytest.raises(AnalysisError):
        date_range_analysis(text, ["zz"])


def test_date_distribution(small):
    monthly = date_distribution(small, "d")
    assert monthly.to_dict("list") == {"period": ["2024-12", "2025-01", "2025-03"],
                                       "count": [1, 2, 1]}
    assert date_distribution(small, "d", "Y")["count"].tolist() == [1, 3]
    with pytest.raises(AnalysisError, match="freq"):
        date_distribution(small, "d", "hourly")
    with pytest.raises(AnalysisError):
        date_distribution(small, "zz")


def test_analyze_dataframe_on_cleaned_data():
    result = analyze_dataframe(cleaned("retail_sales"), id_column="Order_ID")
    assert result.overview["rows"] == metadata("retail_sales")["expected_row_count_after_cleaning"]
    assert result.duplicates["duplicate_rows"] == 0 and result.duplicates["repeated_id_rows"] == 0
    assert set(result.numeric_statistics["column"]) == {"Quantity", "Unit_Price", "Total_Amount"}
    assert {"Category", "Payment_Method", "City"} <= set(result.categorical)
    assert "Order_ID" not in result.categorical
    assert result.date_ranges["earliest"].iloc[0] == "2025-01-01"
    with pytest.raises(AnalysisError, match="ID column"):
        analyze_dataframe(cleaned("retail_sales"), id_column="nope")
