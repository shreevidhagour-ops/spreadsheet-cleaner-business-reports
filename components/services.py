"""Application logic for the SmartSheet app, kept free of Streamlit.

Everything here calls the Phase 2 engine in ``src/``; nothing re-implements
loading, validation, cleaning, analysis or export.  Keeping this layer
separate from the pages makes it unit-testable without a browser.

Data safety
-----------
* Uploaded bytes are parsed in memory and never written to disk.
* The original DataFrame is never modified; cleaning always returns a copy.
* Excel formulas are read as their saved values; macros are never run.
* Messages shown to users name files, never server paths.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.data_analyzer import (
    AnalysisError,
    AnalysisResult,
    BusinessSummary,
    analyze_dataframe,
)
from src.data_cleaner import (
    CleaningConfig,
    CleaningResult,
    MissingValueRule,
    clean_dataframe,
)
from src.data_loader import DataLoadError, LoadedData, list_excel_sheets, load_file
from src.presets import available_presets, detect_preset, get_preset
from src.report_generator import ReportInfo, report_to_bytes
from src.schema import (
    DatasetSchema,
    DateRule,
    NumericRule,
    is_text_series,
    missing_mask,
    parse_dates,
    parse_numeric,
    whitespace_mask,
)
from src.validators import (
    ValidationSummary,
    detect_duplicate_rows,
    detect_invalid_categories,
    detect_invalid_dates,
    detect_invalid_numeric,
    detect_repeated_ids,
    inspect_column_types,
    validate_dataset,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = PROJECT_ROOT / "data" / "demo"
MAX_UPLOAD_MB = 50
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_UPLOAD_TYPES = ("csv", "xlsx")

GENERIC = "generic"
PRESET_LABELS = {"retail": "Retail sales", "students": "Student management",
                 "inventory": "Inventory management", GENERIC: "Generic dataset"}

DATE_FORMAT_CHOICES = {
    "%Y-%m-%d": "2025-01-31  (ISO, year-month-day)",
    "%Y-%m-%d %H:%M:%S": "2025-01-31 14:05:00  (ISO date and time)",
    "%d/%m/%Y": "31/01/2025  (day/month/year)",
    "%m/%d/%Y": "01/31/2025  (month/day/year)",
    "%d-%m-%Y": "31-01-2025  (day-month-year)",
    "%d.%m.%Y": "31.01.2025  (day.month.year)",
}
INVALID_ACTION_LABELS = {
    "set_missing": "Replace with an empty cell",
    "remove_row": "Remove the row",
    "flag": "Only flag it (keep the value)",
}
MISSING_STRATEGY_LABELS = {
    "keep": "Keep empty",
    "drop_row": "Remove the row",
    "fill_value": "Fill with a value",
    "fill_mean": "Fill with the mean",
    "fill_median": "Fill with the median",
    "fill_mode": "Fill with the most common value",
}
CAPITALIZATION_LABELS = {"title": "Title Case", "upper": "UPPER CASE",
                         "lower": "lower case", "sentence": "Sentence case"}


class ServiceError(ValueError):
    """A problem to show to the user as is."""


# --------------------------------------------------------------------------- #
# Datasets
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class DemoDataset:
    key: str
    title: str
    description: str
    filename: str
    preset_key: str

    @property
    def path(self) -> Path:
        return DEMO_DIR / self.filename


DEMO_DATASETS: dict[str, DemoDataset] = {
    "retail": DemoDataset(
        "retail", "Retail sales",
        "1,000 fictional orders from 2025 with duplicates, invalid dates, wrong totals "
        "and inconsistent category names.", "retail_sales.csv", "retail"),
    "students": DemoDataset(
        "students", "Student management",
        "300 fictional student records with repeated IDs, out-of-range attendance and "
        "inconsistent fee statuses.", "student_management.csv", "students"),
    "inventory": DemoDataset(
        "inventory", "Inventory management",
        "500 fictional products with negative stock, non-numeric prices and "
        "misspelled categories.", "inventory_management.csv", "inventory"),
}


@dataclass
class Dataset:
    """One loaded dataset and everything derived from it in this session."""

    name: str
    source: str                         # "upload" or "demo"
    file_type: str                      # "csv" or "excel"
    size_bytes: int
    original: pd.DataFrame
    detected_preset: str | None
    preset_key: str | None
    sheet_name: str | None = None
    sheet_names: list[str] = field(default_factory=list)
    encoding: str | None = None
    delimiter: str | None = None
    load_warnings: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    loaded_at: datetime = field(default_factory=datetime.now)
    options: "CleaningOptions | None" = None
    preview: CleaningResult | None = None
    preview_signature: str | None = None
    cleaning: CleaningResult | None = None
    applied_options: "CleaningOptions | None" = None
    cleaned_at: datetime | None = None
    _cache: dict = field(default_factory=dict, repr=False)

    @property
    def is_demo(self) -> bool:
        return self.source == "demo"

    @property
    def is_cleaned(self) -> bool:
        return self.cleaning is not None

    @property
    def working(self) -> pd.DataFrame:
        """Cleaned data if cleaning was applied, otherwise the original."""
        return self.cleaning.cleaned if self.cleaning is not None else self.original

    @property
    def preset_label(self) -> str:
        return PRESET_LABELS[self.preset_key or GENERIC]

    @property
    def rows(self) -> int:
        return int(len(self.original))

    @property
    def columns(self) -> int:
        return int(self.original.shape[1])

    def invalidate(self, *, cleaned_only: bool = False) -> None:
        """Forget cached results (after cleaning or a dataset-type change)."""
        if cleaned_only:
            self._cache = {k: v for k, v in self._cache.items() if "cleaned" not in k}
        else:
            self._cache = {}


def _dataset_from_loaded(loaded: LoadedData, source: str, size: int,
                         preset_override: str | None = None) -> Dataset:
    detected = detect_preset(loaded.df.columns)
    preset = preset_override if preset_override is not None else detected
    return Dataset(
        name=loaded.source_name, source=source, file_type=loaded.file_type, size_bytes=size,
        original=loaded.df, detected_preset=detected, preset_key=preset,
        sheet_name=loaded.sheet_name, sheet_names=list(loaded.sheet_names),
        encoding=loaded.encoding, delimiter=loaded.delimiter,
        load_warnings=list(loaded.warnings),
    )


def excel_sheet_names(data: bytes, filename: str) -> list[str]:
    """Sheet names of an uploaded workbook (raises ``DataLoadError``)."""
    return list_excel_sheets(data, filename=filename)


def load_uploaded_file(data: bytes, filename: str, sheet: str | int = 0) -> Dataset:
    """Parse an uploaded file in memory.  Raises ``DataLoadError`` with a
    message suitable for the user."""
    name = Path(filename).name
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in ALLOWED_UPLOAD_TYPES:
        raise DataLoadError(f"'{name}' is not a CSV or XLSX file. Upload a .csv or .xlsx file.")
    loaded = load_file(data, filename=name, sheet_name=sheet, max_size_bytes=MAX_UPLOAD_BYTES)
    return _dataset_from_loaded(loaded, "upload", len(data))


def load_demo_dataset(key: str) -> Dataset:
    """Load one of the bundled synthetic demo datasets."""
    demo = DEMO_DATASETS.get(key)
    if demo is None:
        raise ServiceError(f"Unknown demo dataset '{key}'.")
    if not demo.path.is_file():
        raise ServiceError(f"The {demo.title} demo dataset is not available in this installation.")
    data = demo.path.read_bytes()
    loaded = load_file(data, filename=demo.filename)
    return _dataset_from_loaded(loaded, "demo", len(data), preset_override=demo.preset_key)


def change_preset(ds: Dataset, preset_key: str | None) -> None:
    """Change the dataset type.  Cleaning results are discarded because they
    were produced with the previous type's rules."""
    if preset_key not in (None, *available_presets()):
        raise ServiceError(f"Unknown dataset type '{preset_key}'.")
    if preset_key == ds.preset_key:
        return
    ds.preset_key = preset_key
    ds.options = None
    ds.preview = ds.preview_signature = None
    ds.cleaning = ds.applied_options = ds.cleaned_at = None
    ds.invalidate()


