"""Inspect a DataFrame and report its data-quality problems.

Validators only *look*: they never change the DataFrame they are given.
Each ``detect_*`` function checks one kind of problem and can be used on its
own.  ``validate_dataset`` runs all of them and returns a
``ValidationSummary`` with counts, examples and a list of readable issues.

Row references are 0-based **positions** in the DataFrame, so results do not
depend on its index.  ``spreadsheet_row`` (position + 2) is the row number a
user sees in Excel, where row 1 is the header.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Mapping, Sequence

import pandas as pd

from .schema import (
    DEFAULT_DATE_FORMATS,
    CalculatedColumn,
    ColumnComparison,
    DatasetSchema,
    DateRule,
    NumericRule,
    blank_mask,
    is_text_series,
    missing_mask,
    parse_dates,
    parse_numeric,
    present_mask,
    whitespace_mask,
)

MAX_EXAMPLES = 5
_BOOLEAN_WORDS = {"true", "false", "yes", "no", "y", "n"}


def spreadsheet_row(position: int) -> int:
    """Excel row number for a 0-based data position (row 1 is the header)."""
    return int(position) + 2


def _examples(s: pd.Series, mask: pd.Series, k: int = MAX_EXAMPLES) -> list[str]:
    """Up to ``k`` distinct offending values, in order of first appearance."""
    values = s[mask.to_numpy()].astype(str)
    return list(dict.fromkeys(values))[:k]


def _positions(mask: pd.Series) -> list[int]:
    return [int(i) for i in mask.to_numpy().nonzero()[0]]


# --------------------------------------------------------------------------- #
# Columns
# --------------------------------------------------------------------------- #
@dataclass
class ColumnReport:
    """Structural problems with the column set."""

    columns: list[str]
    missing_required: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    unnamed: list[str] = field(default_factory=list)
    possible_duplicates: list[str] = field(default_factory=list)
    entirely_empty: list[str] = field(default_factory=list)
    untrimmed_names: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.missing_required


def validate_columns(
    df: pd.DataFrame,
    required: Sequence[str] = (),
    expected: Sequence[str] | None = None,
) -> ColumnReport:
    """Check required / unexpected / unnamed / renamed-duplicate / empty columns.

    ``expected`` is the full list of known columns; when given, any other
    column is reported as unexpected.
    """
    columns = [str(c) for c in df.columns]
    names = set(columns)
    report = ColumnReport(columns=columns)
    report.missing_required = [c for c in required if c not in names]
    if expected is not None:
        known = set(expected)
        report.unexpected = [c for c in columns if c not in known]
    report.unnamed = [c for c in columns if c.startswith("Unnamed: ")]
    report.possible_duplicates = [
        c for c in columns
        if "." in c and c.rsplit(".", 1)[1].isdigit() and c.rsplit(".", 1)[0] in names
    ]
    if len(df):
        report.entirely_empty = [str(c) for c in df.columns if missing_mask(df[c]).all()]
    report.untrimmed_names = [c for c in columns if c != c.strip()]
    return report


# --------------------------------------------------------------------------- #
# Data types
# --------------------------------------------------------------------------- #
@dataclass
class ColumnTypeInfo:
    """What a column's values look like."""

    column: str
    pandas_dtype: str
    inferred_type: str          # empty | integer | float | date | boolean | text
    non_missing: int
    unique_values: int
    numeric_ratio: float        # share of non-missing cells that parse as numbers
    date_ratio: float           # share that parse as dates (given formats)
    confidence: float           # share that fit the inferred type
    sample_values: list[str] = field(default_factory=list)

    @property
    def is_mixed(self) -> bool:
        """True when most, but not all, values fit the inferred type."""
        return self.inferred_type not in ("text", "empty") and self.confidence < 1.0


