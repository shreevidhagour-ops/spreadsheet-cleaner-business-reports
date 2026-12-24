"""Formatted Excel export (src/report_generator.py)."""

from __future__ import annotations

import io
from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

import src.report_generator as RG
from engine_helpers import assert_unchanged, loaded_df, snapshot
from io_utils import frames_equivalent
from src.data_analyzer import analyze_dataframe
from src.data_cleaner import clean_dataframe
from src.presets import get_preset
from src.report_generator import (
    ReportError,
    build_workbook,
    export_cleaned_data,
    report_to_bytes,
    verify_workbook,
    write_report,
)
from src.validators import validate_dataset


@pytest.fixture(scope="module")
def retail_run():
    preset = get_preset("retail")
    raw = loaded_df("retail_sales")
    validation = validate_dataset(raw, preset.schema)
    cleaning = clean_dataframe(raw, preset.cleaning)
    analysis = analyze_dataframe(cleaning.cleaned, id_column="Order_ID")
    business = preset.summary(cleaning.cleaned)
    return raw, validation, cleaning, analysis, business


def full_kwargs(run):
    _, validation, cleaning, analysis, business = run
    return dict(validation=validation, cleaning=cleaning, analysis=analysis, business=business,
                title="Retail sales report")


def test_full_report_written_and_reopened(tmp_path, retail_run):
    cleaned = retail_run[2].cleaned
    path = tmp_path / "report.xlsx"
    info = write_report(path, cleaned, **full_kwargs(retail_run))
    assert info.path == path and path.stat().st_size > 0 and info.warnings == []
    assert info.sheets == [
        "Cleaned Data", "Data Quality", "Removed Rows", "Invalid Values", "Numeric Statistics",
        "Missing Values", "Date Ranges", "Categories", "Revenue by month", "Revenue by category",
        "Revenue by payment method", "Revenue by city", "Top products"]
    dims = verify_workbook(path, info.sheets)
    assert dims["Cleaned Data"] == (len(cleaned) + 1, cleaned.shape[1])
    assert info.rows_written["Removed Rows"] == len(retail_run[2].removed_rows)


def test_cleaned_sheet_round_trips_exactly(tmp_path, retail_run):
    cleaned = retail_run[2].cleaned
    path = tmp_path / "r.xlsx"
    write_report(path, cleaned)
    back = pd.read_excel(path, sheet_name="Cleaned Data")
    back["Order_Date"] = back["Order_Date"].dt.strftime("%Y-%m-%d")
    expected = cleaned.assign(Order_Date=cleaned["Order_Date"].dt.strftime("%Y-%m-%d"))
    assert frames_equivalent(back, expected)


def test_formatting(tmp_path, retail_run):
    path = tmp_path / "f.xlsx"
    write_report(path, retail_run[2].cleaned, **full_kwargs(retail_run))
    wb = load_workbook(path)
    ws = wb["Cleaned Data"]
    header = ws[1]
    assert all(c.font.bold for c in header) and header[0].fill.fgColor.rgb.endswith("305496")
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref == f"A1:J{ws.max_row}"
    row = {ws.cell(1, j).value: ws.cell(2, j) for j in range(1, ws.max_column + 1)}
    assert row["Order_Date"].number_format == RG.DATE_FORMAT
    assert row["Quantity"].number_format == RG.INT_FORMAT
    assert row["Unit_Price"].number_format == RG.FLOAT_FORMAT
    assert row["Total_Amount"].number_format == RG.FLOAT_FORMAT
    for j in range(1, ws.max_column + 1):
        width = ws.column_dimensions[ws.cell(1, j).column_letter].width
        assert RG.MIN_COLUMN_WIDTH <= width <= RG.MAX_COLUMN_WIDTH
    assert ws.column_dimensions["D"].width >= len("Noise Cancelling Headphones")
    quality = wb["Data Quality"]
    values = [c.value for c in quality["A"] if c.value]
    assert values[0] == "Retail sales report"
    assert {"Cleaning summary", "Data quality before cleaning", "Retail summary",
            "Issues found", "Cleaning steps"} <= set(values)
    labels = {quality.cell(r, 1).value: quality.cell(r, 2).value for r in range(1, quality.max_row)}
    assert labels["Rows after"] == len(retail_run[2].cleaned)
    assert labels["Total revenue"] == retail_run[4].metrics["total_revenue"]
    assert "Electronics:" in labels["Orders by category"]
    wb.close()


