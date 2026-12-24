"""Rule types, dataset schemas and safe value parsers.

The validators, the cleaner and the analyzer all share these definitions, so
"what counts as an invalid number or date" is decided in exactly one place.

Design rules
------------
* Parsers never raise on bad data: unparseable cells become NaN / NaT and are
  reported through masks.  The original Series is never modified.
* Nothing is considered out of range unless a rule says so.  A zero or
  negative value is only invalid when a dataset-specific ``NumericRule``
  states a minimum.
* Dates are parsed with explicit formats only.  Day/month order is never
  guessed: ``03/04/2025`` is invalid unless a format such as ``%d/%m/%Y`` is
  supplied.
"""

from __future__ import annotations

import math
import operator
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Mapping, Sequence

import numpy as np
import pandas as pd

ISO_DATE = "%Y-%m-%d"
ISO_DATETIME = "%Y-%m-%d %H:%M:%S"
DEFAULT_DATE_FORMATS: tuple[str, ...] = (ISO_DATE, ISO_DATETIME)

INVALID_ACTIONS = ("set_missing", "remove_row", "flag")


# --------------------------------------------------------------------------- #
# Cell-level helpers
# --------------------------------------------------------------------------- #
def is_text_series(s: pd.Series) -> bool:
    """True for object or string-typed columns (the ones that can hold text)."""
    return pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)


def text_cells(s: pd.Series) -> pd.Series:
    """Boolean mask of cells that hold a Python ``str``."""
    return s.map(lambda v: isinstance(v, str)).astype(bool)


def blank_mask(s: pd.Series) -> pd.Series:
    """Cells holding an empty or whitespace-only string."""
    return s.map(lambda v: isinstance(v, str) and v.strip() == "").astype(bool)


def missing_mask(s: pd.Series) -> pd.Series:
    """Cells that are missing (NaN / None / NaT) or blank text."""
    return s.isna() | blank_mask(s)


def present_mask(s: pd.Series) -> pd.Series:
    """Cells holding a real (non-missing, non-blank) value."""
    return ~missing_mask(s)


def whitespace_mask(s: pd.Series) -> pd.Series:
    """Non-blank text cells with leading or trailing whitespace."""
    return s.map(
        lambda v: isinstance(v, str) and v.strip() != "" and v != v.strip()
    ).astype(bool)


def strip_text(s: pd.Series) -> pd.Series:
    """Strip leading/trailing whitespace from text cells; others unchanged."""
    if pd.api.types.is_string_dtype(s) and not pd.api.types.is_object_dtype(s):
        return s.str.strip()
    if pd.api.types.is_object_dtype(s):
        return s.map(lambda v: v.strip() if isinstance(v, str) else v)
    return s.copy()


def values_differ(before: pd.Series, after: pd.Series) -> pd.Series:
    """Element-wise "changed" mask that treats two missing values as equal."""
    b, a = before.astype(object), after.astype(object)
    both_missing = b.isna() & a.isna()
    same = pd.Series([x == y for x, y in zip(b, a)], index=before.index, dtype=bool)
    return ~(same | both_missing)


# --------------------------------------------------------------------------- #
# Numbers
# --------------------------------------------------------------------------- #
def parse_numeric(
    s: pd.Series,
    *,
    thousands_separator: str | None = None,
    currency_symbols: Sequence[str] = (),
) -> pd.Series:
    """Parse a column to float64; anything that is not a finite number is NaN.

    Text is stripped first.  By default only plain numbers are accepted
    (``"1,299"``, ``"Rs. 499"`` and ``"$45"`` are *not* numbers), because
    silently reinterpreting such text could change its meaning.  Pass
    ``thousands_separator=","`` or ``currency_symbols=("Rs.", "$")`` to accept
    those forms for a specific column.  ``inf`` and ``nan`` text are invalid.
    """
    if pd.api.types.is_bool_dtype(s):
        return pd.Series(np.nan, index=s.index, dtype="float64")
    if pd.api.types.is_numeric_dtype(s):
        out = s.astype("float64")
        return out.where(np.isfinite(out), np.nan)

    def prepare(v):
        if isinstance(v, bool) or v is None:
            return None
        if isinstance(v, (int, float, np.integer, np.floating)):
            return v
        if not isinstance(v, str):
            return None
        t = v.strip()
        for sym in currency_symbols:
            t = t.replace(sym, "")
        t = t.strip()
        if thousands_separator and _has_valid_grouping(t, thousands_separator):
            t = t.replace(thousands_separator, "")
        return t

    prepared = s.astype(object).map(prepare)
    out = pd.to_numeric(prepared, errors="coerce").astype("float64")
    return out.where(np.isfinite(out), np.nan)


