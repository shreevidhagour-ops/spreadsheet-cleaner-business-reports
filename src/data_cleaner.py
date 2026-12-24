"""Configurable, reportable data cleaning.

Guarantees
----------
* The input DataFrame is **never modified**.  Every function works on a copy
  and returns a new DataFrame.
* Every change is counted: ``CleaningResult.steps`` says how many rows each
  step removed and how many cells it changed, ``removed_rows`` holds each
  removed row with the step that removed it, and ``invalid_values`` lists
  each invalid cell that was found, with what was done about it.
* Nothing is judged invalid without a rule.  Zero or negative numbers are
  kept unless the config gives that column a ``NumericRule`` with a minimum.
  Category labels are only rewritten through an explicitly supplied mapping
  or list of canonical spellings.

Pipeline order (fixed, so results are reproducible)
---------------------------------------------------
1. text: trim whitespace, blank text -> missing, category mappings,
   canonical spellings, capitalisation
2. remove exact duplicate rows
3. remove rows that repeat an ID
4. convert numeric columns (invalid values handled per ``invalid_actions``)
5. convert date columns (same)
6. cross-column rules (e.g. ``Fee_Paid <= Total_Fee``)
7. missing values (drop rows or fill, per column)
8. recalculate derived columns (e.g. ``Total_Amount = Quantity x Unit_Price``)

Duplicates are removed *before* any row filter, so the first occurrence of a
record is always the one that is kept or rejected.

The individual operations (``strip_whitespace``, ``remove_duplicate_rows``,
``convert_numeric`` ...) are public and can be used on their own.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from .schema import (
    INVALID_ACTIONS,
    CalculatedColumn,
    ColumnComparison,
    DateRule,
    NumericRule,
    blank_mask,
    is_text_series,
    missing_mask,
    parse_numeric,
    present_mask,
    strip_text,
    values_differ,
)
from .validators import date_issue_masks, numeric_issue_masks

CAPITALIZATION_MODES = ("lower", "upper", "title", "sentence")
MISSING_STRATEGIES = ("keep", "drop_row", "fill_value", "fill_mean", "fill_median", "fill_mode")
REMOVED_BY_COLUMN = "removed_by_step"
SOURCE_ROW_COLUMN = "source_row"


class CleaningConfigError(ValueError):
    """The cleaning configuration is invalid for this DataFrame."""


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MissingValueRule:
    """What to do with missing cells in one column.

    strategy: ``keep`` | ``drop_row`` | ``fill_value`` | ``fill_mean`` |
    ``fill_median`` | ``fill_mode``.  ``value`` is used by ``fill_value``.
    """

    strategy: str = "keep"
    value: Any = None

    def __post_init__(self) -> None:
        if self.strategy not in MISSING_STRATEGIES:
            raise ValueError(f"unknown missing-value strategy {self.strategy!r}; "
                             f"use one of {', '.join(MISSING_STRATEGIES)}")
        if self.strategy == "fill_value" and self.value is None:
            raise ValueError("strategy 'fill_value' needs a value")


@dataclass
class CleaningConfig:
    """Which cleaning operations to run, and how.

    The defaults are conservative: trim whitespace, treat blank text as
    missing and remove exact duplicate rows.  Everything else is opt-in.

    invalid_actions:
        Per-column handling of invalid numbers / dates (``default_invalid_action``
        otherwise): ``set_missing`` replaces the cell with a missing value,
        ``remove_row`` removes the row, ``flag`` only reports it and leaves the
        column unconverted if it contains non-numeric text.
    """

    strip_whitespace: bool = True
    blank_as_missing: bool = True
    text_columns: Sequence[str] | None = None          # None: every text column
    category_mappings: dict[str, dict[str, str]] = field(default_factory=dict)
    canonical_values: dict[str, Sequence[str]] = field(default_factory=dict)
    capitalization: dict[str, str] = field(default_factory=dict)
    case_sensitive_mappings: bool = False

    remove_duplicate_rows: bool = True
    duplicate_subset: Sequence[str] | None = None
    id_column: str | None = None
    remove_repeated_ids: bool = False

    numeric_columns: dict[str, NumericRule] = field(default_factory=dict)
    date_columns: dict[str, DateRule] = field(default_factory=dict)
    invalid_actions: dict[str, str] = field(default_factory=dict)
    default_invalid_action: str = "set_missing"

    comparisons: Sequence[ColumnComparison] = ()
    comparison_action: str = "remove_row"               # or "flag"

    missing_values: dict[str, MissingValueRule] = field(default_factory=dict)
    default_missing_rule: MissingValueRule | None = None

    calculated_columns: Sequence[CalculatedColumn] = ()
    reset_index: bool = True

    def invalid_action(self, column: str) -> str:
        return self.invalid_actions.get(column, self.default_invalid_action)


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #
@dataclass
class CleaningStep:
    name: str
    description: str
    rows_before: int
    rows_after: int
    cells_changed: int = 0
    column: str | None = None

    @property
    def rows_removed(self) -> int:
        return self.rows_before - self.rows_after

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rows_removed"] = self.rows_removed
        return d


@dataclass
class CleaningResult:
    """A cleaned copy of the data plus a full account of what changed."""

    cleaned: pd.DataFrame
    original_shape: tuple[int, int]
    steps: list[CleaningStep]
    removed_rows: pd.DataFrame
    invalid_values: pd.DataFrame
    unrecognized_values: dict[str, dict[str, int]]
    warnings: list[str] = field(default_factory=list)

    @property
    def rows_removed(self) -> int:
        return self.original_shape[0] - len(self.cleaned)

    @property
    def cells_changed(self) -> int:
        return sum(s.cells_changed for s in self.steps)

    def steps_frame(self) -> pd.DataFrame:
        return pd.DataFrame([s.to_dict() for s in self.steps],
                            columns=["name", "column", "description", "rows_before",
                                     "rows_after", "rows_removed", "cells_changed"])

    def summary(self) -> dict:
        return {
            "rows_before": self.original_shape[0],
            "rows_after": int(len(self.cleaned)),
            "rows_removed": self.rows_removed,
            "cells_changed": self.cells_changed,
            "columns": self.original_shape[1],
            "invalid_values_found": int(len(self.invalid_values)),
            "steps_run": len(self.steps),
        }


INVALID_VALUE_COLUMNS = ["source_row", "column", "value", "problem", "action"]


# --------------------------------------------------------------------------- #
# Individual operations (each returns a new DataFrame)
# --------------------------------------------------------------------------- #
def _text_columns(df: pd.DataFrame, columns: Sequence[str] | None) -> list[str]:
    if columns is None:
        return [c for c in df.columns if is_text_series(df[c])]
    _require_columns(df, columns, "text cleaning")
    return list(columns)


def strip_whitespace(df: pd.DataFrame, columns: Sequence[str] | None = None) -> tuple[pd.DataFrame, int]:
    """Remove leading/trailing whitespace.  Returns (new frame, cells changed)."""
    out = df.copy()
    changed = 0
    for col in _text_columns(out, columns):
        new = strip_text(out[col])
        changed += int(values_differ(out[col], new).sum())
        out[col] = new
    return out, changed


def blank_to_missing(df: pd.DataFrame, columns: Sequence[str] | None = None) -> tuple[pd.DataFrame, int]:
    """Turn empty / whitespace-only text into missing values."""
    out = df.copy()
    changed = 0
    for col in _text_columns(out, columns):
        mask = blank_mask(out[col])
        if mask.any():
            changed += int(mask.sum())
            out[col] = out[col].where(~mask, np.nan)
    return out, changed


def standardize_capitalization(df: pd.DataFrame, rules: Mapping[str, str]) -> tuple[pd.DataFrame, int]:
    """Apply ``lower`` / ``upper`` / ``title`` / ``sentence`` case per column."""
    _require_columns(df, list(rules), "capitalisation")
    out = df.copy()
    changed = 0
    for col, mode in rules.items():
        if mode not in CAPITALIZATION_MODES:
            raise CleaningConfigError(
                f"Unknown capitalisation mode {mode!r} for '{col}'; "
                f"use one of {', '.join(CAPITALIZATION_MODES)}.")
        new = out[col].map(lambda v, m=mode: _recase(v, m) if isinstance(v, str) else v)
        changed += int(values_differ(out[col], new).sum())
        out[col] = new.astype(out[col].dtype) if is_text_series(out[col]) else new
    return out, changed


def _recase(text: str, mode: str) -> str:
    if mode == "lower":
        return text.lower()
    if mode == "upper":
        return text.upper()
    if mode == "title":
        return text.title()
    return text[:1].upper() + text[1:].lower()


def apply_category_mapping(
    df: pd.DataFrame, column: str, mapping: Mapping[str, str], *, case_sensitive: bool = False
) -> tuple[pd.DataFrame, int]:
    """Replace known variant labels with their canonical label.

    Only labels listed in ``mapping`` (or, when case-insensitive, labels equal
    to a mapping key or target apart from case) are changed.  Values are
    compared after trimming spaces.
    """
    _require_columns(df, [column], "category mapping")
    lookup: dict[str, str] = {}
    for variant, canonical in mapping.items():
        if case_sensitive:
            lookup[variant.strip()] = canonical
            lookup[canonical.strip()] = canonical
        else:
            lookup[variant.strip().lower()] = canonical
            lookup.setdefault(canonical.strip().lower(), canonical)
    return _remap(df, column, lookup, case_sensitive)


def apply_canonical_values(
    df: pd.DataFrame, column: str, canonical: Sequence[str]
) -> tuple[pd.DataFrame, int]:
    """Rewrite values that match a canonical spelling apart from case/spacing."""
    _require_columns(df, [column], "canonical values")
    lookup = {v.strip().lower(): v for v in canonical}
    return _remap(df, column, lookup, case_sensitive=False)


def _remap(df, column, lookup, case_sensitive) -> tuple[pd.DataFrame, int]:
    out = df.copy()

    def convert(v):
        if not isinstance(v, str):
            return v
        key = v.strip() if case_sensitive else v.strip().lower()
        return lookup.get(key, v)

    new = out[column].map(convert)
    changed = int(values_differ(out[column], new).sum())
    out[column] = new.astype(out[column].dtype) if is_text_series(out[column]) else new
    return out, changed


def remove_duplicate_rows(
    df: pd.DataFrame, subset: Sequence[str] | None = None, keep: str = "first"
) -> tuple[pd.DataFrame, int]:
    """Drop rows identical to an earlier one (first copy kept)."""
    if subset is not None:
        _require_columns(df, subset, "duplicate removal")
    out = df.drop_duplicates(subset=subset, keep=keep)
    return out.copy(), int(len(df) - len(out))


def remove_repeated_ids(df: pd.DataFrame, id_column: str) -> tuple[pd.DataFrame, int]:
    """Keep only the first row for each ID.  Rows without an ID are kept."""
    _require_columns(df, [id_column], "ID de-duplication")
    ids = df[id_column]
    key = ids.astype(str).str.strip().where(present_mask(ids))
    repeated = key.notna() & key.duplicated(keep="first")
    return df[~repeated].copy(), int(repeated.sum())


def convert_numeric(
    df: pd.DataFrame, column: str, rule: NumericRule | None = None, action: str = "set_missing"
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convert one column to numbers.

    Returns ``(new frame, invalid cells)``.  The second frame lists each
    non-numeric or rule-breaking cell with its position and the action taken.
    """
    _require_columns(df, [column], "numeric conversion")
    _check_action(action)
    rule = rule or NumericRule()
    out = df.copy()
    parsed, masks = numeric_issue_masks(out[column], rule)
    bad = _any(masks, out.index)
    report = _invalid_rows(out, column, masks, action)

    if action == "flag":
        if not masks["non_numeric"].any():
            out[column] = _numeric_dtype(parsed, rule)
        return out, report
    if action == "remove_row":
        out = out[~bad].copy()
        parsed = parsed[~bad]
    else:
        parsed = parsed.where(~bad)
    out[column] = _numeric_dtype(parsed, rule)
    return out, report


