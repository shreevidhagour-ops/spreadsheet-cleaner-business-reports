"""Plain-language explanations built from the engine's results.

Nothing here computes new statistics from raw data: every number comes from
a ``ValidationSummary``, ``QualityScore``, ``CleaningResult`` or
``BusinessSummary`` produced by the existing engine.  This module only turns
those results into findings, explanations and suggestions that a
non-technical user can act on.  It has no Streamlit import, so it is tested
directly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from src.data_analyzer import BusinessSummary
from src.data_cleaner import CleaningResult
from src.validators import ValidationSummary

# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
def fmt_compact(x, decimals: int = 2) -> str:
    """Short form for large numbers (3,900,900 -> '3.90M'); small ones in full."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    value = float(x)
    for size, suffix in ((1e9, "B"), (1e6, "M")):
        if abs(value) >= size:
            return f"{value / size:,.{decimals}f}{suffix}"
    if abs(value) >= 100_000:
        return f"{value / 1e3:,.{max(decimals - 1, 0)}f}K"
    return f"{value:,.{decimals}f}"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


# --------------------------------------------------------------------------- #
# Quality findings
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Finding:
    key: str
    severity: str          # "high", "medium" or "low"
    title: str
    count: int
    detail: str            # what was found, with the columns involved
    meaning: str           # why it matters, in plain language
    suggestion: str        # what to do about it in SmartSheet


SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
SEVERITY_LABEL = {"high": "High impact", "medium": "Medium impact", "low": "Low impact"}


def _columns_text(columns: list[str], limit: int = 4) -> str:
    shown = ", ".join(columns[:limit])
    return shown + (f" and {len(columns) - limit} more" if len(columns) > limit else "")


