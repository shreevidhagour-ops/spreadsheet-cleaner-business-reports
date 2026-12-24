"""Phase 3: tests for the Streamlit app's service layer (no Streamlit needed).

``components/services.py`` sits between the pages and the ``src`` engine:
loading uploads and demos, the quality score, cleaning options, analysis
and exports.  These tests run it directly on bytes, as an upload would.
"""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pandas as pd
import plotly.graph_objects as go
import pytest

from components import charts
from components import services as S
from src.data_cleaner import clean_dataframe
from src.data_loader import DataLoadError, EmptyFileError, FileParseError, FileTooLargeError
from src.presets import get_preset

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "data" / "fixtures"
DEMOS = ("retail", "students", "inventory")


def _xlsx_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, df in sheets.items():
            df.to_excel(writer, sheet_name=name, index=False)
    return buf.getvalue()


@pytest.fixture(scope="module")
def demos() -> dict[str, S.Dataset]:
    return {key: S.load_demo_dataset(key) for key in DEMOS}


def _fresh(key: str) -> S.Dataset:
    return S.load_demo_dataset(key)


# --------------------------------------------------------------------------- #
# Uploads
# --------------------------------------------------------------------------- #
class TestUploads:
    def test_csv_upload(self):
        data = (ROOT / "data" / "demo" / "retail_sales.csv").read_bytes()
        ds = S.load_uploaded_file(data, "retail_sales.csv")
        assert ds.source == "upload" and not ds.is_demo
        assert ds.file_type == "csv"
        assert ds.rows == 1000 and ds.columns == 10
        assert ds.preset_key == "retail" and ds.detected_preset == "retail"
        assert ds.size_bytes == len(data)

    def test_xlsx_upload_matches_csv(self):
        csv_ds = _fresh("students")
        data = _xlsx_bytes({"Students": csv_ds.original})
        ds = S.load_uploaded_file(data, "students.xlsx")
        assert ds.file_type == "excel"
        assert ds.preset_key == "students"
        assert ds.original.shape == csv_ds.original.shape
        assert list(ds.original.columns) == list(csv_ds.original.columns)

    def test_xlsx_sheet_selection(self):
        a = pd.DataFrame({"x": ["1", "2"]})
        b = pd.DataFrame({"y": ["a", "b", "c"]})
        data = _xlsx_bytes({"First": a, "Second": b})
        assert S.excel_sheet_names(data, "book.xlsx") == ["First", "Second"]
        ds = S.load_uploaded_file(data, "book.xlsx", sheet="Second")
        assert ds.sheet_name == "Second"
        assert list(ds.original.columns) == ["y"] and ds.rows == 3
        assert ds.sheet_names == ["First", "Second"]

    def test_xlsx_formula_text_is_not_executed(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Name", "Value"])
        ws.append(["placeholder", "=SUM(1,2)"])   # a real formula with no cached result
        ws.append(["Bob", "3"])
        ws["A2"].value = "=1+1"
        ws["A2"].data_type = "s"                   # text that merely looks like a formula
        buf = io.BytesIO()
        wb.save(buf)
        ds = S.load_uploaded_file(buf.getvalue(), "f.xlsx")
        # Text stays text, and the real formula is not calculated (no cached value).
        assert ds.original["Name"].iloc[0] == "=1+1"
        assert pd.isna(ds.original["Value"].iloc[0])
        out, _info, _name = S.cleaned_excel(ds)
        ws = openpyxl.load_workbook(io.BytesIO(out)).active
        values = [c.value for row in ws.iter_rows() for c in row]
        assert "=1+1" in values
        assert all(getattr(c, "data_type", None) != "f" for row in ws.iter_rows() for c in row)

    def test_upload_name_is_reduced_to_base_name(self):
        ds = S.load_uploaded_file(b"a,b\n1,2\n", "C:/secret/folder/data.csv")
        assert ds.name == "data.csv"

    @pytest.mark.parametrize("name", ["data.txt", "data.xls", "data.json", "data"])
    def test_unsupported_extension(self, name):
        with pytest.raises(DataLoadError) as err:
            S.load_uploaded_file(b"a,b\n1,2\n", name)
        assert "CSV or XLSX" in err.value.user_message

    def test_empty_file(self):
        with pytest.raises(EmptyFileError):
            S.load_uploaded_file((FIXTURES / "empty.csv").read_bytes(), "empty.csv")

    def test_header_only_file_loads_with_warning(self):
        ds = S.load_uploaded_file((FIXTURES / "header_only.csv").read_bytes(), "header_only.csv")
        assert ds.rows == 0 and ds.columns == 10
        assert any("no data rows" in w for w in ds.load_warnings)

    def test_corrupt_xlsx(self):
        with pytest.raises(FileParseError) as err:
            S.load_uploaded_file(b"PK\x03\x04 not really a zip", "broken.xlsx")
        assert "could not be opened" in err.value.user_message

    def test_csv_renamed_as_xlsx(self):
        with pytest.raises(DataLoadError):
            S.load_uploaded_file(b"a,b\n1,2\n", "renamed.xlsx")

    def test_oversized_file(self, monkeypatch):
        monkeypatch.setattr(S, "MAX_UPLOAD_BYTES", 10)
        with pytest.raises(FileTooLargeError):
            S.load_uploaded_file(b"a,b\n1,2\n3,4\n5,6\n", "big.csv")

    def test_generic_file_has_no_preset(self):
        ds = S.load_uploaded_file(b"city,temp\nParis,21\nOslo,9\n", "weather.csv")
        assert ds.preset_key is None and ds.preset_label == "Generic dataset"
        assert S.missing_preset_columns(ds) == []

    def test_missing_preset_columns(self):
        ds = S.load_uploaded_file((FIXTURES / "missing_required_columns.csv").read_bytes(),
                                  "missing.csv")
        S.change_preset(ds, "retail")
        assert S.missing_preset_columns(ds)  # names the absent columns

    def test_upload_does_not_touch_disk(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        S.load_uploaded_file(b"a,b\n1,2\n", "x.csv")
        assert list(tmp_path.iterdir()) == []


# --------------------------------------------------------------------------- #
# Demo datasets
# --------------------------------------------------------------------------- #
class TestDemos:
    @pytest.mark.parametrize("key,rows", [("retail", 1000), ("students", 300), ("inventory", 500)])
    def test_demo_loads(self, demos, key, rows):
        ds = demos[key]
        assert ds.is_demo and ds.preset_key == key and ds.rows == rows

    def test_demo_metadata_is_labelled_synthetic(self):
        for demo in S.DEMO_DATASETS.values():
            assert "fictional" in demo.description
            assert demo.path.is_file()

    def test_unknown_demo(self):
        with pytest.raises(S.ServiceError):
            S.load_demo_dataset("nope")

    def test_missing_demo_file(self, monkeypatch, tmp_path):
        monkeypatch.setattr(S, "DEMO_DIR", tmp_path)
        with pytest.raises(S.ServiceError, match="not available"):
            S.load_demo_dataset("retail")


# --------------------------------------------------------------------------- #
# Dataset type and quality
# --------------------------------------------------------------------------- #
class TestQuality:
    def test_change_preset_discards_cleaning(self):
        ds = _fresh("retail")
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        S.change_preset(ds, None)
        assert ds.preset_key is None and not ds.is_cleaned and ds.options is None
        with pytest.raises(S.ServiceError):
            S.change_preset(ds, "unknown")

    def test_change_to_same_preset_keeps_cleaning(self):
        ds = _fresh("retail")
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        S.change_preset(ds, "retail")
        assert ds.is_cleaned

    @pytest.mark.parametrize("key,score,grade", [
        ("retail", 70.2, "Fair"), ("students", 65.3, "Needs attention"),
        ("inventory", 71.6, "Fair")])
    def test_quality_scores_of_demos(self, demos, key, score, grade):
        q = S.quality_for(demos[key], "original")
        assert q.overall == pytest.approx(score, abs=0.05)
        assert q.grade == grade
        assert 0 <= q.clean_rows <= q.total_rows == demos[key].rows

    def test_score_is_share_of_problem_free_rows(self, demos):
        ds = demos["retail"]
        q = S.quality_for(ds, "original")
        masks = S.row_issue_masks(ds.original, S.schema_for(ds, "original"))
        bad = None
        for m in masks.values():
            if m is not None:
                bad = m if bad is None else (bad | m)
        assert q.clean_rows == int((~bad).sum())
        assert q.overall == pytest.approx(100 * q.clean_rows / q.total_rows, abs=0.05)

    def test_quality_improves_after_cleaning(self):
        for key in DEMOS:
            ds = _fresh(key)
            ds.options = S.default_options(ds)
            ds.preview = S.run_cleaning(ds, ds.options)
            S.apply_preview(ds)
            assert S.quality_for(ds, "cleaned").overall > S.quality_for(ds, "original").overall

    def test_perfect_data_scores_100(self):
        ds = S.load_uploaded_file(b"a,b\nx,1\ny,2\n", "ok.csv")
        q = S.quality_for(ds)
        assert q.overall == 100 and q.grade == "Excellent"

    def test_empty_data_has_no_score(self):
        ds = S.load_uploaded_file((FIXTURES / "header_only.csv").read_bytes(), "h.csv")
        q = S.quality_for(ds)
        assert q.overall is None and q.total_rows == 0
        assert S.grade_for(None) == "Not available"

    def test_grades(self):
        assert S.grade_for(99) == "Excellent"
        assert S.grade_for(90) == "Good"
        assert S.grade_for(75) == "Fair"
        assert S.grade_for(10) == "Needs attention"

    def test_tables(self, demos):
        ds = demos["retail"]
        types = S.column_types_table(ds.original)
        assert len(types) == ds.columns
        table = S.invalid_values_table(S.validation_for(ds))
        assert {"Column", "Problem", "Count", "Examples"} <= set(table.columns)
        assert (table["Count"] > 0).all()
        assert S.problem_label("some_new_problem")  # never empty

    def test_validation_is_cached(self, demos):
        ds = demos["inventory"]
        assert S.validation_for(ds) is S.validation_for(ds)


# --------------------------------------------------------------------------- #
# Cleaning
# --------------------------------------------------------------------------- #
class TestCleaning:
    @pytest.mark.parametrize("key", DEMOS)
    def test_default_options_reproduce_preset(self, key):
        ds = _fresh(key)
        ui_result = S.run_cleaning(ds, S.default_options(ds))
        engine_result = clean_dataframe(ds.original, get_preset(key).cleaning)
        pd.testing.assert_frame_equal(ui_result.cleaned, engine_result.cleaned)

    @pytest.mark.parametrize("key", DEMOS)
    def test_original_is_never_modified(self, key):
        ds = _fresh(key)
        before = ds.original.copy(deep=True)
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        S.cleaned_excel(ds)
        S.full_report(ds)
        S.cleaned_csv(ds)
        S.reset_cleaning(ds)
        pd.testing.assert_frame_equal(ds.original, before)

    def test_apply_requires_preview(self):
        ds = _fresh("retail")
        with pytest.raises(S.ServiceError):
            S.apply_preview(ds)

    def test_apply_and_reset(self):
        ds = _fresh("students")
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        assert ds.is_cleaned and ds.working is ds.cleaning.cleaned
        assert ds.applied_options is not ds.options
        assert ds.applied_options.signature() == ds.options.signature()
        S.reset_cleaning(ds)
        assert not ds.is_cleaned and ds.working is ds.original and ds.preview is None

    def test_signature_tracks_changes(self):
        ds = _fresh("retail")
        a = S.default_options(ds)
        b = a.copy()
        assert a.signature() == b.signature()
        b.remove_duplicates = False
        assert a.signature() != b.signature()

    def test_generic_defaults_only_convert_clean_columns(self):
        data = b"n,mixed,d,t\n1,1,2025-01-01,x\n2,two,2025-02-01,y\n"
        ds = S.load_uploaded_file(data, "g.csv")
        opts = S.default_options(ds)
        assert opts.numeric_columns == ["n"]
        assert opts.date_columns == ["d"]
        result = S.run_cleaning(ds, opts)
        assert result.cleaned["mixed"].tolist() == ["1", "two"]  # untouched

    def test_options_ignore_absent_columns(self):
        ds = _fresh("retail")
        opts = S.default_options(ds)
        opts.numeric_columns.append("Not_A_Column")
        opts.capitalization["Ghost"] = "title"
        S.options_to_config(opts, ds.original)  # does not raise

    def test_empty_fill_value_is_rejected(self):
        ds = S.load_uploaded_file(b"a,b\nx,\ny,2\n", "g.csv")
        opts = S.default_options(ds)
        opts.missing_rules = {"b": ("fill_value", "")}
        with pytest.raises(S.ServiceError):
            S.options_to_config(opts, ds.original)

    def test_numeric_fill_value_is_cast(self):
        ds = S.load_uploaded_file(b"a,b\nx,\ny,2\n", "g.csv")
        opts = S.default_options(ds)
        opts.missing_rules = {"b": ("fill_value", "0")}
        result = S.run_cleaning(ds, opts)
        assert result.cleaned["b"].tolist() == [0, 2]

    def test_custom_mapping(self):
        ds = S.load_uploaded_file(b"id,c\n1,red\n2,RED\n3,blue\n", "g.csv")
        opts = S.default_options(ds)
        opts.custom_mappings = {"c": {"RED": "red"}}
        result = S.run_cleaning(ds, opts)
        assert result.cleaned["c"].tolist() == ["red", "red", "blue"]

    def test_mapping_can_create_duplicates_that_are_then_removed(self):
        ds = S.load_uploaded_file(b"c\nred\nRED\nblue\n", "g.csv")
        opts = S.default_options(ds)
        opts.custom_mappings = {"c": {"RED": "red"}}
        result = S.run_cleaning(ds, opts)
        assert result.cleaned["c"].tolist() == ["red", "blue"]
        assert len(result.removed_rows) == 1

    def test_placeholders_count_as_valid_after_cleaning(self):
        ds = _fresh("retail")
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        placeholders = S.placeholder_values(ds)
        assert placeholders  # retail fills some text columns with "Unknown"
        assert S.quality_for(ds, "cleaned").overall == pytest.approx(100.0)

    def test_header_only_cleaning(self):
        ds = S.load_uploaded_file((FIXTURES / "header_only.csv").read_bytes(), "h.csv")
        result = S.run_cleaning(ds, S.default_options(ds))
        assert len(result.cleaned) == 0

    def test_only_duplicates_fixture(self):
        ds = S.load_uploaded_file((FIXTURES / "only_duplicates.csv").read_bytes(), "d.csv")
        result = S.run_cleaning(ds, S.default_options(ds))
        assert 0 < len(result.cleaned) < ds.rows

    def test_tables_for_ui(self):
        ds = _fresh("inventory")
        result = S.run_cleaning(ds, S.default_options(ds))
        steps = S.cleaning_steps_table(result)
        assert list(steps.columns) == ["Step", "Rows before", "Rows removed", "Cells changed",
                                       "Rows after"]
        values = S.distinct_values(ds.original, "Category", limit=5)
        assert len(values) <= 5 and values["Rows"].is_monotonic_decreasing


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #
class TestAnalysis:
    def test_typed_view_is_a_copy(self, demos):
        ds = demos["retail"]
        typed, converted = S.typed_view(ds.original)
        assert "Quantity" in converted and "Order_Date" in converted
        assert pd.api.types.is_numeric_dtype(typed["Quantity"])
        assert not pd.api.types.is_numeric_dtype(ds.original["Quantity"])

    @pytest.mark.parametrize("key", DEMOS)
    def test_business_summary_for_presets(self, demos, key):
        summary, reason = S.business_summary_for(demos[key], "original")
        assert summary is not None and reason is None and summary.metrics

    def test_no_business_summary_for_generic_data(self):
        ds = S.load_uploaded_file(b"city,temp\nParis,21\n", "w.csv")
        summary, reason = S.business_summary_for(ds, "original")
        assert summary is None and "retail" in reason

    def test_business_summary_on_incomplete_data(self):
        ds = S.load_uploaded_file((FIXTURES / "missing_required_columns.csv").read_bytes(),
                                  "m.csv")
        S.change_preset(ds, "retail")
        summary, reason = S.business_summary_for(ds, "original")
        assert summary is None and reason

    def test_analysis_cache_separates_versions(self):
        ds = _fresh("retail")
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        original = S.analysis_for(ds, "original")[0]
        cleaned = S.analysis_for(ds, "cleaned")[0]
        assert original is not cleaned
        assert original.overview["rows"] == 1000
        assert cleaned.overview["rows"] == len(ds.cleaning.cleaned)


# --------------------------------------------------------------------------- #
# Exports
# --------------------------------------------------------------------------- #
class TestExports:
    def test_original_export_when_not_cleaned(self, demos):
        data, info, name = S.cleaned_excel(demos["inventory"])
        assert name == "inventory_management_original.xlsx"
        wb = openpyxl.load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["Original Data"]
        assert wb.active.max_row == 501

    def test_cleaned_exports(self):
        ds = _fresh("retail")
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        S.apply_preview(ds)
        n = len(ds.cleaning.cleaned)

        data, _info, name = S.cleaned_excel(ds)
        assert name == "retail_sales_cleaned.xlsx"
        ws = openpyxl.load_workbook(io.BytesIO(data))["Cleaned Data"]
        assert ws.max_row == n + 1

        report, _info, rname = S.full_report(ds)
        sheets = openpyxl.load_workbook(io.BytesIO(report)).sheetnames
        assert rname == "retail_sales_report.xlsx"
        assert {"Cleaned Data", "Data Quality", "Removed Rows"} <= set(sheets)

        csv_bytes, cname = S.cleaned_csv(ds)
        assert cname == "retail_sales_cleaned.csv"
        assert csv_bytes.startswith(b"\xef\xbb\xbf")
        back = pd.read_csv(io.BytesIO(csv_bytes), encoding="utf-8-sig", dtype=str)
        assert len(back) == n
        assert back["Order_Date"].str.match(r"^\d{4}-\d{2}-\d{2}$").all()

    def test_report_sections_are_optional(self, demos):
        ds = demos["students"]
        small, _i, _n = S.full_report(ds, include_quality=False, include_analysis=False,
                                      include_business=False)
        sheets = openpyxl.load_workbook(io.BytesIO(small)).sheetnames
        assert sheets == ["Original Data"]

    def test_generic_report_has_no_business_sheets(self):
        ds = S.load_uploaded_file(b"city,temp\nParis,21\nOslo,9\n", "w.csv")
        data, _i, _n = S.full_report(ds)
        sheets = openpyxl.load_workbook(io.BytesIO(data)).sheetnames
        assert not any("Retail" in s or "Student" in s or "Inventory" in s for s in sheets)

    @pytest.mark.parametrize("name,stem", [
        ("my report (v2).xlsx", "my_report_v2"), ("../../etc.csv", "etc"),
        ("???.csv", "dataset"), ("a" * 100 + ".csv", "a" * 60)])
    def test_safe_stem(self, name, stem):
        assert S.safe_stem(name) == stem


# --------------------------------------------------------------------------- #
# Formatting helpers and charts
# --------------------------------------------------------------------------- #
def test_formatters():
    assert S.fmt_int(1234567) == "1,234,567"
    assert S.fmt_num(1234.5) == "1,234.50"
    assert S.fmt_pct(12.345) == "12.3%"
    assert S.fmt_size(512) == "512 bytes"
    assert S.fmt_size(2048) == "2.0 KB"
    assert S.fmt_size(3 * 1024 * 1024) == "3.0 MB"
    for missing in (None, float("nan")):
        assert S.fmt_num(missing) == "—" and S.fmt_pct(missing) == "—"


class TestCharts:
    def test_ranked_bars_sorted_with_tail_folded(self):
        labels = [f"c{i}" for i in range(30)]
        values = list(range(30))
        fig = charts.ranked_bars(labels, values, value_label="Rows", max_bars=10)
        bar = fig.data[0]
        assert isinstance(fig, go.Figure) and len(bar.y) == 10  # 9 largest + "All others"
        assert "All others (21)" in list(bar.y)
        others = list(bar.y).index("All others (21)")
        assert bar.x[others] == sum(range(21))
        assert len(fig.data) == 1 and not fig.layout.showlegend  # one series, no legend

    def test_empty_inputs_give_message_not_error(self):
        for fig in (charts.ranked_bars([], [], value_label="x"),
                    charts.histogram(pd.Series([], dtype=float), label="x"),
                    charts.line_trend([], [], x_label="x", y_label="y")):
            assert isinstance(fig, go.Figure)
            assert fig.layout.annotations  # explains why it is empty

    def test_multi_series_use_fixed_palette_and_legend(self):
        fig = charts.grouped_bars(["a", "b"], {"One": [1, 2], "Two": [3, 4]},
                                  value_label="v", category_label="c")
        colors = [t.marker.color for t in fig.data]
        assert colors == list(charts.CATEGORICAL[:2])
        assert fig.layout.showlegend is not False

    def test_score_bars_range(self):
        fig = charts.score_bars(["Completeness", "Validity"], [90.0, None])
        low, high = fig.layout.xaxis.range
        assert low == 0 and 100 <= high <= 110  # headroom for the value labels

    def test_other_charts(self):
        assert charts.vertical_bars(["a"], [1], value_label="v", category_label="c").data
        assert charts.stacked_bars(["a"], {"x": [1], "y": [2]}, value_label="v").data
        assert charts.histogram(pd.Series([1.0, 2.0, 3.0]), label="x").data
        assert charts.line_trend(["2025-01"], [5], x_label="m", y_label="v").data
