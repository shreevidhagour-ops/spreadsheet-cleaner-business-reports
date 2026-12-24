"""CSV / Excel loading and its error handling (src/data_loader.py)."""

from __future__ import annotations

import io
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from openpyxl import Workbook

import schemas as Sch
from conftest import SPEC_BY_NAME
from engine_helpers import DATASETS, fixture_path, loaded_df
from rules import load_raw_csv
from src.data_loader import (
    DataLoadError,
    EmptyFileError,
    FileEncodingError,
    FileParseError,
    FileTooLargeError,
    MissingColumnsError,
    UnsupportedFileTypeError,
    check_required_columns,
    decode_text,
    detect_file_type,
    find_missing_columns,
    list_excel_sheets,
    load_csv,
    load_excel,
    load_file,
)
from src.schema import parse_numeric


def make_xlsx(path, sheets: dict[str, list[list]]):
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


# --------------------------------------------------------------------------- #
# Phase 1 datasets
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", DATASETS)
def test_csv_loads_exactly_as_raw_text(name):
    """The loader keeps every raw value, identical to Phase 1's text loader."""
    loaded = load_file(SPEC_BY_NAME[name].csv_path)
    pd.testing.assert_frame_equal(loaded.df, load_raw_csv(SPEC_BY_NAME[name].csv_path))
    assert loaded.file_type == "csv" and loaded.encoding == "utf-8" and loaded.delimiter == ","
    assert loaded.warnings == []
    assert loaded.row_count == len(loaded.df) and loaded.column_count == loaded.df.shape[1]


@pytest.mark.parametrize("name", DATASETS)
def test_excel_matches_csv(name):
    """Same text cells as the CSV (numbers compared by value, since Excel
    stores 799.0 as the number 799)."""
    csv, xlsx = loaded_df(name, "csv"), loaded_df(name, "xlsx")
    assert list(csv.columns) == list(xlsx.columns) and csv.shape == xlsx.shape
    for col in csv.columns:
        a, b = parse_numeric(csv[col]), parse_numeric(xlsx[col])
        numeric = a.notna() & b.notna()
        pd.testing.assert_series_equal(a[numeric], b[numeric], check_names=False)
        pd.testing.assert_series_equal(csv[col][~numeric], xlsx[col][~numeric], check_names=False)
    loaded = load_file(SPEC_BY_NAME[name].xlsx_path)
    assert loaded.file_type == "excel" and loaded.sheet_name == "Data" and loaded.sheet_names == ["Data"]


def test_excel_keeps_padded_whitespace():
    df = loaded_df("retail_sales", "xlsx")
    assert (df["City"].dropna() != df["City"].dropna().str.strip()).sum() == 15


def test_all_columns_are_text():
    for ext in ("csv", "xlsx"):
        df = loaded_df("inventory_management", ext)
        assert all(pd.api.types.is_string_dtype(df[c]) for c in df.columns)


def test_required_columns_pass(spec):
    cols = list(load_raw_csv(spec.csv_path).columns)
    assert load_file(spec.csv_path, required_columns=cols).row_count == len(load_raw_csv(spec.csv_path))


# --------------------------------------------------------------------------- #
# Edge-case fixtures
# --------------------------------------------------------------------------- #
def test_empty_file_rejected():
    with pytest.raises(EmptyFileError, match="empty"):
        load_file(fixture_path("empty.csv"))


def test_header_only_file_loads_with_warning():
    loaded = load_file(fixture_path("header_only.csv"))
    assert list(loaded.df.columns) == Sch.RETAIL_COLUMNS
    assert not loaded.has_rows
    assert any("no data rows" in w for w in loaded.warnings)
    with pytest.raises(EmptyFileError, match="no data rows"):
        load_file(fixture_path("header_only.csv"), allow_no_rows=False)


def test_missing_required_columns_fixture():
    with pytest.raises(MissingColumnsError) as err:
        load_file(fixture_path("missing_required_columns.csv"), required_columns=Sch.RETAIL_COLUMNS)
    assert err.value.missing == ["Order_Date", "Quantity", "Total_Amount"]
    assert "missing 3 required columns: Order_Date, Quantity, Total_Amount" in str(err.value)
    assert err.value.user_message == str(err.value)


def test_text_fixtures_load_as_raw_text():
    numeric = load_file(fixture_path("invalid_numeric.csv")).df
    assert "1,299" in set(numeric["Unit_Price"]) and "Rs. 499" in set(numeric["Unit_Price"])
    nulls = load_file(fixture_path("all_null_columns.csv")).df
    assert nulls["City"].isna().all() and len(nulls) == 12
    assert len(load_file(fixture_path("only_duplicates.csv")).df) == 25