def _counts_by_column(summary: ValidationSummary, problems: set[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for col, counts in summary.invalid_values.items():
        n = sum(int(v) for k, v in counts.items() if k in problems and v)
        if n:
            out[col] = n
    return out


NUMBER_PROBLEMS = {"non_numeric", "non_positive", "negative", "out_of_range", "not_integer"}
DATE_PROBLEMS = {"invalid_date", "out_of_range_date"}


def quality_findings(summary: ValidationSummary) -> list[Finding]:
    """Every kind of problem the validators found, most serious first."""
    findings: list[Finding] = []

    missing = summary.missing_values
    with_missing = missing[missing["total_missing"] > 0]
    if len(with_missing):
        total = int(with_missing["total_missing"].sum())
        cols = with_missing.sort_values("total_missing", ascending=False)["column"].tolist()
        findings.append(Finding(
            "missing", "medium", "Empty cells", total,
            f"{plural(total, 'empty cell')} in {plural(len(cols), 'column')}: {_columns_text(cols)}.",
            "Empty cells leave gaps in totals and averages, and a record without a key value "
            "(such as a date or quantity) cannot be counted correctly.",
            "On Clean data, choose for each column whether to keep the gap, fill it with a value "
            "such as 'Unknown', or remove the row."))

    dup = summary.duplicates.duplicate_rows
    if dup:
        findings.append(Finding(
            "duplicates", "high", "Duplicate rows", int(dup),
            f"{plural(int(dup), 'row')} {'is an exact copy' if dup == 1 else 'are exact copies'} "
            "of an earlier row.",
            "Copied rows are counted twice, which inflates totals such as revenue, fees or stock.",
            "Keep 'Remove rows that are exact copies' switched on. The first copy is kept and "
            "every removed copy is listed with its row number."))

    rep = summary.repeated_ids
    if rep is not None and rep.repeated_rows:
        conflicting = int(rep.conflicting)
        if conflicting:
            findings.append(Finding(
                "repeated_ids", "high", f"Reused {rep.id_column} values", int(rep.repeated_rows),
                f"{plural(int(rep.repeated_rows), 'row')} reuse an earlier {rep.id_column}: "
                f"{rep.exact_copies:,} exact copies and {conflicting:,} with different details.",
                f"Each {rep.id_column} should identify one record. When two rows share an ID but "
                "disagree, it is unclear which one is correct.",
                "Review the conflicting rows under Duplicates and IDs, then use 'Remove rows that "
                "reuse an earlier ID' to keep the first record."))
        else:
            findings.append(Finding(
                "repeated_ids", "low", f"Reused {rep.id_column} values", int(rep.repeated_rows),
                f"{plural(int(rep.repeated_rows), 'row')} reuse an earlier {rep.id_column}, and "
                "every one is an exact copy of the earlier row.",
                f"Each {rep.id_column} should identify one record. Here the repeats carry no "
                "conflicting details, so nothing is lost by removing them.",
                "Removing exact duplicate rows also removes these repeats."))
    if rep is not None and rep.missing_ids:
        findings.append(Finding(
            "missing_ids", "medium", f"Rows without a {rep.id_column}", int(rep.missing_ids),
            f"{plural(int(rep.missing_ids), 'row')} have no {rep.id_column}.",
            "Records without an ID cannot be matched to other files or checked for duplicates.",
            f"Fill the missing {rep.id_column} values in your source file, or remove those rows "
            "on Clean data."))

    numbers = _counts_by_column(summary, NUMBER_PROBLEMS)
    if numbers:
        total = sum(numbers.values())
        findings.append(Finding(
            "invalid_numbers", "high", "Invalid numbers", total,
            f"{plural(total, 'value')} that are not valid numbers or break a range rule, in "
            f"{_columns_text(sorted(numbers, key=numbers.get, reverse=True))}.",
            "Text such as 'twelve', negative quantities or zero prices make calculations wrong "
            "or impossible.",
            "Convert the columns to numbers on Clean data and choose what happens to invalid "
            "values: leave them empty, remove the row, or keep the row and flag it."))

    dates = _counts_by_column(summary, DATE_PROBLEMS)
    if dates:
        total = sum(dates.values())
        findings.append(Finding(
            "invalid_dates", "high", "Unreadable dates", total,
            f"{plural(total, 'date')} could not be read or fall outside the allowed range, in "
            f"{_columns_text(sorted(dates))}.",
            "Dates such as '31/31/2025' or 'TBD' break monthly trends and period reports.",
            "Convert the columns to dates on Clean data and pick the date formats your file uses; "
            "nothing is guessed."))

    mismatch = _counts_by_column(summary, {"mismatch"})
    if mismatch:
        total = sum(mismatch.values())
        findings.append(Finding(
            "mismatch", "high", "Totals that do not add up", total,
            f"{plural(total, 'value')} in {_columns_text(sorted(mismatch))} do not match their "
            "calculation.",
            "A stored total that disagrees with quantity × price means reports would show the "
            "wrong figure.",
            "Switch on 'Recalculate when it is missing or wrong' on Clean data."))

    rules = {name: int(n) for name, n in summary.comparison_violations.items() if n}
    if rules:
        total = sum(rules.values())
        findings.append(Finding(
            "rules", "high", "Business rules broken", total,
            f"{plural(total, 'row')} break {_columns_text(sorted(rules))}.",
            "These rows contain values that cannot both be true, for example a fee paid that is "
            "larger than the fee charged.",
            "Apply the dataset's business rules on Clean data; the preview shows exactly which "
            "rows are affected."))

    categories = _counts_by_column(summary, {"non_canonical"})
    if categories:
        total = sum(categories.values())
        findings.append(Finding(
            "categories", "medium", "Inconsistent labels", total,
            f"{plural(total, 'value')} outside the standard list in "
            f"{_columns_text(sorted(categories, key=categories.get, reverse=True))}.",
            "The same thing written several ways ('Elec', 'electronics') splits one category "
            "into many in charts and summaries.",
            "Keep 'Correct known spellings and category names' on, and map any remaining labels "
            "yourself under Category names."))

    spaces = sum(int(v.get("leading_trailing_whitespace", 0))
                 for v in summary.formatting_issues.values())
    caps = sum(int(v.get("inconsistent_capitalization", 0))
               for v in summary.formatting_issues.values())
    if spaces or caps:
        parts = []
        if spaces:
            parts.append(f"{plural(spaces, 'value')} with extra spaces")
        if caps:
            parts.append(f"{plural(caps, 'value')} with unusual capitalisation")
        findings.append(Finding(
            "formatting", "low", "Formatting differences", spaces + caps,
            "; ".join(parts) + ".",
            "Hidden spaces and mixed capitals make identical values look different to filters, "
            "lookups and pivot tables.",
            "Keep 'Trim spaces' and spelling correction on; choose a capitalisation style for "
            "names if you want one."))

    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], -f.count))


