"""Shared helpers for the Phase 2 engine tests."""

from __future__ import annotations

import json
from functools import lru_cache

import pandas as pd

import config as C
from conftest import SPEC_BY_NAME
from src.data_loader import load_file

PRESET_FOR = {
    "retail_sales": "retail",
    "retail_validation": "retail",
    "student_management": "students",
    "inventory_management": "inventory",
}
DATASETS = list(PRESET_FOR)


@lru_cache(maxsize=None)
def _loaded(name: str, ext: str):
    spec = SPEC_BY_NAME[name]
    path = spec.csv_path if ext == "csv" else spec.xlsx_path
    return load_file(path)


def loaded_df(name: str, ext: str = "csv") -> pd.DataFrame:
    """A fresh copy of a Phase 1 dataset as the engine loads it."""
    return _loaded(name, ext).df.copy()


@lru_cache(maxsize=None)
def _metadata(name: str) -> str:
    return SPEC_BY_NAME[name].metadata_path.read_text(encoding="utf-8")


def metadata(name: str) -> dict:
    return json.loads(_metadata(name))


def fixture_path(name: str):
    return C.FIXTURES_DIR / name


def snapshot(df: pd.DataFrame) -> pd.DataFrame:
    """Deep copy used to prove a function left its input unchanged."""
    return df.copy(deep=True)


def assert_unchanged(before: pd.DataFrame, after: pd.DataFrame) -> None:
    pd.testing.assert_frame_equal(before, after, check_exact=True)
    assert list(before.index) == list(after.index)
