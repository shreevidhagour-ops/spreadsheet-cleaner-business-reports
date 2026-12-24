"""Tests for the commercial redesign: product wording, plain-language
insights, the sample report, workflow progress and the redesigned pages.

Every number the new UI shows is checked against the existing engine
(validators, quality score, cleaner, business summaries, report writer).
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from components import brand, insights, product
from components import services as S
from components import state
from src.presets import get_preset

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")
TIMEOUT = 120
DEMOS = ["retail", "students", "inventory"]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def cleaned_demo(key: str) -> S.Dataset:
    ds = S.load_demo_dataset(key)
    ds.options = S.default_options(ds)
    ds.preview = S.run_cleaning(ds, ds.options)
    S.apply_preview(ds)
    return ds


def text_of(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [i.value for i in at.info] + [w.value for w in at.warning]
    parts += [s.value for s in at.success]
    return "\n".join(parts)


def assert_ok(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def go(at: AppTest, page: str) -> AppTest:
    at.switch_page(page)
    at.run()
    return at


def button(at: AppTest, label: str):
    matches = [b for b in at.button if b.label == label]
    assert matches, f"no button {label!r}; have {[b.label for b in at.button]}"
    return matches[0]


def app_with(ds: S.Dataset | None = None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    if ds is not None:
        at.session_state[state.DATASET_KEY] = ds
    at.run()
    return at


@pytest.fixture(scope="module")
def retail_upload() -> S.Dataset:
    data = (ROOT / "data" / "demo" / "retail_sales.csv").read_bytes()
    return S.load_uploaded_file(data, "retail_sales.csv")


# --------------------------------------------------------------------------- #
# Brand and contact configuration
# --------------------------------------------------------------------------- #
class TestContact:
    def test_nothing_configured_by_default(self):
        contact = brand.contact_from_env({})
        assert not contact.configured
        assert contact.mailto() is None

    def test_valid_values_are_read(self):
        contact = brand.contact_from_env({
            "SMARTSHEET_CONTACT_NAME": "Example Services",
            "SMARTSHEET_CONTACT_EMAIL": "hello@example.com",
            "SMARTSHEET_CONTACT_PHONE": "+1 (555) 010-0000",
            "SMARTSHEET_CONTACT_URL": "https://example.com/contact"})
        assert contact.configured
        assert contact.name == "Example Services"
        assert contact.mailto() == "mailto:hello@example.com?subject=SmartSheet%20service%20enquiry"
        assert contact.phone == "+1 (555) 010-0000"
        assert contact.url == "https://example.com/contact"

    @pytest.mark.parametrize("env", [
        {"SMARTSHEET_CONTACT_EMAIL": "not an email"},
        {"SMARTSHEET_CONTACT_EMAIL": "a@b.c<script>"},
        {"SMARTSHEET_CONTACT_URL": "javascript:alert(1)"},
        {"SMARTSHEET_CONTACT_URL": "ftp://example.com"},
        {"SMARTSHEET_CONTACT_PHONE": "call me maybe"},
    ])
    def test_malformed_values_are_ignored(self, env):
        assert not brand.contact_from_env(env).configured

    def test_product_wording(self):
        assert brand.TAGLINE == "From messy spreadsheets to business-ready reports."
        assert len(brand.HOME_STEPS) == 3
        text = " ".join(t + d for t, d in brand.BENEFITS + brand.SERVICES).lower()
        for claim in ("testimonial", "customers say", "trusted by", "% faster", "hours saved"):
            assert claim not in text


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("value, expected", [
    (3_900_900, "3.90M"), (299_555_166.12, "299.56M"), (1_500_000_000, "1.50B"),
    (442_000, "442.0K"), (4353.68, "4,353.68"), (0, "0.00"), (-2_500_000, "-2.50M"),
    (None, "—"), (float("nan"), "—"),
])
def test_fmt_compact(value, expected):
    assert insights.fmt_compact(value) == expected


# --------------------------------------------------------------------------- #
# Quality findings
# --------------------------------------------------------------------------- #
class TestFindings:
    @pytest.mark.parametrize("key", DEMOS)
    def test_counts_come_from_the_validators(self, key):
        ds = S.load_demo_dataset(key)
        summary = S.validation_for(ds)
        found = {f.key: f for f in insights.quality_findings(summary)}
        assert found["missing"].count == int(summary.missing_values["total_missing"].sum())
        assert found["duplicates"].count == summary.duplicates.duplicate_rows
        assert found["repeated_ids"].count == summary.repeated_ids.repeated_rows
        number_total = sum(int(v) for c in summary.invalid_values.values()
                           for k, v in c.items() if k in insights.NUMBER_PROBLEMS)
        assert found["invalid_numbers"].count == number_total
        for f in found.values():
            assert f.meaning and f.suggestion and f.detail

    def test_findings_are_sorted_by_impact(self):
        summary = S.validation_for(S.load_demo_dataset("retail"))
        order = [insights.SEVERITY_ORDER[f.severity] for f in insights.quality_findings(summary)]
        assert order == sorted(order)

    def test_conflicting_ids_are_high_impact(self):
        found = {f.key: f for f in insights.quality_findings(
            S.validation_for(S.load_demo_dataset("students")))}
        assert found["repeated_ids"].severity == "high"
        assert "10 with different details" in found["repeated_ids"].detail

    def test_ids_that_are_only_copies_are_low_impact(self):
        found = {f.key: f for f in insights.quality_findings(
            S.validation_for(S.load_demo_dataset("retail")))}
        assert found["repeated_ids"].severity == "low"
        assert "exact copy" in found["repeated_ids"].detail

    def test_cleaned_retail_has_no_findings(self):
        ds = cleaned_demo("retail")
        findings = insights.quality_findings(S.validation_for(ds, "cleaned"))
        assert findings == []
        assert "No problems" in insights.quality_verdict(100.0, findings)

    def test_verdicts(self):
        summary = S.validation_for(S.load_demo_dataset("retail"))
        findings = insights.quality_findings(summary)
        assert "Cleaning is recommended" in insights.quality_verdict(70.2, findings)
        assert insights.quality_verdict(None, []) == "There are no data rows to assess."
        low = [f for f in findings if f.severity == "low"]
        assert "good shape" in insights.quality_verdict(97.0, low)


# --------------------------------------------------------------------------- #
# Cleaning explanations and before/after
# --------------------------------------------------------------------------- #
class TestCleaningExplanations:
    @pytest.mark.parametrize("key", DEMOS)
    def test_operation_summary_adds_up(self, key):
        result = cleaned_demo(key).cleaning
        ops = insights.operation_summary(result)
        assert ops["Cells changed"].sum() == result.cells_changed
        assert ops["Rows removed"].sum() == result.rows_removed
        assert not ops["What SmartSheet did"].str.contains("_").any()  # plain language

    @pytest.mark.parametrize("key", DEMOS)
    def test_every_removed_row_has_a_reason(self, key):
        result = cleaned_demo(key).cleaning
        reasons = insights.removal_reasons(result)
        assert reasons["Rows removed"].sum() == result.rows_removed == len(result.removed_rows)
        assert reasons["What it means"].str.len().min() > 20

    def test_nothing_removed(self):
        ds = S.load_demo_dataset("retail")
        opts = S.default_options(ds)
        opts.remove_duplicates = False
        opts.use_preset_rules = False
        opts.missing_rules = {}
        opts.numeric_columns, opts.date_columns = [], []
        result = S.run_cleaning(ds, opts)
        assert result.rows_removed == 0
        assert insights.removal_reasons(result).empty

    @pytest.mark.parametrize("key", DEMOS)
    def test_preview_check_matches_the_applied_result(self, key):
        ds = S.load_demo_dataset(key)
        original = ds.original.copy(deep=True)
        ds.options = S.default_options(ds)
        ds.preview = S.run_cleaning(ds, ds.options)
        snap = product.preview_check(ds, ds.preview, ds.options)
        assert not ds.is_cleaned                      # checking a preview applies nothing
        S.apply_preview(ds)
        assert snap.score == S.quality_for(ds, "cleaned").overall
        assert snap.rows == len(ds.cleaning.cleaned)
        pd.testing.assert_frame_equal(ds.original, original)

    def test_comparison_table(self):
        ds = cleaned_demo("retail")
        before = product.original_snapshot(ds)
        after = insights.snapshot(S.validation_for(ds, "cleaned"), S.quality_for(ds, "cleaned").overall)
        table = insights.comparison_table(before, after).set_index("Measure")
        assert table.loc["Rows"].tolist() == ["1,000", "896", "-104"]
        assert table.loc["Duplicate rows", "After cleaning"] == "0"
        assert table.loc["Data-quality score (out of 100)"].tolist() == ["70.2", "100.0", "+29.8"]

    def test_comparison_without_ids(self):
        snap = insights.Snapshot(10, 0, 0, None, 0, None)
        table = insights.comparison_table(snap, snap).set_index("Measure")
        assert table.loc["Rows reusing an ID"].tolist() == ["—", "—", "—"]
        assert table.loc["Rows", "Change"] == "No change"


# --------------------------------------------------------------------------- #
# Business takeaways
# --------------------------------------------------------------------------- #
class TestTakeaways:
    def _lines(self, key):
        ds = cleaned_demo(key)
        summary, _ = S.business_summary_for(ds, "cleaned")
        return insights.business_takeaways(key, summary), summary

    def test_retail(self):
        lines, summary = self._lines("retail")
        assert lines[0].startswith("Electronics is the largest category, with 43.8% of revenue")
        assert any("2025-07" in line for line in lines)
        assert any(summary.metrics["top_product_by_quantity"] in line for line in lines)

    def test_students(self):
        lines, summary = self._lines("students")
        assert lines[0] == f"{summary.metrics['low_attendance_count_below_75']} students attend " \
                           "less than 75% of classes."
        assert any("3,845,000.00 in fees is still outstanding" in line for line in lines)

    def test_inventory_skips_placeholder_labels(self):
        lines, _ = self._lines("inventory")
        assert lines[0].startswith("54 products at or below the reorder level")
        assert not any(line.startswith("Unknown") for line in lines)
        assert any(line.startswith("Furniture holds the most stock value") for line in lines)

    def test_no_summary_no_takeaways(self):
        assert insights.business_takeaways(None, None) == []
        assert insights.business_takeaways("retail", None) == []


# --------------------------------------------------------------------------- #
# Workflow progress
# --------------------------------------------------------------------------- #
class TestWorkflow:
    def test_steps(self):
        assert [s.key for s in insights.WORKFLOW] == ["upload", "review", "preview", "apply",
                                                      "insights", "report"]
        assert insights.completed_steps(has_dataset=False, visited={"review"}, has_preview=True,
                                        is_cleaned=True) == set()
        done = insights.completed_steps(has_dataset=True, visited=set(), has_preview=False,
                                        is_cleaned=False)
        assert done == {"upload"} and insights.next_step(done).key == "review"
        done = insights.completed_steps(has_dataset=True, visited={"review", "insights"},
                                        has_preview=True, is_cleaned=False)
        assert done == {"upload", "review", "preview", "insights"}
        assert insights.next_step(done).key == "apply"
        everything = {s.key for s in insights.WORKFLOW}
        assert insights.next_step(everything).key == "report"


# --------------------------------------------------------------------------- #
# Sample report
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def sample():
    return product.sample_report("retail")


class TestSampleReport:
    def test_numbers_match_the_engine(self, sample):
        assert (sample.rows_before, sample.rows_after, sample.rows_removed) == (1000, 896, 104)
        assert (sample.score_before, sample.score_after) == (70.2, 100.0)
        assert sample.headline["Total revenue"] == "3.90M"
        assert sample.headline["Orders"] == "896"

    def test_the_workbook_is_real(self, sample):
        wb = load_workbook(io.BytesIO(sample.data), read_only=True)
        assert wb.sheetnames == list(sample.sheets)
        assert len(sample.sheets) == 13
        assert sample.sheets["Cleaned Data"] == (897, 10)       # header + 896 rows
        assert sample.filename == "SmartSheet_sample_retail_report.xlsx"


# --------------------------------------------------------------------------- #
# Redesigned pages (AppTest)
# --------------------------------------------------------------------------- #
class TestLandingPage:
    def test_landing_without_data(self, monkeypatch):
        for var in ("SMARTSHEET_CONTACT_EMAIL", "SMARTSHEET_CONTACT_PHONE", "SMARTSHEET_CONTACT_URL"):
            monkeypatch.delenv(var, raising=False)
        at = app_with()
        assert_ok(at)
        page = text_of(at)
        assert "business-ready reports" in page
        assert "How it works" in page and "Why SmartSheet" in page
        assert "Supported files" in page and "What you receive" in page
        assert "Contact details for enquiries have not been added yet." in page
        assert {"Upload a spreadsheet", "Try a demo dataset"} <= {b.label for b in at.button}
        assert state.DATASET_KEY not in at.session_state      # nothing loaded automatically

    def test_upload_button_opens_upload_page(self):
        at = app_with()
        button(at, "Upload a spreadsheet").click()
        at.run()
        assert_ok(at)
        assert "Upload your spreadsheet" in text_of(at)

    def test_configured_contact_is_shown(self, monkeypatch):
        monkeypatch.setenv("SMARTSHEET_CONTACT_EMAIL", "hello@example.com")
        monkeypatch.setenv("SMARTSHEET_CONTACT_NAME", "Example Services")
        at = app_with()
        assert_ok(at)
        page = text_of(at)
        assert "hello@example.com" in page and "Example Services" in page
        assert "have not been added yet" not in page

    def test_workspace_with_data(self, retail_upload):
        at = app_with(retail_upload)
        assert_ok(at)
        page = text_of(at)
        assert "Your workspace" in page and "Next step: Review issues" in page
        button(at, "Continue").click()
        at.run()
        assert_ok(at)
        assert "Review issues" in text_of(at)


    def test_workspace_shows_cleaned_figures(self):
        ds = cleaned_demo("retail")
        at = app_with(ds)
        assert_ok(at)
        page = text_of(at)
        assert "896 after cleaning" in page
        assert f"was {S.fmt_pct(S.quality_for(ds).overall)}" in page
        assert S.fmt_pct(S.quality_for(ds, "cleaned").overall) in page


class TestRedesignedPages:
    def test_review_issues_explains_findings(self, retail_upload):
        at = go(app_with(retail_upload), "views/quality.py")
        assert_ok(at)
        page = text_of(at)
        assert "Why it matters" in page and "What to do" in page
        assert "Duplicate rows" in page and "Cleaning is recommended" in page

    def test_cleaning_preview_shows_before_and_after(self):
        at = go(app_with(S.load_demo_dataset("students")), "views/cleaning.py")
        button(at, "Preview cleaning").click()
        at.run()
        assert_ok(at)
        ds = at.session_state[state.DATASET_KEY]
        assert not ds.is_cleaned
        page = text_of(at)
        assert f"{ds.preview.rows_removed} rows would be removed" in page
        assert "Why rows are removed" in page
        tables = [d.value for d in at.dataframe]
        comparison = next(t for t in tables if "Measure" in t.columns)
        assert comparison.set_index("Measure").loc["Rows", "After cleaning"] == "242"

    def test_insights_show_takeaways(self):
        at = go(app_with(cleaned_demo("inventory")), "views/analysis.py")
        assert_ok(at)
        page = text_of(at)
        assert "Key takeaways" in page and "54 products at or below the reorder level" in page

    def test_report_lists_workbook_contents(self):
        at = go(app_with(cleaned_demo("retail")), "views/reports.py")
        button(at, "Prepare report").click()
        at.run()
        assert_ok(at)
        (data, info, name), = at.session_state[state.EXPORTS_KEY].values()
        contents = next(d.value for d in at.dataframe if "Sheet" in d.value.columns)
        assert contents["Sheet"].tolist() == info.sheets
        assert contents["Rows"].tolist() == [info.rows_written[s] for s in info.sheets]


class TestWorkflowProgress:
    def test_upload_to_export_through_the_pages(self, retail_upload):
        """The whole customer workflow, page by page, with progress tracked."""
        ds = S.load_uploaded_file((ROOT / "data/demo/retail_sales.csv").read_bytes(),
                                  "retail_sales.csv")
        original = ds.original.copy(deep=True)
        at = app_with(ds)
        assert ui_done(at) == {"upload"}

        go(at, "views/quality.py")
        assert "review" in ui_done(at)

        go(at, "views/cleaning.py")
        button(at, "Preview cleaning").click()
        at.run()
        button(at, "Apply cleaning").click()
        at.run()
        assert_ok(at)
        assert {"preview", "apply"} <= ui_done(at)

        go(at, "views/analysis.py")
        go(at, "views/reports.py")
        assert "report" not in ui_done(at)                # visiting is not downloading
        button(at, "Prepare report").click()
        at.run()
        assert_ok(at)
        assert ui_done(at) == {s.key for s in insights.WORKFLOW}

        (data, info, name), = at.session_state[state.EXPORTS_KEY].values()
        wb = load_workbook(io.BytesIO(data), read_only=True)
        assert name == "retail_sales_report.xlsx" and wb.sheetnames == info.sheets
        assert info.rows_written["Cleaned Data"] == 896
        pd.testing.assert_frame_equal(ds.original, original)    # original untouched

        go(at, "views/dashboard.py")
        assert_ok(at)
        assert "All steps are done" in text_of(at)
        assert "All 6 steps done" in "\n".join(m.value for m in at.sidebar.markdown)

    def test_progress_resets_for_a_new_dataset(self):
        at = go(app_with(S.load_demo_dataset("students")), "views/quality.py")
        assert "review" in ui_done(at)
        go(at, "views/upload.py")
        at.session_state["ss_upload_tab"] = "demo"
        at.run()
        next(b for b in at.button if b.key == "demo_retail").click()
        at.run()
        assert_ok(at)
        assert ui_done(at) == {"upload"}


def ui_done(at: AppTest) -> set[str]:
    ds = at.session_state[state.DATASET_KEY]
    progress = at.session_state[state.PROGRESS_KEY] if state.PROGRESS_KEY in at.session_state else None
    visited = set(progress["steps"]) if progress and progress.get("id") == ds.id else set()
    return insights.completed_steps(has_dataset=True, visited=visited,
                                    has_preview=ds.preview is not None, is_cleaned=ds.is_cleaned)