def missing_preset_columns(ds: Dataset) -> list[str]:
    """Columns the chosen dataset type expects but the file lacks."""
    if not ds.preset_key:
        return []
    required = get_preset(ds.preset_key).schema.required_columns
    return [c for c in required if c not in ds.original.columns]


# --------------------------------------------------------------------------- #
# Validation and quality score
# --------------------------------------------------------------------------- #
def validation_for(ds: Dataset, which: str = "original") -> ValidationSummary:
    """Validation summary for the original or cleaned data (cached per session)."""
    if which not in ("original", "cleaned"):
        raise ValueError("which must be 'original' or 'cleaned'")
    if which == "cleaned" and not ds.is_cleaned:
        raise ServiceError("No cleaning has been applied yet.")
    key = f"validation:{which}:{ds.preset_key}"
    if key not in ds._cache:
        df = ds.original if which == "original" else ds.cleaning.cleaned
        ds._cache[key] = validate_dataset(df, schema_for(ds, which))
    return ds._cache[key]


def placeholder_values(ds: Dataset) -> dict[str, str]:
    """Text the user chose to fill empty cells with, per column (e.g. 'Unknown')."""
    opts = ds.applied_options
    if opts is None:
        return {}
    return {c: str(v) for c, (strategy, v) in opts.missing_rules.items()
            if strategy == "fill_value" and v is not None and str(v).strip()}