def _has_valid_grouping(text: str, sep: str) -> bool:
    """'1,299' and '12,345.50' are valid groupings; '1,2,3' is not."""
    if sep not in text:
        return False
    sign_less = text[1:] if text[:1] in "+-" else text
    whole = sign_less.split(".", 1)[0]
    groups = whole.split(sep)
    return (1 <= len(groups[0]) <= 3 and groups[0].isdigit()
            and all(len(g) == 3 and g.isdigit() for g in groups[1:]))


@dataclass(frozen=True)
class NumericRule:
    """How to parse a numeric column and which values are acceptable.

    ``NumericRule()`` only parses; it accepts any finite number, including
    zero and negatives.  Add ``min_value`` / ``max_value`` only when the
    dataset's business rules say a value is impossible.
    """

    min_value: float | None = None
    max_value: float | None = None
    min_inclusive: bool = True
    max_inclusive: bool = True
    integer_only: bool = False
    thousands_separator: str | None = None
    currency_symbols: tuple[str, ...] = ()
    label: str | None = None

    def __post_init__(self) -> None:
        if (self.min_value is not None and self.max_value is not None
                and self.min_value > self.max_value):
            raise ValueError(
                f"min_value ({self.min_value}) is greater than max_value ({self.max_value})")

    def parse(self, s: pd.Series) -> pd.Series:
        return parse_numeric(s, thousands_separator=self.thousands_separator,
                             currency_symbols=self.currency_symbols)

    def range_violations(self, values: pd.Series) -> pd.Series:
        """Parsed values outside the allowed range (NaN is never a violation)."""
        bad = pd.Series(False, index=values.index)
        if self.min_value is not None:
            bad |= (values < self.min_value) if self.min_inclusive else (values <= self.min_value)
        if self.max_value is not None:
            bad |= (values > self.max_value) if self.max_inclusive else (values >= self.max_value)
        return bad & values.notna()

    def integer_violations(self, values: pd.Series) -> pd.Series:
        """Parsed values with a fractional part, when ``integer_only`` is set."""
        if not self.integer_only:
            return pd.Series(False, index=values.index)
        return values.notna() & (values != values.round())

    @property
    def has_range(self) -> bool:
        return self.min_value is not None or self.max_value is not None

    @property
    def violation_label(self) -> str:
        """Short name for range violations, e.g. 'non_positive' for '> 0'."""
        if self.label:
            return self.label
        if self.min_value == 0 and self.max_value is None:
            return "negative" if self.min_inclusive else "non_positive"
        return "out_of_range"

    def describe(self) -> str:
        parts = []
        if self.min_value is not None:
            parts.append(f"{'>=' if self.min_inclusive else '>'} {_fmt(self.min_value)}")
        if self.max_value is not None:
            parts.append(f"{'<=' if self.max_inclusive else '<'} {_fmt(self.max_value)}")
        text = " and ".join(parts) if parts else "any number"
        return f"whole number {text}" if self.integer_only else text