def inspect_column_types(
    df: pd.DataFrame,
    date_formats: Sequence[str] = DEFAULT_DATE_FORMATS,
    threshold: float = 0.9,
) -> dict[str, ColumnTypeInfo]:
    """Infer each column's type from its values.

    A text column is reported as numeric (or date, or boolean) when at least
    ``threshold`` of its non-missing values parse as that type.  The share
    that does *not* parse is visible as ``1 - confidence``.
    """
    out = {}
    for col in df.columns:
        s = df[col]
        present = present_mask(s)
        values = s[present]
        n = int(present.sum())
        info = ColumnTypeInfo(
            column=str(col), pandas_dtype=str(s.dtype), inferred_type="empty",
            non_missing=n, unique_values=int(values.astype(str).nunique()),
            numeric_ratio=0.0, date_ratio=0.0, confidence=0.0,
            sample_values=list(dict.fromkeys(values.astype(str)))[:3],
        )
        if n:
            nums = parse_numeric(values)
            info.numeric_ratio = round(float(nums.notna().mean()), 4)
            if pd.api.types.is_datetime64_any_dtype(s):
                info.date_ratio = 1.0
            else:
                info.date_ratio = round(float(parse_dates(values, date_formats).notna().mean()), 4)
            bool_ratio = float(values.astype(str).str.strip().str.lower()
                               .isin(_BOOLEAN_WORDS).mean())
            if pd.api.types.is_bool_dtype(s):
                info.inferred_type, info.confidence = "boolean", 1.0
            elif info.date_ratio >= threshold and info.date_ratio >= info.numeric_ratio:
                info.inferred_type, info.confidence = "date", info.date_ratio
            elif info.numeric_ratio >= threshold:
                parsed = nums.dropna()
                is_int = bool((parsed == parsed.round()).all())
                info.inferred_type = "integer" if is_int else "float"
                info.confidence = info.numeric_ratio
            elif bool_ratio >= threshold:
                info.inferred_type, info.confidence = "boolean", round(bool_ratio, 4)
            else:
                info.inferred_type, info.confidence = "text", 1.0
        out[str(col)] = info
    return out


# --------------------------------------------------------------------------- #
# Missing values and duplicates
# --------------------------------------------------------------------------- #
def detect_missing_values(df: pd.DataFrame) -> pd.DataFrame:
    """Per-column missing counts.

    ``missing`` counts empty cells (NaN / None); ``blank`` counts cells that
    hold only spaces, which look empty to a user but are not empty to pandas.
    """
    rows = []
    n = len(df)
    for col in df.columns:
        na = int(df[col].isna().sum())
        blank = int(blank_mask(df[col]).sum())
        rows.append({
            "column": str(col), "missing": na, "blank": blank,
            "total_missing": na + blank,
            "missing_percentage": round(100 * (na + blank) / n, 2) if n else 0.0,
        })
    return pd.DataFrame(rows, columns=["column", "missing", "blank", "total_missing",
                                       "missing_percentage"])


@dataclass
class DuplicateReport:
    """Exact duplicate rows (all compared columns identical)."""

    duplicate_rows: int               # rows that repeat an earlier row
    duplicate_groups: int             # distinct rows that appear more than once
    positions: list[int] = field(default_factory=list)  # 0-based, excluding first copies
    subset: list[str] | None = None


def detect_duplicate_rows(df: pd.DataFrame, subset: Sequence[str] | None = None) -> DuplicateReport:
    """Count rows identical to an earlier row (the first copy is not counted)."""
    if subset is not None:
        missing = [c for c in subset if c not in df.columns]
        if missing:
            raise KeyError(f"Columns not found for duplicate check: {', '.join(missing)}")
    if df.empty:
        return DuplicateReport(0, 0, [], list(subset) if subset else None)
    later = df.duplicated(subset=subset, keep="first")
    groups = df[df.duplicated(subset=subset, keep=False)]
    n_groups = int((~groups.duplicated(subset=subset, keep="first")).sum()) if len(groups) else 0
    return DuplicateReport(int(later.sum()), n_groups, _positions(later),
                           list(subset) if subset else None)