def schema_for(ds: Dataset, which: str) -> DatasetSchema | None:
    """The dataset type's schema.  For cleaned data, placeholder fill values
    the user chose are accepted as valid categories."""
    if not ds.preset_key:
        return None
    schema = get_preset(ds.preset_key).schema
    if which == "cleaned":
        placeholders = placeholder_values(ds)
        allowed = {c: (*v, placeholders[c]) if c in placeholders else tuple(v)
                   for c, v in schema.allowed_values.items()}
        schema = replace(schema, allowed_values=allowed)
    return schema


@dataclass
class QualityDimension:
    name: str
    score: float | None          # % of rows without this kind of problem; None = not checked
    affected: int                # rows with at least one problem of this kind
    total: int                   # rows checked
    description: str


@dataclass
class QualityScore:
    overall: float | None        # % of rows with no detected problem at all
    grade: str
    clean_rows: int
    total_rows: int
    dimensions: list[QualityDimension]
    notes: list[str] = field(default_factory=list)


def _positions_mask(n: int, positions) -> np.ndarray:
    mask = np.zeros(n, dtype=bool)
    mask[list(positions)] = True
    return mask


def row_issue_masks(df: pd.DataFrame, schema: DatasetSchema | None) -> dict[str, np.ndarray | None]:
    """For each quality dimension, which rows have at least one problem.

    Built from the validators' own detection functions, so the rows counted
    here are exactly the problems the Data Quality page lists.  A dimension is
    ``None`` when nothing in the schema lets it be checked.
    """
    schema = schema or DatasetSchema()
    n = len(df)
    masks: dict[str, np.ndarray | None] = {}

    missing = np.zeros(n, dtype=bool)
    for col in df.columns:
        missing |= missing_mask(df[col]).to_numpy()
    masks["Completeness"] = missing

    if schema.id_column and schema.id_column in df.columns:
        masks["Uniqueness"] = _positions_mask(n, detect_repeated_ids(df, schema.id_column).positions)
    else:
        masks["Uniqueness"] = _positions_mask(n, detect_duplicate_rows(df).positions)

    reports = [*detect_invalid_numeric(df, schema.numeric_columns).values(),
               *detect_invalid_dates(df, schema.date_columns).values()]
    categories = detect_invalid_categories(df, schema.allowed_values)
    reports += list(categories.values())
    rules_present = bool(reports)
    invalid = np.zeros(n, dtype=bool)
    for rep in reports:
        for problem, positions in rep.positions.items():
            if problem != "inconsistent_capitalization":
                invalid |= _positions_mask(n, positions)

    def numbers(col: str) -> pd.Series:
        rule = schema.numeric_columns.get(col, NumericRule())
        parsed = rule.parse(df[col])
        return parsed.where(~rule.range_violations(parsed))

    for calc in schema.calculated_columns:
        if all(c in df.columns for c in (calc.target, *calc.factors)):
            rules_present = True
            expected = calc.expected({c: numbers(c) for c in calc.factors})
            invalid |= calc.mismatches(parse_numeric(df[calc.target]), expected).to_numpy()
    for comp in schema.comparisons:
        if comp.left in df.columns and comp.right in df.columns:
            rules_present = True
            invalid |= comp.violations(numbers(comp.left), numbers(comp.right)).to_numpy()
    masks["Validity"] = invalid if rules_present else None

    text_cols = [c for c in df.columns if is_text_series(df[c])]
    if text_cols:
        padded = np.zeros(n, dtype=bool)
        for col in text_cols:
            padded |= whitespace_mask(df[col]).to_numpy()
        for rep in categories.values():
            padded |= _positions_mask(n, rep.positions.get("inconsistent_capitalization", []))
        masks["Consistency"] = padded
    else:
        masks["Consistency"] = None
    return masks