# --------------------------------------------------------------------------- #
# File types and sources
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name,kind", [("a.csv", "csv"), ("A.CSV", "csv"), ("b.xlsx", "excel"),
                                       ("c.XLSM", "excel")])
def test_detect_file_type(name, kind):
    assert detect_file_type(name) == kind


@pytest.mark.parametrize("name,hint", [("old.xls", "save it as .xlsx"), ("data.json", "Upload a"),
                                       ("notes.txt", "rename it to .csv"), ("noext", "no file extension")])
def test_unsupported_types_explain_what_to_do(name, hint):
    with pytest.raises(UnsupportedFileTypeError, match=hint):
        detect_file_type(name)
    with pytest.raises(UnsupportedFileTypeError):
        load_file(b"a,b\n1,2\n", filename=name)


def test_sources_bytes_and_file_objects(tmp_path):
    data = b"a,b\n1,2\n"
    assert load_file(data, filename="x.csv").df.to_dict("list") == {"a": ["1"], "b": ["2"]}
    assert load_file(bytearray(data), filename="x.csv").row_count == 1
    buf = io.BytesIO(data)
    buf.name = "upload.csv"
    buf.read()  # already consumed: the loader must rewind
    loaded = load_file(buf)
    assert loaded.source_name == "upload.csv" and loaded.row_count == 1
    text = io.StringIO("a\n1\n")
    text.name = "text.csv"
    assert load_file(text).row_count == 1
    assert load_file(io.BytesIO(data), filename="named.csv").source_name == "named.csv"
    with pytest.raises(ValueError, match="filename is required"):
        load_file(data)
    with pytest.raises(ValueError, match="filename is required"):
        load_file(io.BytesIO(data))
    with pytest.raises(TypeError):
        load_file(12345)


def test_missing_path_and_directory(tmp_path):
    with pytest.raises(DataLoadError, match="File not found"):
        load_file(tmp_path / "nope.csv")
    with pytest.raises(DataLoadError, match="folder"):
        load_file(tmp_path)


def test_locked_file_message(tmp_path, monkeypatch):
    path = tmp_path / "locked.csv"
    path.write_bytes(b"a\n1\n")

    def deny(self):
        raise PermissionError("locked")

    monkeypatch.setattr(type(path), "read_bytes", deny)
    with pytest.raises(DataLoadError, match="open in another program"):
        load_file(path)


def test_size_limit():
    with pytest.raises(FileTooLargeError, match="over the 10 bytes limit"):
        load_file(b"a,b\n1,2\n3,4\n", filename="x.csv", max_size_bytes=10)
    with pytest.raises(FileTooLargeError, match=r"2\.2 KB, which is over the 1\.0 KB limit"):
        load_file(b"a\n" + b"1\n" * 1100, filename="x.csv", max_size_bytes=1024)
    assert load_file(b"a\n1\n", filename="x.csv", max_size_bytes=100).row_count == 1


def test_load_csv_and_load_excel_check_type(tmp_path):
    with pytest.raises(UnsupportedFileTypeError, match="csv file was expected"):
        load_csv(SPEC_BY_NAME["retail_sales"].xlsx_path)
    with pytest.raises(UnsupportedFileTypeError, match="excel file was expected"):
        load_excel(SPEC_BY_NAME["retail_sales"].csv_path)
    assert load_csv(SPEC_BY_NAME["retail_sales"].csv_path).file_type == "csv"
    assert load_excel(SPEC_BY_NAME["retail_sales"].xlsx_path).file_type == "excel"


# --------------------------------------------------------------------------- #
# Encodings and malformed CSV
# --------------------------------------------------------------------------- #
def test_utf8_bom_is_removed_from_header():
    loaded = load_file("﻿Name,City\nAsha,Pune\n".encode("utf-8"), filename="x.csv")
    assert list(loaded.df.columns) == ["Name", "City"] and loaded.encoding == "utf-8-sig"


def test_utf16_with_bom():
    loaded = load_file("Name,City\nZoë,Pune\n".encode("utf-16"), filename="x.csv")
    assert loaded.df.iloc[0, 0] == "Zoë" and loaded.encoding == "utf-16"


def test_cp1252_fallback_warns():
    loaded = load_file("Name\nCafé\n".encode("cp1252"), filename="x.csv")
    assert loaded.df.iloc[0, 0] == "Café" and loaded.encoding == "cp1252"
    assert any("not UTF-8" in w for w in loaded.warnings)


def test_undecodable_bytes():
    # 0x81 and 0x8D are invalid in UTF-8 and undefined in Windows-1252.
    with pytest.raises(FileEncodingError, match="could not be recognised"):
        load_file(b"Name\n\x81\x8d\n", filename="x.csv")