@dataclass
class RepeatedIdReport:
    """Rows whose ID already appeared earlier in the table."""

    id_column: str
    repeated_rows: int        # rows repeating an earlier ID (first occurrence not counted)
    repeated_ids: int         # distinct IDs that occur more than once
    exact_copies: int         # repeated rows identical to the first occurrence
    conflicting: int          # repeated rows whose other values differ
    missing_ids: int          # rows with no ID at all
    examples: list[str] = field(default_factory=list)
    positions: list[int] = field(default_factory=list)


def detect_repeated_ids(df: pd.DataFrame, id_column: str) -> RepeatedIdReport:
    """Find IDs used by more than one row, split into exact and conflicting copies."""
    if id_column not in df.columns:
        raise KeyError(f"ID column '{id_column}' was not found.")
    ids = df[id_column]
    has_id = present_mask(ids)
    key = ids.astype(str).str.strip().where(has_id)
    repeated = has_id & key.duplicated(keep="first")
    exact_dupes = df.duplicated(keep="first") & repeated
    n_repeated = int(repeated.sum())
    return RepeatedIdReport(
        id_column=id_column,
        repeated_rows=n_repeated,
        repeated_ids=int(key[repeated].nunique()),
        exact_copies=int(exact_dupes.sum()),
        conflicting=n_repeated - int(exact_dupes.sum()),
        missing_ids=int((~has_id).sum()),
        examples=_examples(key, repeated),
        positions=_positions(repeated),
    )


# --------------------------------------------------------------------------- #
# Invalid values
# --------------------------------------------------------------------------- #
@dataclass
class InvalidValueReport:
    """Invalid cells in one column: counts per rule, and example values."""

    column: str
    counts: dict[str, int] = field(default_factory=dict)
    examples: dict[str, list[str]] = field(default_factory=dict)
    positions: dict[str, list[int]] = field(default_factory=dict)
    rule: str = ""

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def _add(self, name: str, s: pd.Series, mask: pd.Series) -> None:
        self.counts[name] = int(mask.sum())
        if self.counts[name]:
            self.examples[name] = _examples(s, mask)
            self.positions[name] = _positions(mask)


def numeric_issue_masks(s: pd.Series, rule: NumericRule) -> tuple[pd.Series, dict[str, pd.Series]]:
    """Parsed values plus masks for non-numeric, range and integer problems."""
    parsed = rule.parse(s)
    masks = {"non_numeric": present_mask(s) & parsed.isna()}
    if rule.has_range:
        masks[rule.violation_label] = rule.range_violations(parsed)
    if rule.integer_only:
        masks["not_integer"] = rule.integer_violations(parsed)
    return parsed, masks


def detect_invalid_numeric(
    df: pd.DataFrame, rules: Mapping[str, NumericRule] | Sequence[str]
) -> dict[str, InvalidValueReport]:
    """Non-numeric cells, plus range / whole-number violations when a rule says so.

    ``rules`` maps columns to ``NumericRule``s; a plain list of column names
    only checks that values are numbers (no range is assumed).
    """
    rules = _as_rule_map(rules, NumericRule)
    out = {}
    for col, rule in rules.items():
        if col not in df.columns:
            continue
        report = InvalidValueReport(column=col, rule=rule.describe())
        _, masks = numeric_issue_masks(df[col], rule)
        for name, mask in masks.items():
            report._add(name, df[col], mask)
        out[col] = report
    return out


def date_issue_masks(s: pd.Series, rule: DateRule) -> tuple[pd.Series, dict[str, pd.Series]]:
    parsed = rule.parse(s)
    masks = {"invalid_date": present_mask(s) & parsed.isna()}
    if rule.has_range:
        masks["out_of_range_date"] = rule.range_violations(parsed)
    return parsed, masks


def detect_invalid_dates(
    df: pd.DataFrame, rules: Mapping[str, DateRule] | Sequence[str]
) -> dict[str, InvalidValueReport]:
    """Cells that are not valid dates in the accepted formats (or out of range)."""
    rules = _as_rule_map(rules, DateRule)
    out = {}
    for col, rule in rules.items():
        if col not in df.columns:
            continue
        report = InvalidValueReport(column=col, rule=rule.describe())
        _, masks = date_issue_masks(df[col], rule)
        for name, mask in masks.items():
            report._add(name, df[col], mask)
        out[col] = report
    return out


