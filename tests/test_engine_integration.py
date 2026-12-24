"""End to end: load -> validate -> clean -> analyse -> report, on every dataset."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from conftest import SPEC_BY_NAME
from engine_helpers import DATASETS, PRESET_FOR, metadata
from src.data_analyzer import analyze_dataframe
from src.data_cleaner import CleaningConfig, clean_dataframe
from src.data_loader import load_file
from src.presets import detect_preset, get_preset
from src.report_generator import verify_workbook, write_report
from src.validators import validate_dataset


@pytest.mark.parametrize("ext", ["csv", "xlsx"])
@pytest.mark.parametrize("name", DATASETS)
def test_full_pipeline(tmp_path, name, ext):
    spec = SPEC_BY_NAME[name]
    path = spec.csv_path if ext == "csv" else spec.xlsx_path
    original_bytes = path.read_bytes()

    loaded = load_file(path)
    key = detect_preset(loaded.df.columns)
    assert key == PRESET_FOR[name]
    preset = get_preset(key)
    raw = loaded.df
    raw_copy = raw.copy(deep=True)

    validation = validate_dataset(raw, preset.schema)
    cleaning = clean_dataframe(raw, preset.cleaning)
    analysis = analyze_dataframe(cleaning.cleaned, id_column=preset.schema.id_column)
    business = preset.summary(cleaning.cleaned)

    meta = metadata(name)
    assert validation.row_count == meta["original_row_count"]
    assert len(cleaning.cleaned) == meta["expected_row_count_after_cleaning"]
    assert business.metrics == meta["expected_summary_statistics"]
    assert analysis.duplicates["duplicate_rows"] == 0

    out = tmp_path / f"{name}_report.xlsx"
    info = write_report(out, cleaning.cleaned, validation=validation, cleaning=cleaning,
                        analysis=analysis, business=business, title=preset.title)
    dims = verify_workbook(out, info.sheets)
    assert dims["Cleaned Data"][0] == len(cleaning.cleaned) + 1

    # Reload the exported cleaned data through the loader: still the same table.
    reloaded = load_file(out, sheet_name="Cleaned Data")
    assert reloaded.row_count == len(cleaning.cleaned)
    assert list(reloaded.df.columns) == list(cleaning.cleaned.columns)

    pd.testing.assert_frame_equal(raw, raw_copy)          # loaded data untouched
    assert path.read_bytes() == original_bytes            # source file untouched


def test_cleaned_output_is_clean_by_its_own_validator():
    """Validating the cleaned retail data finds none of the original problems."""
    preset = get_preset("retail")
    cleaned = clean_dataframe(load_file(SPEC_BY_NAME["retail_sales"].csv_path).df,
                              preset.cleaning).cleaned
    text = cleaned.astype(str).where(cleaned.notna())
    text["Order_Date"] = cleaned["Order_Date"].dt.strftime("%Y-%m-%d")
    # Missing City / Payment_Method / Customer_ID are filled with "Unknown" by design.
    allowed = {col: (*values, "Unknown") for col, values in preset.schema.allowed_values.items()}
    after = validate_dataset(text, replace(preset.schema, allowed_values=allowed))
    assert after.duplicates.duplicate_rows == 0 and after.repeated_ids.repeated_rows == 0
    assert all(n == 0 for col in after.invalid_values.values() for n in col.values())
    assert after.formatting_issues == {}
    assert sum(after.missing_values_per_column.values()) == 0


def test_generic_upload_without_preset(tmp_path):
    """A file of unknown type gets only the conservative default cleaning."""
    data = b"Name,Score,Joined\n Ann ,10,2025-01-01\n Ann ,10,2025-01-01\nBo,-3,2025-13-01\n"
    loaded = load_file(data, filename="scores.csv")
    assert detect_preset(loaded.df.columns) is None
    result = clean_dataframe(loaded.df, CleaningConfig())
    assert result.cleaned["Name"].tolist() == ["Ann", "Bo"]
    assert result.cleaned["Score"].tolist() == ["10", "-3"]   # no rule: -3 is not judged
    info = write_report(tmp_path / "scores.xlsx", result.cleaned, cleaning=result,
                        analysis=analyze_dataframe(result.cleaned))
    assert verify_workbook(tmp_path / "scores.xlsx", info.sheets)