def test_explicit_encoding_errors():
    with pytest.raises(FileEncodingError, match="could not be read as utf-8"):
        load_file("Name\nCafé\n".encode("cp1252"), filename="x.csv", encoding="utf-8")
    with pytest.raises(DataLoadError, match="not a known text encoding"):
        load_file(b"a\n1\n", filename="x.csv", encoding="no-such-codec")
    assert load_file("Name\nCafé\n".encode("cp1252"), filename="x.csv",
                     encoding="cp1252").df.iloc[0, 0] == "Café"


def test_damaged_utf16():
    with pytest.raises(FileEncodingError, match="UTF-16"):
        decode_text(b"\xff\xfe\x00")


def test_binary_and_disguised_excel_files():
    with pytest.raises(FileParseError, match="looks like an Excel workbook"):
        load_file(SPEC_BY_NAME["retail_sales"].xlsx_path.read_bytes(), filename="sales.csv")
    with pytest.raises(FileParseError, match="binary data"):
        load_file(b"a,b\n\x00\x01\x02\n", filename="x.csv")


def test_blank_only_csv():
    with pytest.raises(EmptyFileError, match="blank lines"):
        load_file(b"\n  \n\n", filename="x.csv")


def test_ragged_rows_give_line_number():
    with pytest.raises(FileParseError, match="line 3 has 3 values but the header has 2"):
        load_file(b"a,b\n1,2\n3,4,5\n", filename="x.csv")


def test_unclosed_quote():
    with pytest.raises(FileParseError, match="could not be read as CSV"):
        load_file(b'a,b\n"1,2\n3,4\n', filename="x.csv")


@pytest.mark.parametrize("sep,label", [(";", "semicolon"), ("\t", "tab"), ("|", "pipe")])
def test_delimiter_detection(sep, label):
    data = f"a{sep}b{sep}c\n1{sep}2{sep}3\n".encode()
    loaded = load_file(data, filename="x.csv")
    assert list(loaded.df.columns) == ["a", "b", "c"] and loaded.delimiter == sep
    assert any(label in w for w in loaded.warnings)


def test_explicit_delimiter_and_single_column():
    assert load_file(b"a;b\n1;2\n", filename="x.csv", delimiter=",").column_count == 1
    assert load_file(b"only\n1\n", filename="x.csv").delimiter == ","


def test_duplicate_and_unnamed_headers_csv():
    loaded = load_file(b"a,a,,b\n1,2,3,4\n", filename="x.csv")
    assert list(loaded.df.columns) == ["a", "a.1", "Unnamed: 2", "b"]
    assert any("Duplicate column names" in w and "a" in w for w in loaded.warnings)
    assert any("no header" in w for w in loaded.warnings)


def test_missing_markers_follow_pandas_defaults():
    df = load_file(b"a,b\nN/A,\n  ,x\n", filename="x.csv").df
    assert df["a"].isna().iloc[0] and df["b"].isna().iloc[0]
    assert df["a"].iloc[1] == "  "            # spaces are kept; validators report them


# --------------------------------------------------------------------------- #
# Excel specifics
# --------------------------------------------------------------------------- #
def test_excel_typed_cells_become_text(tmp_path):
    path = make_xlsx(tmp_path / "t.xlsx", {"S": [
        ["id", "qty", "price", "flag", "when", "day", None, "note"],
        [1, 3, 2.5, True, datetime(2025, 1, 2, 3, 4, 5), date(2025, 1, 3), "x", None],
        [2, 4.0, 0.1, False, datetime(2025, 1, 4), date(2025, 1, 5), None, "=SUM(A1)"],
    ]})
    df = load_file(path).df
    assert list(df.columns) == ["id", "qty", "price", "flag", "when", "day", "Unnamed: 6", "note"]
    assert df.iloc[0].tolist()[:6] == ["1", "3", "2.5", "TRUE", "2025-01-02 03:04:05", "2025-01-03"]
    assert df.iloc[1, 1] == "4" and df.iloc[1, 2] == "0.1" and df.iloc[1, 4] == "2025-01-04"
    # A formula is read as its cached result.  openpyxl-written files have no
    # cached results (Excel-saved files do), so the cell loads as missing.
    assert pd.isna(df["note"].iloc[1]) and pd.isna(df["note"].iloc[0])


def test_excel_blank_rows_and_empty_columns_dropped_with_warning(tmp_path):
    path = make_xlsx(tmp_path / "b.xlsx", {"S": [
        ["a", "b", None], [1, 2, None], [None, None, None], [3, 4, None],
    ]})
    ws_path = path
    from openpyxl import load_workbook
    wb = load_workbook(ws_path)
    wb["S"]["D10"] = None
    wb["S"]["C1"].value = None
    wb.save(ws_path)
    loaded = load_file(ws_path)
    assert list(loaded.df.columns) == ["a", "b"] and loaded.row_count == 2
    assert any("blank row" in w for w in loaded.warnings)