def _fmt(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #
def parse_dates(s: pd.Series, formats: Sequence[str] = DEFAULT_DATE_FORMATS) -> pd.Series:
    """Parse a column to datetime64 using only the given formats.

    Each format is tried in order; a cell matching none of them is NaT.
    ``datetime`` / ``date`` objects (from typed Excel cells) are accepted as is.
    """
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.copy()
    if not formats:
        raise ValueError("at least one date format is required")

    obj = s.astype(object)
    native = obj.map(lambda v: isinstance(v, (datetime, date, pd.Timestamp)))
    text = obj.map(lambda v: v.strip() if isinstance(v, str) else None)

    result = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    for fmt in formats:
        todo = result.isna() & text.notna()
        if not todo.any():
            break
        parsed = pd.to_datetime(text[todo], format=fmt, errors="coerce")
        result.loc[todo] = parsed.astype("datetime64[ns]")
    if native.any():
        result.loc[native] = pd.to_datetime(obj[native].tolist()).astype("datetime64[ns]")
    return result


@dataclass(frozen=True)
class DateRule:
    """Accepted formats (tried in order) and an optional allowed date range."""

    formats: tuple[str, ...] = DEFAULT_DATE_FORMATS
    min_date: str | None = None
    max_date: str | None = None

    def parse(self, s: pd.Series) -> pd.Series:
        return parse_dates(s, self.formats)

    def range_violations(self, values: pd.Series) -> pd.Series:
        bad = pd.Series(False, index=values.index)
        if self.min_date is not None:
            bad |= values < pd.Timestamp(self.min_date)
        if self.max_date is not None:
            bad |= values > pd.Timestamp(self.max_date)
        return bad & values.notna()

    @property
    def has_range(self) -> bool:
        return self.min_date is not None or self.max_date is not None

    def describe(self) -> str:
        return " or ".join(self.formats)


# --------------------------------------------------------------------------- #
# Cross-column rules
# --------------------------------------------------------------------------- #
_OPERATORS: dict[str, Callable] = {
    "<": operator.lt, "<=": operator.le, ">": operator.gt,
    ">=": operator.ge, "==": operator.eq, "!=": operator.ne,
}


@dataclass(frozen=True)
class ColumnComparison:
    """A rule such as ``Fee_Paid <= Total_Fee`` that every row must satisfy."""

    left: str
    operator: str
    right: str

    def __post_init__(self) -> None:
        if self.operator not in _OPERATORS:
            raise ValueError(
                f"unknown operator {self.operator!r}; use one of {', '.join(_OPERATORS)}")

    @property
    def name(self) -> str:
        return f"{self.left} {self.operator} {self.right}"

    def violations(self, left: pd.Series, right: pd.Series) -> pd.Series:
        """Rows where both values are present and the rule fails."""
        both = left.notna() & right.notna()
        ok = pd.Series(False, index=left.index)
        ok[both] = _OPERATORS[self.operator](left[both], right[both])
        return both & ~ok


@dataclass(frozen=True)
class CalculatedColumn:
    """A column that should equal a calculation over other columns,
    e.g. ``Total_Amount = Quantity x Unit_Price``."""

    target: str
    factors: tuple[str, ...]
    operation: str = "multiply"
    tolerance: float = 0.01
    decimals: int | None = 2

    def __post_init__(self) -> None:
        if self.operation not in ("multiply", "sum"):
            raise ValueError("operation must be 'multiply' or 'sum'")
        if len(self.factors) < 2:
            raise ValueError("a calculated column needs at least two factor columns")

    @property
    def name(self) -> str:
        sym = " x " if self.operation == "multiply" else " + "
        return f"{self.target} = {sym.join(self.factors)}"

    def expected(self, factors: Mapping[str, pd.Series]) -> pd.Series:
        values = [factors[c] for c in self.factors]
        out = values[0].copy()
        for v in values[1:]:
            out = out * v if self.operation == "multiply" else out + v
        return out.round(self.decimals) if self.decimals is not None else out

    def mismatches(self, target: pd.Series, expected: pd.Series) -> pd.Series:
        """Rows where both are known and differ by more than the tolerance."""
        return target.notna() & expected.notna() & ((target - expected).abs() > self.tolerance)


# --------------------------------------------------------------------------- #
# Dataset schema
# --------------------------------------------------------------------------- #
@dataclass
class DatasetSchema:
    """What a dataset is expected to look like.

    Every field is optional, so a schema can be as loose as "these columns
    must exist" or as strict as a full set of business rules.
    """

    name: str = "dataset"
    required_columns: tuple[str, ...] = ()
    optional_columns: tuple[str, ...] = ()
    id_column: str | None = None
    numeric_columns: dict[str, NumericRule] = field(default_factory=dict)
    date_columns: dict[str, DateRule] = field(default_factory=dict)
    allowed_values: dict[str, tuple[str, ...]] = field(default_factory=dict)
    comparisons: tuple[ColumnComparison, ...] = ()
    calculated_columns: tuple[CalculatedColumn, ...] = ()

    @property
    def expected_columns(self) -> list[str]:
        """Required then optional columns, without repeats."""
        return list(dict.fromkeys([*self.required_columns, *self.optional_columns]))


def to_python(value):
    """Convert NumPy / pandas scalars to plain Python values (NaN -> None)."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return None if math.isnan(value) else float(value)
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value