def quality_verdict(overall: float | None, findings: list[Finding]) -> str:
    """One sentence summarising the data's condition."""
    if overall is None:
        return "There are no data rows to assess."
    if not findings:
        return "No problems were detected. The data is ready for analysis and reporting."
    high = sum(f.severity == "high" for f in findings)
    kinds = plural(len(findings), "kind")
    if overall >= 95:
        return f"The data is in good shape, with {kinds} of minor problem to tidy up."
    if high:
        return (f"SmartSheet found {kinds} of problem, {high} of them likely to change your "
                "totals. Cleaning is recommended before you report on this data.")
    return f"SmartSheet found {kinds} of problem. Cleaning will make reports more reliable."


# --------------------------------------------------------------------------- #
# Cleaning explanations
# --------------------------------------------------------------------------- #
OPERATION_LABELS = {
    "strip_whitespace": "Removed extra spaces",
    "blank_to_missing": "Marked space-only cells as empty",
    "map_categories": "Standardised category names",
    "canonical_spelling": "Corrected spelling and capitalisation",
    "capitalization": "Re-capitalised text",
    "remove_duplicate_rows": "Removed exact duplicate rows",
    "remove_repeated_ids": "Removed rows that reuse an ID",
    "convert_numeric": "Checked and converted numbers",
    "convert_dates": "Checked and converted dates",
    "check_rule": "Checked business rules",
    "missing_drop_row": "Removed rows missing a required value",
    "missing_fill_value": "Filled empty cells with a value",
    "missing_fill_mean": "Filled empty cells with the column average",
    "missing_fill_median": "Filled empty cells with the column median",
    "missing_fill_mode": "Filled empty cells with the most common value",
    "recalculate": "Recalculated totals",
}

REMOVAL_REASONS = {
    "remove_duplicate_rows": ("Exact copy of an earlier row",
                              "Every value matches a row higher up; the first copy was kept."),
    "remove_repeated_ids": ("Reuses an earlier ID",
                            "Another row with the same ID appears earlier; the first was kept."),
    "convert_numeric": ("Invalid number",
                        "A number could not be read or broke a range rule, and the chosen "
                        "action for invalid values is to remove the row."),
    "convert_dates": ("Unreadable date",
                      "A date could not be read with the chosen formats, and the chosen action "
                      "for invalid values is to remove the row."),
    "check_rule": ("Broke a business rule",
                   "Two values contradict each other, for example more paid than charged."),
    "missing_drop_row": ("Missing a required value",
                         "A column set to 'Remove the row' when empty had no value."),
}


def _label(name: str) -> str:
    return OPERATION_LABELS.get(name, name.replace("_", " ").capitalize())