def _numeric_dtype(values: pd.Series, rule: NumericRule) -> pd.Series:
    if rule.integer_only:
        whole = values.notna() & (values == values.round())
        if bool(whole.eq(values.notna()).all()):
            return values.round().astype("Int64")
    return values.astype("float64")


def convert_dates(
    df: pd.DataFrame, column: str, rule: DateRule | None = None, action: str = "set_missing"
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convert one column to dates using only the rule's formats."""
    _require_columns(df, [column], "date conversion")
    _check_action(action)
    rule = rule or DateRule()
    out = df.copy()
    parsed, masks = date_issue_masks(out[column], rule)
    bad = _any(masks, out.index)
    report = _invalid_rows(out, column, masks, action)

    if action == "flag":
        if not masks["invalid_date"].any():
            out[column] = parsed
        return out, report
    if action == "remove_row":
        out = out[~bad].copy()
        parsed = parsed[~bad]
    else:
        parsed = parsed.where(~bad)
    out[column] = parsed
    return out, report


def identify_invalid_values(
    df: pd.DataFrame,
    numeric_columns: Mapping[str, NumericRule] | None = None,
    date_columns: Mapping[str, DateRule] | None = None,
    allowed_values: Mapping[str, Sequence[str]] | None = None,
) -> pd.DataFrame:
    """List every invalid cell without changing anything.

    Columns: ``source_row`` (Excel row number), ``column``, ``value``,
    ``problem``, ``action`` (always ``none``).
    """
    frames = []
    for col, rule in (numeric_columns or {}).items():
        _require_columns(df, [col], "invalid value check")
        frames.append(_invalid_rows(df, col, numeric_issue_masks(df[col], rule)[1], "none"))
    for col, rule in (date_columns or {}).items():
        _require_columns(df, [col], "invalid value check")
        frames.append(_invalid_rows(df, col, date_issue_masks(df[col], rule)[1], "none"))
    for col, values in (allowed_values or {}).items():
        _require_columns(df, [col], "invalid value check")
        text = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
        mask = present_mask(df[col]) & ~text.isin(set(values))
        frames.append(_invalid_rows(df, col, {"not_in_allowed_values": mask}, "none"))
    return _concat_invalid(frames)


def handle_missing_values(
    df: pd.DataFrame, column: str, rule: MissingValueRule
) -> tuple[pd.DataFrame, int, int]:
    """Apply one missing-value rule.  Returns (new frame, rows removed, cells filled)."""
    _require_columns(df, [column], "missing-value handling")
    out = df.copy()
    missing = missing_mask(out[column])
    if not missing.any() or rule.strategy == "keep":
        return out, 0, 0
    if rule.strategy == "drop_row":
        return out[~missing].copy(), int(missing.sum()), 0

    s = out[column]
    numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
    if rule.strategy == "fill_value":
        fill = rule.value
        if numeric and not isinstance(fill, (int, float, np.integer, np.floating)):
            raise CleaningConfigError(
                f"Cannot fill numeric column '{column}' with text {fill!r}.")
    elif rule.strategy in ("fill_mean", "fill_median"):
        if not numeric:
            raise CleaningConfigError(
                f"'{rule.strategy}' needs a numeric column, but '{column}' is not numeric. "
                "Convert it with numeric_columns first.")
        known = s[~missing]
        if known.empty:
            return out, 0, 0
        fill = float(known.mean() if rule.strategy == "fill_mean" else known.median())
        if pd.api.types.is_integer_dtype(s):
            fill = int(round(fill))
    else:  # fill_mode
        known = s[~missing]
        if known.empty:
            return out, 0, 0
        counts = known.value_counts()
        top = counts[counts == counts.max()].index
        fill = sorted(top, key=str)[0]

    if is_text_series(s) and not pd.api.types.is_object_dtype(s) and not isinstance(fill, str):
        out[column] = s.astype(object)
    out.loc[missing, column] = fill
    return out, 0, int(missing.sum())


def recalculate_column(
    df: pd.DataFrame, calc: CalculatedColumn
) -> tuple[pd.DataFrame, int]:
    """Set ``calc.target`` to the calculated value where it is missing or wrong."""
    _require_columns(df, [calc.target, *calc.factors], "recalculation")
    out = df.copy()
    target, expected, masks = _recalculation_masks(out, calc)
    fix = masks["missing"] | masks["calculation_mismatch"]
    out[calc.target] = target.where(~fix, expected)
    return out, int(fix.sum())


def _recalculation_masks(df: pd.DataFrame, calc: CalculatedColumn):
    target = parse_numeric(df[calc.target])
    expected = calc.expected({c: parse_numeric(df[c]) for c in calc.factors})
    return target, expected, {
        "missing": expected.notna() & target.isna(),
        "calculation_mismatch": calc.mismatches(target, expected),
    }


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
def validate_config(df: pd.DataFrame, config: CleaningConfig) -> None:
    """Raise ``CleaningConfigError`` listing every problem with the config."""
    problems = []
    cols = set(df.columns)

    def need(names, what):
        absent = [c for c in names if c not in cols]
        if absent:
            problems.append(f"{what}: column(s) not found: {', '.join(map(str, absent))}")

    if config.text_columns is not None:
        need(config.text_columns, "text_columns")
    need(config.category_mappings, "category_mappings")
    need(config.canonical_values, "canonical_values")
    need(config.capitalization, "capitalization")
    if config.duplicate_subset is not None:
        need(config.duplicate_subset, "duplicate_subset")
    if config.remove_repeated_ids:
        if not config.id_column:
            problems.append("remove_repeated_ids is set but id_column is not")
        else:
            need([config.id_column], "id_column")
    need(config.numeric_columns, "numeric_columns")
    need(config.date_columns, "date_columns")
    overlap = set(config.numeric_columns) & set(config.date_columns)
    if overlap:
        problems.append(f"column(s) listed as both numeric and date: {', '.join(sorted(overlap))}")
    need(config.missing_values, "missing_values")
    for comp in config.comparisons:
        need([comp.left, comp.right], f"comparison {comp.name}")
    for calc in config.calculated_columns:
        need([calc.target, *calc.factors], f"calculation {calc.name}")
    for col, mode in config.capitalization.items():
        if mode not in CAPITALIZATION_MODES:
            problems.append(f"capitalization for '{col}': unknown mode {mode!r}")
    for col, action in {**config.invalid_actions, "(default)": config.default_invalid_action}.items():
        if action not in INVALID_ACTIONS:
            problems.append(f"invalid action for {col}: {action!r} "
                            f"(use one of {', '.join(INVALID_ACTIONS)})")
    if config.comparison_action not in ("remove_row", "flag"):
        problems.append(f"comparison_action must be 'remove_row' or 'flag', "
                        f"not {config.comparison_action!r}")
    if problems:
        raise CleaningConfigError("Invalid cleaning configuration:\n- " + "\n- ".join(problems))


def clean_dataframe(df: pd.DataFrame, config: CleaningConfig | None = None) -> CleaningResult:
    """Run the configured cleaning pipeline on a copy of ``df``.

    Returns a ``CleaningResult``; ``df`` itself is left untouched.
    """
    config = config or CleaningConfig()
    validate_config(df, config)
    original = df
    work = df.copy()
    work.index = pd.RangeIndex(len(work))         # positions in the original
    steps: list[CleaningStep] = []
    removed: list[tuple[pd.Index, str]] = []
    invalid_frames: list[pd.DataFrame] = []
    warnings: list[str] = []

    def record(name, description, before, after_df, cells=0, column=None):
        steps.append(CleaningStep(name, description, len(before), len(after_df), int(cells), column))
        gone = before.index.difference(after_df.index)
        if len(gone):
            removed.append((gone, name))

    text_cols = _text_columns(work, config.text_columns)

    # 1. Text -------------------------------------------------------------- #
    if config.strip_whitespace:
        new, n = strip_whitespace(work, text_cols)
        record("strip_whitespace", "Removed leading and trailing spaces.", work, new, n)
        work = new
    if config.blank_as_missing:
        new, n = blank_to_missing(work, text_cols)
        record("blank_to_missing", "Treated empty or space-only text as missing.", work, new, n)
        work = new
    for col, mapping in config.category_mappings.items():
        new, n = apply_category_mapping(work, col, mapping,
                                        case_sensitive=config.case_sensitive_mappings)
        record("map_categories", f"Mapped variant labels in '{col}' to canonical labels.",
               work, new, n, col)
        work = new
    for col, canonical in config.canonical_values.items():
        new, n = apply_canonical_values(work, col, canonical)
        record("canonical_spelling", f"Corrected capitalisation of known values in '{col}'.",
               work, new, n, col)
        work = new
    if config.capitalization:
        for col, mode in config.capitalization.items():
            new, n = standardize_capitalization(work, {col: mode})
            record("capitalization", f"Converted '{col}' to {mode} case.", work, new, n, col)
            work = new

    # 2-3. Duplicates ------------------------------------------------------ #
    if config.remove_duplicate_rows:
        new, _ = remove_duplicate_rows(work, config.duplicate_subset)
        record("remove_duplicate_rows", "Removed rows identical to an earlier row.", work, new)
        work = new
    if config.remove_repeated_ids and config.id_column:
        new, _ = remove_repeated_ids(work, config.id_column)
        record("remove_repeated_ids",
               f"Removed rows reusing an earlier {config.id_column} (first kept).",
               work, new, column=config.id_column)
        work = new

    # 4-5. Type conversion ------------------------------------------------- #
    for col, rule in config.numeric_columns.items():
        action = config.invalid_action(col)
        new, bad = convert_numeric(work, col, rule, action)
        invalid_frames.append(bad)
        changed = len(bad) if action == "set_missing" else 0
        if action == "flag" and not pd.api.types.is_numeric_dtype(new[col]):
            warnings.append(f"'{col}' was left as text because it contains non-numeric values.")
        record("convert_numeric", f"Converted '{col}' to numbers ({rule.describe()}); "
               f"invalid values: {action.replace('_', ' ')}.", work, new, changed, col)
        work = new
    for col, rule in config.date_columns.items():
        action = config.invalid_action(col)
        new, bad = convert_dates(work, col, rule, action)
        invalid_frames.append(bad)
        changed = len(bad) if action == "set_missing" else 0
        if action == "flag" and not pd.api.types.is_datetime64_any_dtype(new[col]):
            warnings.append(f"'{col}' was left as text because it contains invalid dates.")
        record("convert_dates", f"Converted '{col}' to dates ({rule.describe()}); "
               f"invalid values: {action.replace('_', ' ')}.", work, new, changed, col)
        work = new

    # 6. Cross-column rules ------------------------------------------------ #
    for comp in config.comparisons:
        left = _as_comparable(work[comp.left])
        right = _as_comparable(work[comp.right])
        mask = comp.violations(left, right)
        invalid_frames.append(_invalid_rows(
            work, comp.left, {f"breaks rule {comp.name}": mask}, config.comparison_action))
        new = work[~mask].copy() if config.comparison_action == "remove_row" else work
        record("check_rule", f"Checked rule {comp.name} ({config.comparison_action}).",
               work, new, column=comp.left)
        work = new

    # 7. Missing values ---------------------------------------------------- #
    missing_rules = dict(config.missing_values)
    if config.default_missing_rule is not None:
        for col in work.columns:
            missing_rules.setdefault(col, config.default_missing_rule)
    for col, rule in missing_rules.items():
        if rule.strategy == "keep":
            continue
        new, _, filled = handle_missing_values(work, col, rule)
        what = ("Removed rows with a missing value" if rule.strategy == "drop_row"
                else f"Filled missing values ({rule.strategy.replace('_', ' ')})")
        record(f"missing_{rule.strategy}", f"{what} in '{col}'.", work, new, filled, col)
        work = new

    # 8. Recalculation ----------------------------------------------------- #
    for calc in config.calculated_columns:
        _, _, masks = _recalculation_masks(work, calc)
        invalid_frames.append(_invalid_rows(work, calc.target, masks, "recalculated"))
        new, n = recalculate_column(work, calc)
        record("recalculate", f"Recalculated {calc.name} where missing or off by more than "
               f"{calc.tolerance}.", work, new, n, calc.target)
        work = new

    unrecognized = _unrecognized(work, config)
    for col, counts in unrecognized.items():
        warnings.append(f"'{col}' still has {sum(counts.values())} value(s) not in the "
                        f"known list: {', '.join(list(counts)[:5])}.")

    removed_rows = _removed_frame(original, removed)
    cleaned = work.reset_index(drop=True) if config.reset_index else work
    return CleaningResult(
        cleaned=cleaned,
        original_shape=(int(original.shape[0]), int(original.shape[1])),
        steps=steps,
        removed_rows=removed_rows,
        invalid_values=_concat_invalid(invalid_frames),
        unrecognized_values=unrecognized,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #
def _require_columns(df: pd.DataFrame, columns, what: str) -> None:
    absent = [c for c in columns if c not in df.columns]
    if absent:
        raise CleaningConfigError(
            f"Cannot run {what}: column(s) not found: {', '.join(map(str, absent))}.")


def _check_action(action: str) -> None:
    if action not in INVALID_ACTIONS:
        raise CleaningConfigError(
            f"Unknown invalid-value action {action!r}; use one of {', '.join(INVALID_ACTIONS)}.")


def _any(masks: Mapping[str, pd.Series], index) -> pd.Series:
    out = pd.Series(False, index=index)
    for m in masks.values():
        out |= m
    return out


def _as_comparable(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s) or (
            pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)):
        return s.astype("float64") if pd.api.types.is_numeric_dtype(s) else s
    return parse_numeric(s)


def _invalid_rows(df: pd.DataFrame, column: str, masks: Mapping[str, pd.Series],
                  action: str) -> pd.DataFrame:
    rows = []
    positions = np.arange(len(df))
    labels = df.index
    for problem, mask in masks.items():
        m = mask.to_numpy(dtype=bool)
        for pos, label, value in zip(positions[m], labels[m], df[column].to_numpy()[m]):
            source = int(label) + 2 if isinstance(label, (int, np.integer)) else int(pos) + 2
            rows.append((source, column, None if pd.isna(value) else str(value), problem, action))
    return pd.DataFrame(rows, columns=INVALID_VALUE_COLUMNS)


def _concat_invalid(frames: list[pd.DataFrame]) -> pd.DataFrame:
    frames = [f for f in frames if len(f)]
    if not frames:
        return pd.DataFrame(columns=INVALID_VALUE_COLUMNS)
    return pd.concat(frames, ignore_index=True).sort_values(
        ["source_row", "column"], kind="stable").reset_index(drop=True)


def _removed_frame(original: pd.DataFrame, removed: list[tuple[pd.Index, str]]) -> pd.DataFrame:
    columns = [SOURCE_ROW_COLUMN, REMOVED_BY_COLUMN, *map(str, original.columns)]
    if not removed:
        return pd.DataFrame(columns=columns)
    parts = []
    for positions, step in removed:
        part = original.iloc[list(positions)].copy()
        part.columns = [str(c) for c in part.columns]
        part.insert(0, REMOVED_BY_COLUMN, step)
        part.insert(0, SOURCE_ROW_COLUMN, [int(p) + 2 for p in positions])
        parts.append(part)
    out = pd.concat(parts, ignore_index=True)
    return out.sort_values(SOURCE_ROW_COLUMN, kind="stable").reset_index(drop=True)


def _unrecognized(df: pd.DataFrame, config: CleaningConfig) -> dict[str, dict[str, int]]:
    """Values left outside the known vocabulary after mapping (fills excluded)."""
    out = {}
    fills = {c: r.value for c, r in config.missing_values.items() if r.strategy == "fill_value"}
    vocab: dict[str, set] = {}
    for col, mapping in config.category_mappings.items():
        vocab.setdefault(col, set()).update(mapping.values())
    for col, canonical in config.canonical_values.items():
        vocab.setdefault(col, set()).update(canonical)
    for col, allowed in vocab.items():
        if col not in df.columns:
            continue
        s = df[col]
        mask = present_mask(s) & ~s.isin(allowed)
        if col in fills:
            mask &= s != fills[col]
        if mask.any():
            out[col] = {str(k): int(v) for k, v in s[mask].value_counts().items()}
    return out