def detect_invalid_categories(
    df: pd.DataFrame, allowed: Mapping[str, Sequence[str]]
) -> dict[str, InvalidValueReport]:
    """Values not exactly in the allowed list (compared after trimming spaces).

    ``inconsistent_capitalization`` is the subset that only differs by case,
    which the cleaner can fix without any mapping.
    """
    out = {}
    for col, values in allowed.items():
        if col not in df.columns:
            continue
        s = df[col]
        text = s.astype(object).map(lambda v: v.strip() if isinstance(v, str) else v)
        present = present_mask(s)
        canonical = set(values)
        lower = {v.lower() for v in values}
        non_canonical = present & ~text.isin(canonical)
        case_only = non_canonical & text.map(
            lambda v: isinstance(v, str) and v.lower() in lower).astype(bool)
        report = InvalidValueReport(column=col, rule="one of: " + ", ".join(values))
        report._add("non_canonical", s, non_canonical)
        report._add("inconsistent_capitalization", s, case_only)
        out[col] = report
    return out


def detect_formatting_issues(df: pd.DataFrame, columns: Sequence[str] | None = None) -> dict[str, int]:
    """Leading / trailing whitespace per text column (columns with none omitted)."""
    cols = columns if columns is not None else [c for c in df.columns if is_text_series(df[c])]
    out = {}
    for col in cols:
        if col in df.columns:
            n = int(whitespace_mask(df[col]).sum())
            if n:
                out[str(col)] = n
    return out


def _numeric_values(df: pd.DataFrame, col: str, rules: Mapping[str, NumericRule]) -> pd.Series:
    rule = rules.get(col, NumericRule())
    parsed = rule.parse(df[col])
    return parsed.where(~rule.range_violations(parsed))


def detect_comparison_violations(
    df: pd.DataFrame,
    comparisons: Sequence[ColumnComparison],
    numeric_rules: Mapping[str, NumericRule] | None = None,
) -> dict[str, int]:
    """Rows breaking each cross-column rule (both values valid and present)."""
    rules = numeric_rules or {}
    out = {}
    for comp in comparisons:
        if comp.left in df.columns and comp.right in df.columns:
            mask = comp.violations(_numeric_values(df, comp.left, rules),
                                   _numeric_values(df, comp.right, rules))
            out[comp.name] = int(mask.sum())
    return out


def detect_calculation_mismatches(
    df: pd.DataFrame,
    calculations: Sequence[CalculatedColumn],
    numeric_rules: Mapping[str, NumericRule] | None = None,
) -> dict[str, int]:
    """Rows where a calculated column disagrees with its factors.

    Only rows whose factors are all valid numbers are checked.
    """
    rules = numeric_rules or {}
    out = {}
    for calc in calculations:
        needed = [calc.target, *calc.factors]
        if all(c in df.columns for c in needed):
            factors = {c: _numeric_values(df, c, rules) for c in calc.factors}
            target = parse_numeric(df[calc.target])
            out[calc.target] = int(calc.mismatches(target, calc.expected(factors)).sum())
    return out


def _as_rule_map(rules, rule_type):
    if isinstance(rules, Mapping):
        return dict(rules)
    return {c: rule_type() for c in rules}


# --------------------------------------------------------------------------- #
# Full validation
# --------------------------------------------------------------------------- #
@dataclass
class ValidationIssue:
    severity: str        # "error" | "warning" | "info"
    category: str
    message: str
    column: str | None = None
    count: int = 0