def operation_summary(result: CleaningResult) -> pd.DataFrame:
    """Cleaning steps grouped by what they did, with the columns involved."""
    frame = result.steps_frame()
    columns = ["What SmartSheet did", "Columns", "Cells changed", "Rows removed"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    frame = frame.assign(label=frame["name"].map(_label))
    rows = []
    for label, part in frame.groupby("label", sort=False):
        cols = [str(c) for c in part["column"].dropna().unique()]
        changed, removed = int(part["cells_changed"].sum()), int(part["rows_removed"].sum())
        if not changed and not removed:
            continue
        rows.append({"What SmartSheet did": label, "Columns": ", ".join(cols) or "All columns",
                     "Cells changed": changed, "Rows removed": removed})
    return pd.DataFrame(rows, columns=columns)


def removal_reasons(result: CleaningResult) -> pd.DataFrame:
    """Removed rows counted by reason, with a plain-language explanation."""
    columns = ["Reason", "Rows removed", "What it means"]
    removed = result.removed_rows
    if removed.empty:
        return pd.DataFrame(columns=columns)
    counts = removed["removed_by_step"].value_counts()
    rows = []
    for step, n in counts.items():
        title, text = REMOVAL_REASONS.get(step, (_label(step), "Removed by this cleaning step."))
        rows.append({"Reason": title, "Rows removed": int(n), "What it means": text})
    return pd.DataFrame(rows, columns=columns)


@dataclass(frozen=True)
class Snapshot:
    """Headline counts for one version of the data."""

    rows: int
    missing_cells: int
    duplicate_rows: int
    repeated_ids: int | None
    invalid_values: int
    score: float | None


def snapshot(summary: ValidationSummary, score: float | None) -> Snapshot:
    invalid = sum(int(v) for counts in summary.invalid_values.values()
                  for k, v in counts.items() if v and k != "inconsistent_capitalization")
    rep = summary.repeated_ids
    return Snapshot(rows=int(summary.row_count),
                    missing_cells=int(summary.missing_values["total_missing"].sum()),
                    duplicate_rows=int(summary.duplicates.duplicate_rows),
                    repeated_ids=int(rep.repeated_rows) if rep is not None else None,
                    invalid_values=invalid, score=score)


def comparison_table(before: Snapshot, after: Snapshot) -> pd.DataFrame:
    """Before / after table of the headline counts."""
    def fmt(v, pct=False):
        if v is None:
            return "—"
        return f"{v:.1f}" if pct else f"{v:,}"

    def change(a, b, pct=False):
        if a is None or b is None:
            return "—"
        d = b - a
        if d == 0:
            return "No change"
        return (f"{d:+.1f}" if pct else f"{d:+,}")

    rows = [("Rows", before.rows, after.rows, False),
            ("Empty cells", before.missing_cells, after.missing_cells, False),
            ("Duplicate rows", before.duplicate_rows, after.duplicate_rows, False),
            ("Rows reusing an ID", before.repeated_ids, after.repeated_ids, False),
            ("Invalid values", before.invalid_values, after.invalid_values, False),
            ("Data-quality score (out of 100)", before.score, after.score, True)]
    return pd.DataFrame([{"Measure": name, "Before": fmt(a, pct), "After cleaning": fmt(b, pct),
                          "Change": change(a, b, pct)} for name, a, b, pct in rows])


# --------------------------------------------------------------------------- #
# Business takeaways
# --------------------------------------------------------------------------- #
PLACEHOLDER_LABELS = {"unknown", "", "nan", "none"}


def _rows(table: pd.DataFrame | None, value: str) -> pd.DataFrame | None:
    """Rows with a value, leaving out placeholder labels such as 'Unknown'
    (a fill value for empty cells, not a real category)."""
    if table is None or table.empty or value not in table:
        return None
    t = table.dropna(subset=[value])
    label = t.columns[0]
    t = t[~t[label].astype(str).str.strip().str.lower().isin(PLACEHOLDER_LABELS)]
    return None if t.empty else t


def _top(table: pd.DataFrame | None, value: str) -> pd.Series | None:
    t = _rows(table, value)
    return None if t is None else t.loc[t[value].idxmax()]


def _bottom(table: pd.DataFrame | None, value: str) -> pd.Series | None:
    t = _rows(table, value)
    return None if t is None else t.loc[t[value].idxmin()]


def business_takeaways(preset_key: str | None, summary: BusinessSummary | None) -> list[str]:
    """Short sentences that read the business summary for the user.

    Each sentence restates a figure already in the summary; a sentence is
    skipped when its figure is not available.
    """
    if summary is None or not preset_key:
        return []
    m, t = summary.metrics, summary.tables
    out: list[str] = []
    if preset_key == "retail":
        cat = _top(t.get("revenue_by_category"), "revenue")
        if cat is not None:
            out.append(f"{cat['category']} is the largest category, with "
                       f"{cat['revenue_share_percentage']:.1f}% of revenue "
                       f"({cat['revenue']:,.2f}).")
        month = _top(t.get("revenue_by_month"), "revenue")
        low = _bottom(t.get("revenue_by_month"), "revenue")
        if month is not None and low is not None and month["month"] != low["month"]:
            out.append(f"The strongest month was {month['month']} ({month['revenue']:,.2f}); "
                       f"the weakest was {low['month']} ({low['revenue']:,.2f}).")
        product = _top(t.get("top_products"), "quantity")
        if product is not None:
            out.append(f"{product['product']} sold the most units ({int(product['quantity']):,}).")
        if m.get("top_city_by_revenue"):
            out.append(f"{m['top_city_by_revenue']} is the top city by revenue.")
    elif preset_key == "students":
        low_key = next((k for k in m if k.startswith("low_attendance_count_below_")), None)
        if low_key and m.get(low_key) is not None:
            threshold = low_key.rsplit("_", 1)[-1]
            out.append(f"{plural(int(m[low_key]), 'student')} attend less than {threshold}% of "
                       "classes.")
        cls = _bottom(t.get("by_class"), "average_attendance")
        if cls is not None:
            out.append(f"{cls['class']} has the lowest average attendance "
                       f"({cls['average_attendance']:.1f}%).")
        if m.get("total_fee_outstanding") is not None:
            owing = t.get("outstanding_fees")
            who = f" across {plural(len(owing), 'student')}" if owing is not None else ""
            out.append(f"{m['total_fee_outstanding']:,.2f} in fees is still outstanding{who}; "
                       f"{m['collection_rate_percentage']:.1f}% of fees billed has been collected.")
        worst = _bottom(t.get("by_class"), "collection_rate_percentage")
        if worst is not None:
            out.append(f"{worst['class']} has the lowest fee collection rate "
                       f"({worst['collection_rate_percentage']:.1f}%).")
    elif preset_key == "inventory":
        reorder = m.get("items_at_or_below_reorder_level")
        if reorder is not None:
            out.append(f"{plural(int(reorder), 'product')} at or below the reorder level; "
                       f"{plural(int(m.get('items_out_of_stock') or 0), 'product')} out of stock.")
        cat = _top(t.get("by_category"), "value_at_cost")
        if cat is not None and m.get("inventory_value_at_cost"):
            share = 100 * cat["value_at_cost"] / m["inventory_value_at_cost"]
            out.append(f"{cat['category']} holds the most stock value: {cat['value_at_cost']:,.2f} "
                       f"at cost ({share:.1f}% of the total).")
        margin = _bottom(t.get("by_category"), "average_margin_percentage")
        if margin is not None:
            out.append(f"{margin['category']} has the lowest average margin "
                       f"({margin['average_margin_percentage']:.1f}%).")
        if m.get("items_missing_reorder_level"):
            out.append(f"{plural(int(m['items_missing_reorder_level']), 'product')} have no "
                       "reorder level, so they cannot trigger a reorder alert.")
    return out


# --------------------------------------------------------------------------- #
# Guided workflow
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class WorkflowStep:
    key: str
    title: str
    page: str


WORKFLOW = (
    WorkflowStep("upload", "Upload spreadsheet", "upload"),
    WorkflowStep("review", "Review issues", "quality"),
    WorkflowStep("preview", "Preview cleaning", "cleaning"),
    WorkflowStep("apply", "Apply corrections", "cleaning"),
    WorkflowStep("insights", "Explore insights", "analysis"),
    WorkflowStep("report", "Download report", "reports"),
)


def completed_steps(*, has_dataset: bool, visited: set[str], has_preview: bool,
                    is_cleaned: bool) -> set[str]:
    """Which workflow steps are done, from facts about the session."""
    if not has_dataset:
        return set()
    done = {"upload"} | (visited & {"review", "insights", "report"})
    if has_preview or is_cleaned:
        done.add("preview")
    if is_cleaned:
        done.add("apply")
    return done


def next_step(done: set[str]) -> WorkflowStep:
    """The first step not yet done (the last step once everything is done)."""
    return next((s for s in WORKFLOW if s.key not in done), WORKFLOW[-1])