def test_text_is_never_written_as_a_formula(tmp_path):
    df = pd.DataFrame({"note": ["=HYPERLINK(\"http://x\")", "+1", "@SUM(A1)", "normal"],
                       "=header": [1, 2, 3, 4]})
    path = tmp_path / "inj.xlsx"
    write_report(path, df)
    ws = load_workbook(path)["Cleaned Data"]
    assert ws["A2"].data_type == "s" and ws["A2"].value == "=HYPERLINK(\"http://x\")"
    assert ws["B1"].data_type == "s" and ws["B1"].value == "=header"
    assert pd.read_excel(path)["note"].tolist() == df["note"].tolist()


def test_illegal_and_oversized_text(tmp_path):
    df = pd.DataFrame({"t": ["bad\x00\x07char", "x" * (RG.EXCEL_MAX_CELL_CHARS + 10)]})
    info = write_report(tmp_path / "t.xlsx", df)
    assert any("cannot store" in w for w in info.warnings)
    assert any("character limit" in w for w in info.warnings)
    back = pd.read_excel(tmp_path / "t.xlsx")["t"]
    assert back.iloc[0] == "badchar" and len(back.iloc[1]) == RG.EXCEL_MAX_CELL_CHARS


def test_value_types(tmp_path):
    df = pd.DataFrame({
        "int": pd.array([1, None, 3], dtype="Int64"), "float": [1.5, np.nan, np.inf],
        "whole_count": [1.0, 2.0, 3.0], "whole_money": [100.0, 200.0, 300.0],
        "stamp": pd.Series([pd.Timestamp("2025-01-01 10:30"), pd.NaT,
                            pd.Timestamp("2025-01-02")]),
        "flag": [True, False, True], "obj_int": pd.Series([1, 2, 3], dtype=object),
        "obj_float": pd.Series([1.5, 2, 3], dtype=object),
        "obj_date": pd.Series([datetime(2025, 1, 1)] * 3, dtype=object),
        "delta": pd.to_timedelta(["1D", "2D", "3D"]),
        "tz": pd.to_datetime(["2025-01-01"] * 3).tz_localize("UTC"),
        "multi": ["a\nlonger second line", "b", "c"],
    })
    write_report(tmp_path / "v.xlsx", df)
    ws = load_workbook(tmp_path / "v.xlsx")["Cleaned Data"]
    cells = {ws.cell(1, j).value: [ws.cell(r, j) for r in (2, 3, 4)] for j in range(1, ws.max_column + 1)}
    assert cells["int"][1].value is None and cells["int"][0].number_format == RG.INT_FORMAT
    assert cells["float"][2].value is None                    # inf cannot be stored
    assert cells["whole_count"][0].number_format == RG.INT_FORMAT
    assert cells["whole_money"][0].number_format == RG.FLOAT_FORMAT
    assert cells["stamp"][0].number_format == RG.DATETIME_FORMAT and cells["stamp"][1].value is None
    assert cells["flag"][0].value is True
    assert cells["obj_int"][0].number_format == RG.INT_FORMAT
    assert cells["obj_float"][0].number_format == RG.FLOAT_FORMAT
    assert cells["obj_date"][0].number_format == RG.DATE_FORMAT
    assert cells["delta"][0].value == "1 days 00:00:00"
    assert cells["tz"][0].value == datetime(2025, 1, 1)


def test_refuses_to_overwrite(tmp_path):
    df = pd.DataFrame({"a": [1]})
    path = tmp_path / "o.xlsx"
    write_report(path, df)
    with pytest.raises(ReportError, match="already exists"):
        write_report(path, df)
    write_report(path, pd.DataFrame({"a": [2]}), overwrite=True)
    assert pd.read_excel(path)["a"].tolist() == [2]