_DIMENSION_TEXT = {
    "Completeness": "Rows with no empty or blank cells.",
    "Uniqueness": "Rows that do not repeat an earlier row or ID.",
    "Validity": "Rows whose values pass every type, range, category and calculation rule.",
    "Consistency": "Rows without extra spaces or capitalisation that differs from the "
                   "standard spelling.",
}


def quality_score(df: pd.DataFrame, schema: DatasetSchema | None) -> QualityScore:
    """Data-quality score: the percentage of rows with no detected problem.

    Each dimension shows the percentage of rows free of that kind of problem.
    A row with several problems counts once in the overall score, so the
    overall score is never higher than the lowest dimension.
    """
    n = len(df)
    if n == 0 or df.shape[1] == 0:
        return QualityScore(None, "Not available", 0, 0, [],
                            ["The dataset has no data rows to score."])
    masks = row_issue_masks(df, schema)
    dims, any_issue, notes = [], np.zeros(n, dtype=bool), []
    for name, mask in masks.items():
        if mask is None:
            dims.append(QualityDimension(name, None, 0, 0, "Not checked: " + (
                "no column has a type, range or category rule." if name == "Validity"
                else "no text columns.")))
            continue
        affected = int(mask.sum())
        any_issue |= mask
        dims.append(QualityDimension(name, round(100 * (n - affected) / n, 1), affected, n,
                                     _DIMENSION_TEXT[name]))
    if masks["Validity"] is None:
        notes.append("Choose a dataset type with business rules to check values for validity.")
    clean = int(n - any_issue.sum())
    overall = round(100 * clean / n, 1)
    return QualityScore(overall, grade_for(overall), clean, n, dims, notes)


def quality_for(ds: "Dataset", which: str = "original") -> QualityScore:
    key = f"quality:{which}:{ds.preset_key}"
    if key not in ds._cache:
        if which == "cleaned" and not ds.is_cleaned:
            raise ServiceError("No cleaning has been applied yet.")
        df = ds.original if which == "original" else ds.cleaning.cleaned
        ds._cache[key] = quality_score(df, schema_for(ds, which))
    return ds._cache[key]


def grade_for(score: float | None) -> str:
    if score is None:
        return "Not available"
    if score >= 95:
        return "Excellent"
    if score >= 85:
        return "Good"
    if score >= 70:
        return "Fair"
    return "Needs attention"


def column_types_table(df: pd.DataFrame) -> pd.DataFrame:
    """Column, detected type, filled cells, distinct values and examples."""
    types = inspect_column_types(df)
    rows = [{
        "Column": info.column,
        "Detected type": info.inferred_type.capitalize(),
        "Filled cells": info.non_missing,
        "Empty cells": int(len(df) - info.non_missing),
        "Distinct values": info.unique_values,
        "Fits type": f"{info.confidence:.0%}" if info.inferred_type not in ("empty", "text") else "",
        "Examples": ", ".join(info.sample_values),
    } for info in types.values()]
    return pd.DataFrame(rows, columns=["Column", "Detected type", "Filled cells", "Empty cells",
                                       "Distinct values", "Fits type", "Examples"])


def invalid_values_table(summary: ValidationSummary) -> pd.DataFrame:
    """One row per (column, problem) with count and example values."""
    rows = []
    for col, counts in summary.invalid_values.items():
        for problem, n in counts.items():
            if n and problem != "inconsistent_capitalization":
                examples = summary.invalid_examples.get(col, {}).get(problem, [])
                rows.append({"Column": col, "Problem": problem_label(problem), "Count": int(n),
                             "Examples": ", ".join(examples[:5]), "problem_key": problem})
    return pd.DataFrame(rows, columns=["Column", "Problem", "Count", "Examples", "problem_key"])


