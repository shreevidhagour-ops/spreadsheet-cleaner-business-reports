"""Formatted Excel exports: cleaned data plus data-quality and analysis sheets.

Workbook layout (sheets appear only when their input is given)

==================  ====================================================
Cleaned Data        the cleaned table
Data Quality        headline numbers, issues found, cleaning steps
Removed Rows        rows the cleaner removed, with the step that removed them
Invalid Values      each invalid cell found, with the action taken
Statistics          numeric statistics / missing values / date ranges
<analysis tables>   one sheet per business table (e.g. revenue by category)
==================  ====================================================

Formatting: bold, filled, frozen header row with filters; column widths
sized to content; ``#,##0`` for whole numbers, ``#,##0.00`` for decimals and
``yyyy-mm-dd`` for dates.

Safety: text that starts with ``=`` is stored as text, never as a formula,
so a cell like ``=HYPERLINK(...)`` from an uploaded file cannot execute in
Excel.  Characters Excel cannot store (control characters) are removed and
counted in ``ReportInfo.warnings``.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .schema import to_python

EXCEL_MAX_ROWS = 1_048_576
EXCEL_MAX_COLUMNS = 16_384
EXCEL_MAX_CELL_CHARS = 32_767
MAX_COLUMN_WIDTH = 60
MIN_COLUMN_WIDTH = 8

INT_FORMAT = "#,##0"
FLOAT_FORMAT = "#,##0.00"
DATE_FORMAT = "yyyy-mm-dd"
DATETIME_FORMAT = "yyyy-mm-dd hh:mm:ss"

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="305496")
_TITLE_FONT = Font(bold=True, size=14)
_SECTION_FONT = Font(bold=True, size=12, color="305496")
_KEY_FONT = Font(bold=True)
_THIN = Side(style="thin", color="BFBFBF")
_HEADER_BORDER = Border(bottom=_THIN)
_INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


class ReportError(ValueError):
    """The report cannot be written (too large, bad destination, ...)."""


@dataclass
class ReportInfo:
    """What was written."""

    sheets: list[str]
    rows_written: dict[str, int]
    path: Path | None = None
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def build_workbook(
    cleaned: pd.DataFrame,
    *,
    title: str = "SmartSheet Report",
    validation=None,
    cleaning=None,
    analysis=None,
    business=None,
    extra_tables: Mapping[str, pd.DataFrame] | None = None,
    data_sheet_name: str = "Cleaned Data",
) -> tuple[Workbook, ReportInfo]:
    """Build a formatted workbook in memory.

    Parameters
    ----------
    cleaned:
        The data for the first sheet.
    validation:
        A ``validators.ValidationSummary`` (the *before cleaning* check).
    cleaning:
        A ``data_cleaner.CleaningResult``.
    analysis:
        A ``data_analyzer.AnalysisResult``.
    business:
        A ``data_analyzer.BusinessSummary``.
    extra_tables:
        Any other ``{sheet name: DataFrame}`` to include.
    """
    _check_size(cleaned, data_sheet_name)
    wb = Workbook()
    wb.remove(wb.active)
    info = ReportInfo(sheets=[], rows_written={})
    names: set[str] = set()

    def add_table(name: str, df: pd.DataFrame) -> None:
        _check_size(df, name)
        sheet_name = _sheet_name(name, names)
        ws = wb.create_sheet(sheet_name)
        _write_table(ws, df, info)
        info.sheets.append(sheet_name)
        info.rows_written[sheet_name] = int(len(df))

    add_table(data_sheet_name, cleaned)

    if validation is not None or cleaning is not None or business is not None:
        name = _sheet_name("Data Quality", names)
        ws = wb.create_sheet(name)
        _write_quality_sheet(ws, title, validation, cleaning, business, info)
        info.sheets.append(name)
        info.rows_written[name] = ws.max_row

    if cleaning is not None:
        if len(cleaning.removed_rows):
            add_table("Removed Rows", cleaning.removed_rows)
        if len(cleaning.invalid_values):
            add_table("Invalid Values", cleaning.invalid_values)

    if analysis is not None:
        if len(analysis.numeric_statistics):
            add_table("Numeric Statistics", analysis.numeric_statistics)
        add_table("Missing Values", analysis.missing_values)
        if len(analysis.date_ranges):
            add_table("Date Ranges", analysis.date_ranges)
        if analysis.categorical:
            add_table("Categories", _stack_categories(analysis.categorical))

    if business is not None:
        for tname, table in business.tables.items():
            add_table(_pretty(tname), table)

    for tname, table in (extra_tables or {}).items():
        add_table(tname, table)

    return wb, info


def write_report(
    destination: str | Path,
    cleaned: pd.DataFrame,
    *,
    overwrite: bool = False,
    **kwargs,
) -> ReportInfo:
    """Write the workbook to ``destination`` (.xlsx), then reopen it to verify.

    An existing file is never replaced unless ``overwrite=True``.
    """
    path = Path(destination)
    if path.suffix.lower() != ".xlsx":
        raise ReportError(f"Reports are saved as .xlsx; got '{path.name}'.")
    if path.exists() and not overwrite:
        raise ReportError(f"'{path}' already exists. Choose another name or allow overwriting.")
    if not path.parent.exists():
        raise ReportError(f"The folder '{path.parent}' does not exist.")
    wb, info = build_workbook(cleaned, **kwargs)
    try:
        wb.save(path)
    except PermissionError:
        raise ReportError(
            f"'{path.name}' could not be saved. If it is open in Excel, close it and "
            "try again.") from None
    info.path = path
    verify_workbook(path, expected_sheets=info.sheets)
    return info


def report_to_bytes(cleaned: pd.DataFrame, **kwargs) -> tuple[bytes, ReportInfo]:
    """Build the workbook and return its bytes (e.g. for a download button)."""
    wb, info = build_workbook(cleaned, **kwargs)
    buffer = io.BytesIO()
    wb.save(buffer)
    data = buffer.getvalue()
    verify_workbook(io.BytesIO(data), expected_sheets=info.sheets)
    return data, info


def export_cleaned_data(df: pd.DataFrame, destination: str | Path, *,
                        sheet_name: str = "Cleaned Data", overwrite: bool = False) -> ReportInfo:
    """Write just the cleaned data, formatted, to one sheet."""
    return write_report(destination, df, data_sheet_name=sheet_name, overwrite=overwrite)


def verify_workbook(source, expected_sheets: Sequence[str] | None = None) -> dict[str, tuple[int, int]]:
    """Reopen a workbook and return ``{sheet: (rows, columns)}``.

    Raises ``ReportError`` if it cannot be opened or a sheet is missing.
    """
    try:
        wb = load_workbook(source, read_only=True)
    except Exception as exc:  # any failure here means the file is unusable
        raise ReportError(f"The workbook could not be reopened: {exc}") from exc
    try:
        dims = {ws.title: (ws.max_row or 0, ws.max_column or 0) for ws in wb.worksheets}
    finally:
        wb.close()
    if expected_sheets is not None:
        missing = [s for s in expected_sheets if s not in dims]
        if missing:
            raise ReportError(f"The saved workbook is missing sheet(s): {', '.join(missing)}.")
    return dims


# --------------------------------------------------------------------------- #
# Sheet writers
# --------------------------------------------------------------------------- #
def _write_table(ws: Worksheet, df: pd.DataFrame, info: ReportInfo, start_row: int = 1) -> None:
    columns = [str(c) for c in df.columns]
    widths = [len(c) for c in columns]
    for j, name in enumerate(columns, start=1):
        cell = ws.cell(row=start_row, column=j, value=_safe_text(name, info, ws.title))
        cell.data_type = "s"
        cell.font, cell.fill, cell.border = _HEADER_FONT, _HEADER_FILL, _HEADER_BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=False)

    formats = [_column_format(df[c]) for c in df.columns]
    for i, row in enumerate(df.itertuples(index=False, name=None), start=start_row + 1):
        for j, raw in enumerate(row, start=1):
            value = _excel_value(raw, info, ws.title)
            cell = ws.cell(row=i, column=j, value=value)
            if isinstance(value, str):
                cell.data_type = "s"          # never a formula
            elif value is not None and formats[j - 1]:
                cell.number_format = formats[j - 1]
            if value is not None:
                widths[j - 1] = max(widths[j - 1], _display_len(value, formats[j - 1]))

    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = max(MIN_COLUMN_WIDTH,
                                                               min(MAX_COLUMN_WIDTH, w + 2))
    if columns:
        ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
        last = get_column_letter(len(columns))
        ws.auto_filter.ref = f"A{start_row}:{last}{start_row + max(len(df), 1)}"


def _write_quality_sheet(ws, title, validation, cleaning, business, info) -> None:
    row = 1
    ws.cell(row=row, column=1, value=_safe_text(title, info, ws.title)).font = _TITLE_FONT
    row += 1
    ws.cell(row=row, column=1, value=f"Generated {datetime.now():%Y-%m-%d %H:%M}")
    row += 2

    def section(name: str) -> None:
        nonlocal row
        ws.cell(row=row, column=1, value=name).font = _SECTION_FONT
        row += 1

    def key_values(pairs: Mapping) -> None:
        nonlocal row
        for k, v in pairs.items():
            ws.cell(row=row, column=1, value=_pretty(str(k))).font = _KEY_FONT
            value = _excel_value(_flatten(v), info, ws.title)
            cell = ws.cell(row=row, column=2, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            elif isinstance(value, float):
                cell.number_format = FLOAT_FORMAT
            elif isinstance(value, int):
                cell.number_format = INT_FORMAT
            row += 1
        row += 1

    def table(df: pd.DataFrame) -> None:
        nonlocal row
        _write_table(ws, df, info, start_row=row)
        row += len(df) + 2

    if cleaning is not None:
        section("Cleaning summary")
        key_values(cleaning.summary())
    if validation is not None:
        section("Data quality before cleaning")
        key_values(validation.overview())
    if business is not None and business.metrics:
        section(f"{_pretty(business.domain)} summary")
        key_values(business.metrics)
        if business.notes:
            key_values({f"Note {i}": n for i, n in enumerate(business.notes, 1)})
    if validation is not None and validation.issues:
        section("Issues found")
        table(validation.issues_frame())
    if cleaning is not None and cleaning.steps:
        section("Cleaning steps")
        table(cleaning.steps_frame())
    if cleaning is not None and cleaning.warnings:
        section("Cleaning warnings")
        table(pd.DataFrame({"warning": cleaning.warnings}))

    # A filter on a sheet with several tables is confusing; keep only freeze panes off.
    ws.auto_filter.ref = None
    ws.freeze_panes = None
    ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width or 0, 34)
    ws.column_dimensions["B"].width = max(ws.column_dimensions["B"].width or 0, 22)


def _stack_categories(dists: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    parts = [d.assign(column=name)[["column", "value", "count", "percentage"]]
             for name, d in dists.items()]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(
        columns=["column", "value", "count", "percentage"])


# --------------------------------------------------------------------------- #
# Value conversion and formatting
# --------------------------------------------------------------------------- #
def _excel_value(raw, info: ReportInfo, sheet: str):
    v = to_python(raw)
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, (int, date, datetime)):
        if isinstance(v, datetime) and v.tzinfo is not None:
            return v.replace(tzinfo=None)
        return v
    if isinstance(v, (pd.Timedelta, np.timedelta64)):
        return str(v)
    if not isinstance(v, str):
        v = str(v)
    return _safe_text(v, info, sheet)


def _safe_text(text: str, info: ReportInfo, sheet: str) -> str:
    cleaned = ILLEGAL_CHARACTERS_RE.sub("", text)
    if cleaned != text:
        info.warnings.append(f"Removed characters Excel cannot store from a cell on '{sheet}'.")
    if len(cleaned) > EXCEL_MAX_CELL_CHARS:
        info.warnings.append(f"Shortened a cell on '{sheet}' to Excel's "
                             f"{EXCEL_MAX_CELL_CHARS:,}-character limit.")
        cleaned = cleaned[:EXCEL_MAX_CELL_CHARS]
    return cleaned


def _flatten(v):
    if isinstance(v, dict):
        return ", ".join(f"{k}: {_fmt_scalar(x)}" for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return ", ".join(map(str, v))
    return v


def _fmt_scalar(x) -> str:
    if isinstance(x, float):
        return f"{x:,.2f}"
    if isinstance(x, int) and not isinstance(x, bool):
        return f"{x:,}"
    return str(x)


def _column_format(s: pd.Series) -> str | None:
    if pd.api.types.is_bool_dtype(s):
        return None
    if pd.api.types.is_integer_dtype(s):
        return INT_FORMAT
    if pd.api.types.is_float_dtype(s):
        known = s.dropna()
        if len(known) and bool((known == known.round()).all()) and known.abs().max() < 1e15:
            return INT_FORMAT if _looks_like_count(s.name) else FLOAT_FORMAT
        return FLOAT_FORMAT
    if pd.api.types.is_datetime64_any_dtype(s):
        known = s.dropna()
        has_time = len(known) and bool((known != known.dt.normalize()).any())
        return DATETIME_FORMAT if has_time else DATE_FORMAT
    if pd.api.types.is_object_dtype(s):
        sample = s.dropna()
        if len(sample) and all(isinstance(v, (date, datetime)) for v in sample.head(50)):
            return DATE_FORMAT
        if len(sample) and all(isinstance(v, (int, np.integer)) and not isinstance(v, bool)
                               for v in sample.head(50)):
            return INT_FORMAT
        if len(sample) and all(isinstance(v, (int, float, np.integer, np.floating))
                               and not isinstance(v, bool) for v in sample.head(50)):
            return FLOAT_FORMAT
    return None


_COUNT_WORDS = ("count", "rows", "orders", "students", "products", "units", "quantity",
                "stock", "level", "valid", "missing", "zeros", "negatives", "days")


def _looks_like_count(name) -> bool:
    n = str(name).lower()
    return any(w in n for w in _COUNT_WORDS)


def _display_len(value, fmt: str | None) -> int:
    if isinstance(value, datetime):
        return 19 if fmt == DATETIME_FORMAT else 10
    if isinstance(value, date):
        return 10
    if isinstance(value, float):
        return len(f"{value:,.2f}") if fmt != INT_FORMAT else len(f"{value:,.0f}")
    if isinstance(value, int) and not isinstance(value, bool):
        return len(f"{value:,}")
    return max((len(line) for line in str(value).splitlines()), default=0)


def _sheet_name(name: str, used: set[str]) -> str:
    """Excel sheet names: max 31 chars, no []:*?/\\, unique (case-insensitive)."""
    base = _INVALID_SHEET_CHARS.sub("_", str(name)).strip().strip("'") or "Sheet"
    base = base[:31]
    candidate, n = base, 2
    while candidate.lower() in used:
        suffix = f" ({n})"
        candidate = base[:31 - len(suffix)] + suffix
        n += 1
    used.add(candidate.lower())
    return candidate


def _pretty(name: str) -> str:
    text = str(name).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _check_size(df: pd.DataFrame, name: str) -> None:
    if len(df) + 1 > EXCEL_MAX_ROWS:
        raise ReportError(
            f"'{name}' has {len(df):,} rows, more than an Excel sheet can hold "
            f"({EXCEL_MAX_ROWS - 1:,}). Export it as CSV instead.")
    if df.shape[1] > EXCEL_MAX_COLUMNS:
        raise ReportError(f"'{name}' has {df.shape[1]:,} columns, more than Excel allows "
                          f"({EXCEL_MAX_COLUMNS:,}).")