def test_bad_destinations(tmp_path, monkeypatch):
    df = pd.DataFrame({"a": [1]})
    with pytest.raises(ReportError, match=r"saved as \.xlsx"):
        write_report(tmp_path / "x.csv", df)
    with pytest.raises(ReportError, match="does not exist"):
        write_report(tmp_path / "missing" / "x.xlsx", df)

    def locked(self, filename):
        raise PermissionError("in use")

    monkeypatch.setattr(RG.Workbook, "save", locked)
    with pytest.raises(ReportError, match="close it"):
        write_report(tmp_path / "locked.xlsx", df)


def test_report_to_bytes(retail_run):
    data, info = report_to_bytes(retail_run[2].cleaned, **full_kwargs(retail_run))
    assert data[:2] == b"PK"
    assert list(verify_workbook(io.BytesIO(data))) == info.sheets
    back = pd.read_excel(io.BytesIO(data), sheet_name="Invalid Values")
    assert len(back) == len(retail_run[2].invalid_values)


def test_export_cleaned_data_single_sheet(tmp_path):
    info = export_cleaned_data(pd.DataFrame({"a": [1, 2]}), tmp_path / "c.xlsx", sheet_name="Clean")
    assert info.sheets == ["Clean"]
    assert verify_workbook(tmp_path / "c.xlsx") == {"Clean": (3, 1)}


def test_empty_frames(tmp_path):
    info = write_report(tmp_path / "e.xlsx", pd.DataFrame({"a": [], "b": []}))
    assert info.rows_written == {"Cleaned Data": 0}
    assert list(pd.read_excel(tmp_path / "e.xlsx").columns) == ["a", "b"]
    write_report(tmp_path / "none.xlsx", pd.DataFrame())
    assert verify_workbook(tmp_path / "none.xlsx") == {"Cleaned Data": (1, 1)}


def test_sheet_names_are_sanitised_and_unique():
    df = pd.DataFrame({"a": [1]})
    tables = {"Bad/Name:*?": df, "bad_name___": df, "x" * 40: df, "'quoted'": df, "": df,
              "cleaned data": df}
    wb, info = build_workbook(df, extra_tables=tables)
    assert info.sheets[0] == "Cleaned Data"
    assert info.sheets[1:] == ["Bad_Name___", "bad_name___ (2)", "x" * 31, "quoted", "Sheet",
                               "cleaned data (2)"]
    assert all(len(s) <= 31 for s in wb.sheetnames)


def test_size_limits(monkeypatch):
    monkeypatch.setattr(RG, "EXCEL_MAX_ROWS", 3)
    with pytest.raises(ReportError, match="Export it as CSV"):
        build_workbook(pd.DataFrame({"a": [1, 2, 3]}))
    monkeypatch.setattr(RG, "EXCEL_MAX_COLUMNS", 1)
    with pytest.raises(ReportError, match="columns"):
        build_workbook(pd.DataFrame({"a": [1], "b": [2]}))


def test_verify_workbook_errors(tmp_path):
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"not a workbook")
    with pytest.raises(ReportError, match="could not be reopened"):
        verify_workbook(bad)
    write_report(tmp_path / "ok.xlsx", pd.DataFrame({"a": [1]}))
    with pytest.raises(ReportError, match="missing sheet"):
        verify_workbook(tmp_path / "ok.xlsx", ["Cleaned Data", "Summary"])


def test_quality_sheet_with_only_some_inputs(retail_run):
    _, validation, cleaning, _, business = retail_run
    for kwargs in ({"validation": validation}, {"cleaning": cleaning}, {"business": business}):
        wb, info = build_workbook(cleaning.cleaned, **kwargs)
        assert "Data Quality" in info.sheets
    business.notes.append("example note")
    try:
        wb, _ = build_workbook(cleaning.cleaned, business=business)
        values = [c.value for c in wb["Data Quality"]["B"]]
        assert "example note" in values
    finally:
        business.notes.pop()
    clean_run = clean_dataframe(pd.DataFrame({"a": ["x"]}))
    _, info = build_workbook(clean_run.cleaned, cleaning=clean_run)
    assert "Removed Rows" not in info.sheets and "Invalid Values" not in info.sheets


def test_report_does_not_modify_inputs(tmp_path, retail_run):
    cleaned = retail_run[2].cleaned
    before = snapshot(cleaned)
    write_report(tmp_path / "m.xlsx", cleaned, **full_kwargs(retail_run))
    assert_unchanged(before, cleaned)