_PROBLEM_LABELS = {
    "non_numeric": "Not a number", "non_positive": "Zero or negative", "negative": "Negative",
    "out_of_range": "Outside the allowed range", "not_integer": "Not a whole number",
    "invalid_date": "Not a valid date", "out_of_range_date": "Date outside the allowed range",
    "non_canonical": "Unexpected category", "mismatch": "Does not match its calculation",
    "inconsistent_capitalization": "Capitalisation differs",
}


def problem_label(key: str) -> str:
    return _PROBLEM_LABELS.get(key, key.replace("_", " ").capitalize())


# --------------------------------------------------------------------------- #
# Cleaning options
# --------------------------------------------------------------------------- #
@dataclass
class CleaningOptions:
    """Everything the user can choose on the cleaning page."""

    strip_whitespace: bool = True
    blank_as_missing: bool = True
    remove_duplicates: bool = True
    remove_repeated_ids: bool = False
    id_column: str | None = None
    use_preset_vocabulary: bool = False
    custom_mappings: dict[str, dict[str, str]] = field(default_factory=dict)
    capitalization: dict[str, str] = field(default_factory=dict)
    numeric_columns: list[str] = field(default_factory=list)
    date_columns: list[str] = field(default_factory=list)
    date_formats: list[str] = field(default_factory=lambda: ["%Y-%m-%d"])
    invalid_action: str = "set_missing"
    use_preset_rules: bool = False
    missing_rules: dict[str, tuple[str, Any]] = field(default_factory=dict)
    recalculate: bool = False
    preset_key: str | None = None

    def signature(self) -> str:
        """Stable text form, used to tell whether a preview is still current."""
        return json.dumps(asdict(self), sort_keys=True, default=str)

    def copy(self) -> "CleaningOptions":
        return deepcopy(self)


def default_options(ds: Dataset) -> CleaningOptions:
    """Recommended options: the preset's rules, or safe generic defaults."""
    df = ds.original
    cols = set(df.columns)
    if ds.preset_key:
        cfg = get_preset(ds.preset_key).cleaning
        return CleaningOptions(
            strip_whitespace=cfg.strip_whitespace, blank_as_missing=cfg.blank_as_missing,
            remove_duplicates=cfg.remove_duplicate_rows,
            remove_repeated_ids=cfg.remove_repeated_ids and cfg.id_column in cols,
            id_column=cfg.id_column if cfg.id_column in cols else None,
            use_preset_vocabulary=True,
            capitalization={c: m for c, m in cfg.capitalization.items() if c in cols},
            numeric_columns=[c for c in cfg.numeric_columns if c in cols],
            date_columns=[c for c in cfg.date_columns if c in cols],
            date_formats=list(next(iter(cfg.date_columns.values())).formats)
            if cfg.date_columns else ["%Y-%m-%d"],
            invalid_action=cfg.default_invalid_action,
            use_preset_rules=True,
            missing_rules={c: (r.strategy, r.value) for c, r in cfg.missing_values.items()
                           if c in cols},
            recalculate=bool(cfg.calculated_columns),
            preset_key=ds.preset_key,
        )
    # Generic data: convert only columns whose every value already fits the type,
    # so conversion changes types but never turns a value into a blank.
    types = inspect_column_types(df, date_formats=("%Y-%m-%d",))
    numeric = [c for c, t in types.items() if t.inferred_type in ("integer", "float")
               and t.confidence == 1.0]
    dates = [c for c, t in types.items() if t.inferred_type == "date" and t.confidence == 1.0]
    return CleaningOptions(numeric_columns=numeric, date_columns=dates)