@dataclass
class ValidationSummary:
    """Everything ``validate_dataset`` found."""

    dataset_name: str
    row_count: int
    column_count: int
    columns: ColumnReport
    column_types: dict[str, ColumnTypeInfo]
    missing_values: pd.DataFrame
    duplicates: DuplicateReport
    repeated_ids: RepeatedIdReport | None
    invalid_values: dict[str, dict[str, int]]
    invalid_examples: dict[str, dict[str, list[str]]]
    formatting_issues: dict[str, dict[str, int]]
    comparison_violations: dict[str, int]
    issues: list[ValidationIssue]

    @property
    def is_valid(self) -> bool:
        """True when there are no errors (warnings are allowed)."""
        return not any(i.severity == "error" for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(i.severity == "error" for i in self.issues)

    @property
    def warning_count(self) -> int:
        return sum(i.severity == "warning" for i in self.issues)

    @property
    def missing_values_per_column(self) -> dict[str, int]:
        return dict(zip(self.missing_values["column"], self.missing_values["total_missing"]))

    def issues_frame(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(i) for i in self.issues],
                            columns=["severity", "category", "column", "count", "message"])

    def overview(self) -> dict:
        """Headline numbers for a summary sheet or dashboard."""
        return {
            "dataset": self.dataset_name,
            "rows": self.row_count,
            "columns": self.column_count,
            "missing_cells": int(self.missing_values["total_missing"].sum()),
            "duplicate_rows": self.duplicates.duplicate_rows,
            "repeated_ids": self.repeated_ids.repeated_rows if self.repeated_ids else None,
            "invalid_values": sum(sum(v.values()) for v in self.invalid_values.values()),
            "errors": self.error_count,
            "warnings": self.warning_count,
            "is_valid": self.is_valid,
        }

    def to_dict(self) -> dict:
        """JSON-friendly representation."""
        return {
            "overview": self.overview(),
            "columns": asdict(self.columns),
            "column_types": {k: asdict(v) for k, v in self.column_types.items()},
            "missing_values": self.missing_values.to_dict(orient="records"),
            "duplicates": asdict(self.duplicates),
            "repeated_ids": asdict(self.repeated_ids) if self.repeated_ids else None,
            "invalid_values": self.invalid_values,
            "invalid_examples": self.invalid_examples,
            "formatting_issues": self.formatting_issues,
            "comparison_violations": self.comparison_violations,
            "issues": [asdict(i) for i in self.issues],
        }


