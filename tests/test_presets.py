"""Dataset presets (src/presets.py) stay in sync with the Phase 1 vocabularies."""

from __future__ import annotations

import pytest

import schemas as Sch
from engine_helpers import DATASETS, PRESET_FOR, loaded_df
from src import presets as P
from src.data_loader import load_file
from engine_helpers import fixture_path


def _mapping_from_variants(variants: dict[str, list[str]]) -> dict[str, str]:
    return {alt: canonical for canonical, alts in variants.items() for alt in alts}


def test_vocabularies_match_phase1_generator():
    assert list(P.RETAIL_COLUMNS) == Sch.RETAIL_COLUMNS
    assert list(P.RETAIL_CATEGORIES) == Sch.RETAIL_CATEGORIES
    assert list(P.RETAIL_PRODUCTS) == Sch.RETAIL_PRODUCTS
    assert P.RETAIL_CATEGORY_MAPPING == _mapping_from_variants(Sch.RETAIL_CATEGORY_VARIANTS)
    assert list(P.PAYMENT_METHODS) == Sch.PAYMENT_METHODS
    assert list(P.CITIES) == Sch.CITIES
    assert list(P.STUDENT_COLUMNS) == Sch.STUDENT_COLUMNS
    assert list(P.CLASSES) == Sch.CLASSES
    assert list(P.SUBJECTS) == Sch.SUBJECTS
    assert list(P.FEE_STATUSES) == Sch.FEE_STATUSES
    assert P.FEE_STATUS_MAPPING == _mapping_from_variants(Sch.FEE_STATUS_VARIANTS)
    assert list(P.INVENTORY_COLUMNS) == Sch.INVENTORY_COLUMNS
    assert list(P.INVENTORY_CATEGORIES) == Sch.INVENTORY_CATEGORIES
    assert list(P.INVENTORY_PRODUCT_NAMES) == Sch.INVENTORY_PRODUCT_NAMES
    assert P.INVENTORY_CATEGORY_MAPPING == _mapping_from_variants(Sch.INVENTORY_CATEGORY_VARIANTS)
    assert list(P.SUPPLIERS) == Sch.SUPPLIERS
    assert P.UNKNOWN == Sch.UNKNOWN


def test_get_preset():
    assert P.available_presets() == ["retail", "students", "inventory"]
    for key in P.available_presets():
        preset = P.get_preset(key)
        assert preset.key == key and preset.title and preset.description
        assert preset.schema.required_columns and preset.schema.id_column
    with pytest.raises(KeyError, match="choose from retail, students, inventory"):
        P.get_preset("payroll")


def test_presets_are_independent_copies():
    a, b = P.get_preset("retail"), P.get_preset("retail")
    a.cleaning.numeric_columns.pop("Quantity")
    assert "Quantity" in b.cleaning.numeric_columns


def test_dataset_specific_rules():
    """Zero is invalid for retail quantities but valid for inventory stock."""
    retail = P.get_preset("retail").schema.numeric_columns["Quantity"]
    stock = P.get_preset("inventory").schema.numeric_columns["Stock_Quantity"]
    assert retail.violation_label == "non_positive" and stock.violation_label == "negative"
    assert P.get_preset("students").schema.numeric_columns["Attendance_Percentage"].max_value == 100


@pytest.mark.parametrize("name", DATASETS)
def test_detect_preset_on_phase1_data(name):
    assert P.detect_preset(loaded_df(name).columns) == PRESET_FOR[name]


def test_detect_preset_tolerates_missing_and_padded_columns():
    df = load_file(fixture_path("missing_required_columns.csv")).df
    assert P.detect_preset(df.columns) is None             # 7 of 10 columns: below 75%
    padded = [f" {c} " for c in P.RETAIL_COLUMNS[:8]]
    assert P.detect_preset(padded) == "retail"
    assert P.detect_preset(["a", "b"]) is None
    assert P.detect_preset([]) is None
