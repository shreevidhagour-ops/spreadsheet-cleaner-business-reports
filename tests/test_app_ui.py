"""Phase 3: UI tests that run the real Streamlit app headlessly.

They use ``streamlit.testing.v1.AppTest``, which executes ``app.py`` and its
pages without a browser.  AppTest cannot drive ``st.file_uploader``, so an
uploaded file is simulated by putting the result of
``services.load_uploaded_file`` (the same call the upload page makes) into
session state.
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from components import services as S
from components import state

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")
FIXTURES = ROOT / "data" / "fixtures"
PAGES = ["views/dashboard.py", "views/upload.py", "views/quality.py", "views/cleaning.py",
         "views/analysis.py", "views/reports.py"]
TIMEOUT = 120


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def new_app() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.run()
    return at


def go(at: AppTest, page: str) -> AppTest:
    at.switch_page(page)
    at.run()
    return at


def assert_ok(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def button(at: AppTest, label: str):
    matches = [b for b in at.button if b.label == label]
    assert matches, f"no button {label!r}; have {[b.label for b in at.button]}"
    return matches[0]


def dataset(at: AppTest) -> S.Dataset | None:
    return at.session_state[state.DATASET_KEY] if state.DATASET_KEY in at.session_state else None


def with_dataset(ds: S.Dataset, page: str = "views/dashboard.py") -> AppTest:
    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.session_state[state.DATASET_KEY] = ds
    at.run()
    return go(at, page) if page != "views/dashboard.py" else at


def load_demo_via_ui(at: AppTest, key: str) -> AppTest:
    go(at, "views/upload.py")
    at.session_state["ss_upload_tab"] = "demo"
    at.run()
    next(b for b in at.button if b.key == f"demo_{key}").click()
    at.run()
    return at


def text_of(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [i.value for i in at.info] + [w.value for w in at.warning]
    parts += [s.value for s in at.success]
    return "\n".join(parts)


@pytest.fixture(scope="module")
def retail_upload() -> S.Dataset:
    data = (ROOT / "data" / "demo" / "retail_sales.csv").read_bytes()
    return S.load_uploaded_file(data, "retail_sales.csv")


# --------------------------------------------------------------------------- #
# Empty state: nothing is invented without data
# --------------------------------------------------------------------------- #
class TestWithoutData:
    def test_dashboard_starts_empty(self):
        at = new_app()
        assert_ok(at)
        assert dataset(at) is None  # nothing is loaded automatically
        assert any("No dataset is loaded" in i.value for i in at.info)
        assert "Quality score" not in text_of(at)
        assert "QUALITY SCORE" not in text_of(at).upper().replace("DATA-QUALITY SCORE", "")

    @pytest.mark.parametrize("page", PAGES[2:])
    def test_data_pages_show_empty_state(self, page):
        at = go(new_app(), page)
        assert_ok(at)
        assert "No dataset loaded" in text_of(at) or "Upload a dataset" in [b.label for b in at.button]
        assert not at.metric  # no statistics shown

    def test_upload_page_offers_upload_and_demos(self):
        at = go(new_app(), "views/upload.py")
        assert_ok(at)
        assert at.session_state["ss_upload_tab"] == "upload"
        at.session_state["ss_upload_tab"] = "demo"
        at.run()
        demo_buttons = [b for b in at.button if (b.key or "").startswith("demo_")]
        assert len(demo_buttons) == 3
        assert "synthetic demonstration data" in text_of(at)
        assert dataset(at) is None  # showing demos does not load one


# --------------------------------------------------------------------------- #
# Navigation
# --------------------------------------------------------------------------- #
class TestNavigation:
    def test_every_page_opens_with_and_without_data(self):
        at = new_app()
        for page in PAGES:
            go(at, page)
            assert_ok(at)
        load_demo_via_ui(at, "students")
        for page in PAGES:
            go(at, page)
            assert_ok(at)

    def test_try_demo_button_opens_demo_tab(self):
        at = new_app()
        button(at, "Try a demo dataset").click()
        at.run()
        assert at.session_state["ss_upload_tab"] == "demo"
        assert any((b.key or "").startswith("demo_") for b in at.button)

    def test_dataset_survives_page_switches(self):
        at = load_demo_via_ui(new_app(), "inventory")
        ds = dataset(at)
        for page in PAGES + PAGES[::-1]:
            go(at, page)
        assert dataset(at) is ds


# --------------------------------------------------------------------------- #
# Loading data
# --------------------------------------------------------------------------- #
class TestLoading:
    def test_demo_loads_only_on_click(self):
        at = load_demo_via_ui(new_app(), "retail")
        assert_ok(at)
        ds = dataset(at)
        assert ds is not None and ds.is_demo and ds.rows == 1000
        assert "Synthetic demo data" in text_of(at)
        assert any("Loaded" in a["message"] for a in at.session_state[state.ACTIVITY_KEY])

    def test_csv_upload_shown_on_every_page(self, retail_upload):
        at = with_dataset(retail_upload)
        assert_ok(at)
        assert "retail_sales.csv" in text_of(at)
        assert "1,000" in text_of(at)
        for page in PAGES[1:]:
            go(at, page)
            assert_ok(at)

    def test_xlsx_upload(self):
        df = pd.read_csv(ROOT / "data" / "demo" / "inventory_management.csv", dtype=str)
        buf = io.BytesIO()
        df.to_excel(buf, sheet_name="Stock", index=False)
        ds = S.load_uploaded_file(buf.getvalue(), "inventory.xlsx")
        at = with_dataset(ds, "views/upload.py")
        assert_ok(at)
        assert "Inventory management" in text_of(at)
        go(at, "views/quality.py")
        assert_ok(at)

    def test_generic_dataset_has_no_business_view(self):
        ds = S.load_uploaded_file(b"city,temp,date\nParis,21,2025-01-01\nOslo,9,2025-01-02\n",
                                  "weather.csv")
        at = with_dataset(ds, "views/analysis.py")
        assert_ok(at)
        labels = [t.label for t in at.tabs]
        assert not any("insights" in label for label in labels)
        for word in ("Revenue", "Attendance", "Stock value"):
            assert word not in text_of(at)
        go(at, "views/reports.py")
        assert_ok(at)
        assert at.checkbox(key="rep_business").disabled

    @pytest.mark.parametrize("fixture", ["header_only.csv", "all_null_columns.csv",
                                         "missing_required_columns.csv", "invalid_dates.csv",
                                         "invalid_numeric.csv", "only_duplicates.csv"])
    def test_edge_case_files_work_on_every_page(self, fixture):
        ds = S.load_uploaded_file((FIXTURES / fixture).read_bytes(), fixture)
        at = with_dataset(ds)
        assert_ok(at)
        for page in PAGES[1:]:
            go(at, page)
            assert_ok(at)

    def test_header_only_warning(self):
        ds = S.load_uploaded_file((FIXTURES / "header_only.csv").read_bytes(), "header_only.csv")
        at = with_dataset(ds, "views/upload.py")
        assert "no data rows" in text_of(at)

    def test_missing_columns_warning(self):
        ds = S.load_uploaded_file((FIXTURES / "missing_required_columns.csv").read_bytes(),
                                  "missing.csv")
        at = with_dataset(ds, "views/upload.py")
        at.selectbox(key=f"preset_{ds.id}").set_value("retail")
        at.run()
        assert_ok(at)
        assert dataset(at).preset_key == "retail"
        assert any("does not have" in w.value for w in at.warning)

    def test_remove_dataset(self):
        at = load_demo_via_ui(new_app(), "retail")
        button(at, "Remove dataset").click()
        at.run()
        assert dataset(at) is None
        go(at, "views/dashboard.py")
        assert any("No dataset is loaded" in i.value for i in at.info)


# --------------------------------------------------------------------------- #
# Quality page
# --------------------------------------------------------------------------- #
class TestQualityPage:
    def test_numbers_come_from_validators(self, retail_upload):
        at = with_dataset(retail_upload, "views/quality.py")
        assert_ok(at)
        q = S.quality_for(retail_upload)
        page = text_of(at)
        assert f"{q.overall:.1f}" in page and q.grade in page
        assert f"{q.clean_rows:,} of {q.total_rows:,} rows" in page

    def test_issue_filter_persists_across_pages(self, retail_upload):
        at = with_dataset(retail_upload, "views/quality.py")
        key = state.widget_key(retail_upload, "issue_filter")
        assert at.multiselect(key=key).value == ["error", "warning", "info"]
        at.multiselect(key=key).set_value(["warning"])
        at.run()
        assert_ok(at)
        go(at, "views/dashboard.py")
        go(at, "views/quality.py")
        assert at.multiselect(key=key).value == ["warning"]


# --------------------------------------------------------------------------- #
# Cleaning workflow
# --------------------------------------------------------------------------- #
class TestCleaningWorkflow:
    def test_preview_apply_reset(self):
        at = load_demo_via_ui(new_app(), "retail")
        go(at, "views/cleaning.py")
        assert_ok(at)
        ds = dataset(at)
        original = ds.original.copy(deep=True)

        assert button(at, "Apply cleaning").disabled  # nothing previewed yet
        button(at, "Preview cleaning").click()
        at.run()
        assert_ok(at)
        assert ds.preview is not None and not ds.is_cleaned  # preview does not apply

        button(at, "Apply cleaning").click()
        at.run()
        assert_ok(at)
        assert ds.is_cleaned and len(ds.cleaning.cleaned) == 896
        pd.testing.assert_frame_equal(ds.original, original)

        button(at, "Reset to original").click()
        at.run()
        assert_ok(at)
        assert not ds.is_cleaned
        pd.testing.assert_frame_equal(ds.original, original)

    def test_changed_option_makes_preview_stale(self):
        at = load_demo_via_ui(new_app(), "students")
        go(at, "views/cleaning.py")
        button(at, "Preview cleaning").click()
        at.run()
        assert not button(at, "Apply cleaning").disabled
        ds = dataset(at)
        at.checkbox(key=state.widget_key(ds, "remove_duplicates")).uncheck()
        at.run()
        assert_ok(at)
        assert ds.options.remove_duplicates is False
        assert button(at, "Apply cleaning").disabled

    def test_options_persist_when_switching_pages(self):
        at = load_demo_via_ui(new_app(), "inventory")
        go(at, "views/cleaning.py")
        ds = dataset(at)
        key = state.widget_key(ds, "strip_whitespace")
        at.checkbox(key=key).uncheck()
        at.run()
        go(at, "views/analysis.py")
        go(at, "views/dashboard.py")
        go(at, "views/cleaning.py")
        assert_ok(at)
        assert at.checkbox(key=key).value is False
        assert ds.options.strip_whitespace is False

    def test_analysis_choices_persist_when_switching_pages(self, retail_upload):
        at = with_dataset(retail_upload, "views/analysis.py")
        num_key = state.widget_key(retail_upload, "num_col")
        freq_key = state.widget_key(retail_upload, "date_freq")
        at.selectbox(key=num_key).set_value("Unit_Price")
        at.button_group(key=freq_key).set_value("Q")
        at.run()
        assert_ok(at)
        go(at, "views/reports.py")
        go(at, "views/analysis.py")
        assert_ok(at)
        assert at.selectbox(key=num_key).value == "Unit_Price"
        assert at.button_group(key=freq_key).value == "Q"

    def test_restore_recommended(self):
        at = load_demo_via_ui(new_app(), "inventory")
        go(at, "views/cleaning.py")
        ds = dataset(at)
        key = state.widget_key(ds, "remove_duplicates")
        at.checkbox(key=key).uncheck()
        at.run()
        button(at, "Restore recommended").click()
        at.run()
        assert_ok(at)
        assert at.checkbox(key=key).value is True
        assert ds.options.signature() == S.default_options(ds).signature()

    def test_cleaned_data_used_downstream(self):
        at = load_demo_via_ui(new_app(), "students")
        go(at, "views/cleaning.py")
        button(at, "Preview cleaning").click()
        at.run()
        button(at, "Apply cleaning").click()
        at.run()
        ds = dataset(at)
        go(at, "views/quality.py")
        assert_ok(at)
        assert f"{S.quality_for(ds, 'cleaned').overall:.1f}" in text_of(at)
        go(at, "views/dashboard.py")
        assert_ok(at)
        assert "cleaned" in text_of(at).lower()


# --------------------------------------------------------------------------- #
# Reports and exports
# --------------------------------------------------------------------------- #
class TestExports:
    def _cleaned_app(self, key: str = "retail") -> AppTest:
        at = load_demo_via_ui(new_app(), key)
        go(at, "views/cleaning.py")
        button(at, "Preview cleaning").click()
        at.run()
        button(at, "Apply cleaning").click()
        at.run()
        return go(at, "views/reports.py")

    def test_original_export_warning_without_cleaning(self):
        at = load_demo_via_ui(new_app(), "retail")
        go(at, "views/reports.py")
        assert_ok(at)
        assert any("No cleaning has been applied" in i.value for i in at.info)

    def test_prepare_data_and_report(self):
        at = self._cleaned_app()
        assert_ok(at)
        button(at, "Prepare Excel file").click()
        at.run()
        assert_ok(at)
        assert any("retail_sales_cleaned.xlsx" in s.value for s in at.success)
        button(at, "Prepare report").click()
        at.run()
        assert_ok(at)
        assert any("retail_sales_report.xlsx" in s.value for s in at.success)
        exports = at.session_state[state.EXPORTS_KEY]
        assert len(exports) == 2
        assert all(isinstance(data, bytes) and data[:2] == b"PK"  # real XLSX (zip) files
                   for data, _info, _name in exports.values())

    def test_report_without_optional_sheets(self):
        at = self._cleaned_app("inventory")
        at.checkbox(key="rep_analysis").uncheck()
        at.checkbox(key="rep_business").uncheck()
        at.run()
        button(at, "Prepare report").click()
        at.run()
        assert_ok(at)
        success = " ".join(s.value for s in at.success)
        assert "Numeric Summary" not in success and "Inventory" not in success

    def test_exports_cleared_when_dataset_changes(self):
        at = self._cleaned_app("students")
        button(at, "Prepare Excel file").click()
        at.run()
        assert at.session_state[state.EXPORTS_KEY]
        load_demo_via_ui(at, "retail")
        assert state.EXPORTS_KEY not in at.session_state