def validate_dataset(df: pd.DataFrame, schema: DatasetSchema | None = None) -> ValidationSummary:
    """Run every check and collect the results.

    Without a schema only generic checks run (columns, types, missing values,
    duplicates, whitespace).  With one, IDs, numbers, dates, categories and
    cross-column rules are checked too.  Checks on absent columns are skipped,
    so a file with missing columns is still fully reported.
    """
    schema = schema or DatasetSchema()
    issues: list[ValidationIssue] = []

    def issue(sev, cat, msg, col=None, n=0):
        issues.append(ValidationIssue(sev, cat, msg, col, int(n)))

    expected = schema.expected_columns or None
    columns = validate_columns(df, schema.required_columns, expected)
    for col in columns.missing_required:
        issue("error", "missing_column", f"Required column '{col}' is missing.", col)
    for col in columns.unexpected:
        issue("info", "unexpected_column", f"Column '{col}' is not part of the expected layout.", col)
    for col in columns.unnamed:
        issue("warning", "unnamed_column", f"A column has no header (shown as '{col}').", col)
    for col in columns.possible_duplicates:
        issue("warning", "duplicate_column_name",
              f"Column '{col}' looks like a repeated header that was renamed.", col)
    for col in columns.entirely_empty:
        issue("warning", "empty_column", f"Column '{col}' is completely empty.", col)
    for col in columns.untrimmed_names:
        issue("warning", "column_name_whitespace",
              f"Column name '{col}' has leading or trailing spaces.", col)
    if len(df) == 0:
        issue("error", "no_rows", "The dataset has no data rows.")

    date_formats = list(dict.fromkeys(
        [f for r in schema.date_columns.values() for f in r.formats] or DEFAULT_DATE_FORMATS))
    types = inspect_column_types(df, date_formats)
    for info in types.values():
        if info.is_mixed and info.column not in schema.numeric_columns \
                and info.column not in schema.date_columns:
            bad = info.non_missing - round(info.confidence * info.non_missing)
            issue("warning", "mixed_types",
                  f"Column '{info.column}' looks {info.inferred_type} but {bad} value(s) are not.",
                  info.column, bad)

    missing = detect_missing_values(df)
    for row in missing.itertuples(index=False):
        if row.total_missing and row.column not in columns.entirely_empty:
            extra = f" ({row.blank} contain only spaces)" if row.blank else ""
            issue("warning", "missing_values",
                  f"Column '{row.column}' has {row.total_missing} missing value(s){extra}.",
                  row.column, row.total_missing)

    duplicates = detect_duplicate_rows(df)
    if duplicates.duplicate_rows:
        issue("warning", "duplicate_rows",
              f"{duplicates.duplicate_rows} row(s) are exact copies of an earlier row.",
              None, duplicates.duplicate_rows)

    repeated = None
    if schema.id_column and schema.id_column in df.columns:
        repeated = detect_repeated_ids(df, schema.id_column)
        if repeated.repeated_rows:
            issue("warning", "repeated_ids",
                  f"{repeated.repeated_rows} row(s) reuse an earlier {schema.id_column} "
                  f"({repeated.conflicting} with different values).",
                  schema.id_column, repeated.repeated_rows)
        if repeated.missing_ids:
            issue("warning", "missing_ids",
                  f"{repeated.missing_ids} row(s) have no {schema.id_column}.",
                  schema.id_column, repeated.missing_ids)

    invalid: dict[str, dict[str, int]] = {}
    examples: dict[str, dict[str, list[str]]] = {}
    reports = {
        **detect_invalid_numeric(df, schema.numeric_columns),
        **detect_invalid_dates(df, schema.date_columns),
    }
    for col, rep in detect_invalid_categories(df, schema.allowed_values).items():
        if col in reports:  # a column can have both a type rule and a vocabulary
            reports[col].counts.update(rep.counts)
            reports[col].examples.update(rep.examples)
        else:
            reports[col] = rep
    for col, mismatches in detect_calculation_mismatches(
            df, schema.calculated_columns, schema.numeric_columns).items():
        reports.setdefault(col, InvalidValueReport(column=col)).counts["mismatch"] = mismatches
    for col, rep in reports.items():
        invalid[col] = dict(rep.counts)
        if rep.examples:
            examples[col] = dict(rep.examples)
        for name, n in rep.counts.items():
            if n and name != "inconsistent_capitalization":
                shown = ", ".join(repr(e) for e in rep.examples.get(name, [])[:3])
                issue("warning", f"invalid_{name}" if not name.startswith("invalid") else name,
                      f"Column '{col}' has {n} {name.replace('_', ' ')} value(s)"
                      + (f", e.g. {shown}" if shown else "") + ".", col, n)

    formatting: dict[str, dict[str, int]] = {}
    for col, n in detect_formatting_issues(df).items():
        formatting.setdefault(col, {})["leading_trailing_whitespace"] = n
        issue("info", "whitespace",
              f"Column '{col}' has {n} value(s) with extra spaces at the start or end.", col, n)
    for col, rep in reports.items():
        n = rep.counts.get("inconsistent_capitalization", 0)
        if n:
            formatting.setdefault(col, {})["inconsistent_capitalization"] = n
            issue("info", "capitalization",
                  f"Column '{col}' has {n} value(s) that differ from the standard "
                  "spelling only by capitalisation.", col, n)

    comparisons = detect_comparison_violations(df, schema.comparisons, schema.numeric_columns)
    for name, n in comparisons.items():
        if n:
            issue("warning", "rule_violation", f"{n} row(s) break the rule {name}.", None, n)

    return ValidationSummary(
        dataset_name=schema.name, row_count=int(len(df)), column_count=int(df.shape[1]),
        columns=columns, column_types=types, missing_values=missing,
        duplicates=duplicates, repeated_ids=repeated, invalid_values=invalid,
        invalid_examples=examples, formatting_issues=formatting,
        comparison_violations=comparisons, issues=issues,
    )