def options_to_config(options: CleaningOptions, df: pd.DataFrame) -> CleaningConfig:
    """Translate UI options into an engine ``CleaningConfig``.

    Columns that are not in ``df`` are ignored, so a preset still works on a
    file that lacks some of its columns.
    """
    cols = set(df.columns)
    preset = get_preset(options.preset_key) if options.preset_key else None
    pcfg = preset.cleaning if preset else CleaningConfig()

    numeric: dict[str, NumericRule] = {}
    for c in options.numeric_columns:
        if c in cols:
            numeric[c] = pcfg.numeric_columns.get(c, NumericRule()) if options.use_preset_rules \
                else NumericRule()
    dates: dict[str, DateRule] = {}
    for c in options.date_columns:
        if c in cols and c not in numeric:
            preset_rule = pcfg.date_columns.get(c) if options.use_preset_rules else None
            dates[c] = preset_rule or DateRule(formats=tuple(options.date_formats or ["%Y-%m-%d"]))
    actions = {}
    for c in [*numeric, *dates]:
        if options.use_preset_rules and (c in pcfg.numeric_columns or c in pcfg.date_columns):
            actions[c] = pcfg.invalid_action(c)
        else:
            actions[c] = options.invalid_action

    mappings: dict[str, dict[str, str]] = {}
    canonical: dict[str, tuple[str, ...]] = {}
    if options.use_preset_vocabulary and preset:
        mappings = {c: dict(m) for c, m in pcfg.category_mappings.items() if c in cols}
        canonical = {c: tuple(v) for c, v in pcfg.canonical_values.items() if c in cols}
    for c, m in options.custom_mappings.items():
        clean = {str(k): str(v).strip() for k, v in m.items() if str(v).strip()}
        if c in cols and clean:
            mappings.setdefault(c, {}).update(clean)

    missing = {}
    for c, (strategy, value) in options.missing_rules.items():
        if c not in cols or strategy == "keep":
            continue
        if strategy == "fill_value":
            if value is None or str(value).strip() == "":
                raise ServiceError(f"Enter a fill value for '{c}', or choose another option.")
            value = _fill_value(value, c in numeric)
        missing[c] = MissingValueRule(strategy, value if strategy == "fill_value" else None)

    comparisons = tuple(r for r in pcfg.comparisons
                        if options.use_preset_rules and r.left in numeric and r.right in numeric)
    calculated = tuple(r for r in pcfg.calculated_columns
                       if options.recalculate and all(c in cols for c in (r.target, *r.factors)))
    return CleaningConfig(
        strip_whitespace=options.strip_whitespace,
        blank_as_missing=options.blank_as_missing,
        category_mappings=mappings,
        canonical_values=canonical,
        capitalization={c: m for c, m in options.capitalization.items() if c in cols},
        remove_duplicate_rows=options.remove_duplicates,
        id_column=options.id_column if options.id_column in cols else None,
        remove_repeated_ids=bool(options.remove_repeated_ids and options.id_column in cols),
        numeric_columns=numeric,
        date_columns=dates,
        invalid_actions=actions,
        default_invalid_action=options.invalid_action,
        comparisons=comparisons,
        missing_values=missing,
        calculated_columns=calculated,
    )


def _fill_value(value, numeric: bool):
    if not numeric:
        return str(value)
    try:
        number = float(str(value).strip())
    except ValueError:
        raise ServiceError(f"'{value}' is not a number, so it cannot fill a numeric column.") from None
    if math.isnan(number) or math.isinf(number):
        raise ServiceError("The fill value must be a finite number.")
    return int(number) if number.is_integer() else number


def run_cleaning(ds: Dataset, options: CleaningOptions) -> CleaningResult:
    """Clean a copy of the original data with the given options."""
    return clean_dataframe(ds.original, options_to_config(options, ds.original))


def apply_preview(ds: Dataset) -> None:
    """Commit the current preview as the dataset's cleaned version."""
    if ds.preview is None:
        raise ServiceError("Preview the cleaning first.")
    ds.cleaning = ds.preview
    ds.applied_options = ds.options.copy() if ds.options else None
    ds.cleaned_at = datetime.now()
    ds.invalidate(cleaned_only=True)


def reset_cleaning(ds: Dataset) -> None:
    """Discard cleaned data and previews; the original is untouched."""
    ds.cleaning = ds.applied_options = ds.cleaned_at = None
    ds.preview = ds.preview_signature = None
    ds.invalidate(cleaned_only=True)


def distinct_values(df: pd.DataFrame, column: str, limit: int = 60) -> pd.DataFrame:
    """Most common values of a column (for building a category mapping)."""
    s = df[column].dropna().astype(str)
    counts = s.value_counts().head(limit)
    return pd.DataFrame({"Current value": counts.index, "Rows": counts.to_numpy()})