def test_excel_empty_column_with_formatting_is_ignored(tmp_path):
    path = make_xlsx(tmp_path / "c.xlsx", {"S": [["a", None, "c"], [1, None, 3]]})
    loaded = load_file(path)
    assert list(loaded.df.columns) == ["a", "c"]
    assert any("empty column" in w for w in loaded.warnings)


def test_excel_duplicate_headers(tmp_path):
    path = make_xlsx(tmp_path / "d.xlsx", {"S": [["x", "x", "x", "x.1"], [1, 2, 3, 4]]})
    loaded = load_file(path)
    assert list(loaded.df.columns) == ["x", "x.1", "x.2", "x.1.1"]
    assert any("Duplicate column names" in w for w in loaded.warnings)


def test_excel_sheet_selection(tmp_path):
    path = make_xlsx(tmp_path / "m.xlsx", {"First": [["a"], [1]], "Second": [["b"], [2], [3]]})
    assert list_excel_sheets(path) == ["First", "Second"]
    assert load_file(path).sheet_name == "First"
    assert load_file(path, sheet_name="Second").row_count == 2
    assert load_file(path, sheet_name=1).sheet_name == "Second"
    with pytest.raises(DataLoadError, match="Available sheets: First, Second"):
        load_file(path, sheet_name="Missing")
    with pytest.raises(DataLoadError, match="sheet number 5 does not exist"):
        load_file(path, sheet_name=4)


def test_list_excel_sheets_errors(tmp_path):
    with pytest.raises(UnsupportedFileTypeError):
        list_excel_sheets(b"a\n1\n", filename="x.csv")
    with pytest.raises(EmptyFileError):
        list_excel_sheets(b"", filename="x.xlsx")


def test_excel_empty_sheet_and_header_only(tmp_path):
    path = make_xlsx(tmp_path / "e.xlsx", {"Empty": [], "Header": [["a", "b"]]})
    with pytest.raises(EmptyFileError, match="Sheet 'Empty'"):
        load_file(path)
    loaded = load_file(path, sheet_name="Header")
    assert list(loaded.df.columns) == ["a", "b"] and not loaded.has_rows
    assert any("sheet 'Header'" in w for w in loaded.warnings)


@pytest.mark.parametrize("data", [b"not a zip file at all", b"PK\x03\x04 broken zip"])
def test_corrupt_workbook(data):
    with pytest.raises(FileParseError, match="could not be opened as an Excel workbook"):
        load_file(data, filename="broken.xlsx")


# --------------------------------------------------------------------------- #
# Headers and required columns
# --------------------------------------------------------------------------- #
def test_normalize_headers():
    loaded = load_file(b" a ,b \n1,2\n", filename="x.csv", normalize_headers=True)
    assert list(loaded.df.columns) == ["a", "b"]
    assert any("Trimmed spaces" in w for w in loaded.warnings)
    untouched = load_file(b" a ,b \n1,2\n", filename="x.csv")
    assert list(untouched.df.columns) == [" a ", "b "]
    assert load_file(b"a,b\n1,2\n", filename="x.csv", normalize_headers=True).warnings == []


def test_normalize_headers_refuses_to_create_duplicates():
    loaded = load_file(b"a, a\n1,2\n", filename="x.csv", normalize_headers=True)
    assert list(loaded.df.columns) == ["a", " a"]
    assert any("not trimmed" in w for w in loaded.warnings)


def test_missing_column_hints():
    with pytest.raises(MissingColumnsError) as err:
        load_file(b" order_id ,Unit Price,Other\n1,2,3\n", filename="x.csv",
                  required_columns=["Order_ID", "Unit_Price", "Quantity"])
    msg = str(err.value)
    assert "missing 3 required columns" in msg
    assert "' order_id ' for 'Order_ID'" in msg and "'Unit Price' for 'Unit_Price'" in msg
    assert err.value.found == [" order_id ", "Unit Price", "Other"]


def test_missing_single_column_message():
    with pytest.raises(MissingColumnsError, match="missing 1 required column: b"):
        check_required_columns(pd.DataFrame({"a": [1]}), ["a", "b"])
    check_required_columns(pd.DataFrame({"a": [1]}), ["a"])
    assert find_missing_columns(["a", "b"], ["c", "a", "d"]) == ["c", "d"]


def test_loading_never_changes_numbers_or_text():
    raw = b"Qty,Note\n007,  padded  \n1.50,=1+1\n"
    df = load_file(raw, filename="x.csv").df
    assert df["Qty"].tolist() == ["007", "1.50"]
    assert df["Note"].tolist() == ["  padded  ", "=1+1"]
    assert not pd.api.types.is_numeric_dtype(df["Qty"])