def cleaning_steps_table(result: CleaningResult) -> pd.DataFrame:
    frame = result.steps_frame()
    return pd.DataFrame({
        "Step": frame["description"],
        "Rows before": frame["rows_before"],
        "Rows removed": frame["rows_removed"],
        "Cells changed": frame["cells_changed"],
        "Rows after": frame["rows_after"],
    })


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #
def typed_view(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """A copy with text columns that are clearly numbers or ISO dates converted,
    for analysis only.  Returns the copy and the converted column names."""
    out = df.copy()
    converted = []
    for col, info in inspect_column_types(df).items():
        if not is_text_series(df[col]):
            continue
        if info.inferred_type in ("integer", "float"):
            out[col] = parse_numeric(df[col])
            converted.append(col)
        elif info.inferred_type == "date":
            out[col] = parse_dates(df[col])
            converted.append(col)
    return out, converted


def analysis_for(ds: Dataset, which: str) -> tuple[AnalysisResult, pd.DataFrame, list[str]]:
    """Generic profile of the chosen data version (cached per session)."""
    key = f"analysis:{which}:{ds.preset_key}"
    if key not in ds._cache:
        df = ds.cleaning.cleaned if which == "cleaned" and ds.is_cleaned else ds.original
        typed, converted = typed_view(df)
        id_col = get_preset(ds.preset_key).schema.id_column if ds.preset_key else None
        id_col = id_col if id_col in typed.columns else None
        ds._cache[key] = (analyze_dataframe(typed, id_column=id_col), typed, converted)
    return ds._cache[key]


def business_summary_for(ds: Dataset, which: str) -> tuple[BusinessSummary | None, str | None]:
    """Domain summary when the dataset type supports one; else (None, reason)."""
    if not ds.preset_key:
        return None, "Business analysis is available for retail, student and inventory data."
    key = f"business:{which}:{ds.preset_key}"
    if key not in ds._cache:
        df = ds.cleaning.cleaned if which == "cleaned" and ds.is_cleaned else ds.original
        try:
            ds._cache[key] = (get_preset(ds.preset_key).summary(df), None)
        except AnalysisError as exc:
            ds._cache[key] = (None, str(exc))
    return ds._cache[key]


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def safe_stem(name: str) -> str:
    """File-name stem safe for downloads: letters, digits, dash and underscore."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem).strip("_")
    return stem[:60] or "dataset"


def cleaned_excel(ds: Dataset) -> tuple[bytes, ReportInfo, str]:
    """The working data as a single formatted sheet."""
    label = "Cleaned Data" if ds.is_cleaned else "Original Data"
    data, info = report_to_bytes(ds.working, data_sheet_name=label)
    suffix = "cleaned" if ds.is_cleaned else "original"
    return data, info, f"{safe_stem(ds.name)}_{suffix}.xlsx"


def full_report(ds: Dataset, *, include_quality: bool = True, include_analysis: bool = True,
                include_business: bool = True) -> tuple[bytes, ReportInfo, str]:
    """Formatted workbook with the chosen summary sheets."""
    which = "cleaned" if ds.is_cleaned else "original"
    kwargs: dict = {"title": f"SmartSheet report: {ds.name}",
                    "data_sheet_name": "Cleaned Data" if ds.is_cleaned else "Original Data"}
    if include_quality:
        kwargs["validation"] = validation_for(ds, "original")
        if ds.is_cleaned:
            kwargs["cleaning"] = ds.cleaning
    if include_analysis:
        kwargs["analysis"] = analysis_for(ds, which)[0]
    if include_business:
        summary, _ = business_summary_for(ds, which)
        if summary is not None:
            kwargs["business"] = summary
    data, info = report_to_bytes(ds.working, **kwargs)
    return data, info, f"{safe_stem(ds.name)}_report.xlsx"


def cleaned_csv(ds: Dataset) -> tuple[bytes, str]:
    """Working data as UTF-8 CSV (with BOM so Excel opens accents correctly)."""
    df = ds.working.copy()
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].dt.strftime("%Y-%m-%d")
    data = df.to_csv(index=False).encode("utf-8-sig")
    suffix = "cleaned" if ds.is_cleaned else "original"
    return data, f"{safe_stem(ds.name)}_{suffix}.csv"


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
def fmt_int(n) -> str:
    return "—" if n is None else f"{int(n):,}"


def fmt_num(x, decimals: int = 2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:,.{decimals}f}"


def fmt_pct(x, decimals: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:.{decimals}f}%"


def fmt_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB"):
        if n < 1024 or unit == "MB":
            return f"{n} bytes" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} MB"  # pragma: no cover
