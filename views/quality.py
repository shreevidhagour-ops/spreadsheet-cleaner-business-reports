"""Data quality: score, missing values, duplicates, invalid values and issues."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts, insights
from components import services as S
from components import state
from components import ui

ui.page_header("Review issues", "What is wrong with the data, why it matters and how to fix "
               "it. Nothing is changed on this page.", eyebrow="Step 2 of 6", step="review")
ds = ui.require_dataset("check its quality")
state.mark_step(ds, "review")
ui.dataset_banner(ds)

which = ui.version_picker(ds, "quality_version", "Check")
summary = S.validation_for(ds, which)
score = S.quality_for(ds, which)
df = ds.original if which == "original" else ds.cleaning.cleaned
if which == "cleaned":
    placeholders = S.placeholder_values(ds)
    if placeholders:
        st.caption("Placeholder values you chose for empty cells ("
                   + ", ".join(f"'{v}' in {c}" for c, v in placeholders.items())
                   + ") are accepted as valid.")

# --------------------------------------------------------------------------- #
# Score
# --------------------------------------------------------------------------- #
findings = insights.quality_findings(summary)
score_col, dims_col = st.columns([1, 2], gap="large")
with score_col:
    with st.container(border=True):
        st.markdown('<div class="ss-card-label">Data-quality score</div>', unsafe_allow_html=True)
        ui.quality_meter(score.overall, score.grade)
        if score.total_rows:
            st.caption(f"{S.fmt_int(score.clean_rows)} of {S.fmt_int(score.total_rows)} rows "
                       "have no detected problem.")
        for note in score.notes:
            st.caption(note)
with dims_col:
    with st.container(border=True):
        st.markdown('<div class="ss-card-label">In short</div>', unsafe_allow_html=True)
        st.markdown(f'<p class="ss-verdict">{ui.esc(insights.quality_verdict(score.overall, findings))}'
                    "</p>", unsafe_allow_html=True)
        if score.dimensions:
            ui.chart(charts.score_bars([d.name for d in score.dimensions],
                                       [d.score for d in score.dimensions],
                                       affected=[d.affected for d in score.dimensions]),
                     key="score_dims")

with st.expander("How is the score calculated?"):
    st.markdown(
        "The score is the **percentage of rows with no detected problem**. A row counts as "
        "clean only if it passes all four checks below; a row with several problems counts "
        "once. The score is never higher than the lowest dimension.\n\n"
        "Grades: 95 and above *Excellent*, 85 and above *Good*, 70 and above *Fair*, "
        "otherwise *Needs attention*.")
    ui.table(pd.DataFrame([{
        "Dimension": d.name, "What passes": d.description,
        "Rows with problems": d.affected if d.score is not None else None,
        "Rows checked": d.total if d.score is not None else None,
        "Score": f"{d.score:.1f}%" if d.score is not None else "Not checked",
    } for d in score.dimensions]))

# --------------------------------------------------------------------------- #
# Headline counts
# --------------------------------------------------------------------------- #
invalid_table = S.invalid_values_table(summary)
date_issues = invalid_table[invalid_table["problem_key"].isin(["invalid_date", "out_of_range_date"])]
category_issues = invalid_table[invalid_table["problem_key"] == "non_canonical"]
numeric_issues = invalid_table[~invalid_table.index.isin(date_issues.index)
                               & ~invalid_table.index.isin(category_issues.index)]
missing = summary.missing_values
repeated = summary.repeated_ids

ui.metric_cards([
    ("Missing values", S.fmt_int(int(missing["total_missing"].sum())),
     f"in {int((missing['total_missing'] > 0).sum())} column(s)"),
    ("Duplicate rows", S.fmt_int(summary.duplicates.duplicate_rows), "exact copies"),
    ("Repeated IDs", S.fmt_int(repeated.repeated_rows) if repeated else "—",
     f"in {repeated.id_column}" if repeated else "no ID column for this type"),
    ("Invalid values", S.fmt_int(int(numeric_issues["Count"].sum()) + int(date_issues["Count"].sum())),
     "numbers and dates"),
    ("Unexpected categories", S.fmt_int(int(category_issues["Count"].sum())), "outside the known list"),
])

tabs = st.tabs([f"What we found ({len(findings)})", "Missing values", "Duplicates and IDs",
                "Invalid values", "Categories", f"All issues ({len(summary.issues)})"])

with tabs[0]:
    if not findings:
        st.success("No problems were detected. The data is ready for analysis and reporting.")
    else:
        st.caption("Each card explains a kind of problem in plain language and the fix on the "
                   "Clean data page. High-impact problems can change totals and counts.")
        ui.finding_cards(findings)
tabs = tabs[1:]

with tabs[0]:
    with_missing = missing[missing["total_missing"] > 0]
    if with_missing.empty:
        st.success("No missing or blank cells.")
    else:
        ui.chart(charts.ranked_bars(
            with_missing["column"], with_missing["total_missing"], value_label="Missing cells",
            extra={"Share of rows": [f"{p:.1f}%" for p in with_missing["missing_percentage"]],
                   "Blank (spaces only)": with_missing["blank"]}), key="missing_chart")
        ui.table(with_missing.rename(columns={
            "column": "Column", "missing": "Empty", "blank": "Spaces only",
            "total_missing": "Total missing", "missing_percentage": "% of rows"}),
            column_config={"% of rows": st.column_config.NumberColumn(format="%.2f%%")})

with tabs[1]:
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("##### Exact duplicate rows")
        dup = summary.duplicates
        if dup.duplicate_rows == 0:
            st.success("No row is an exact copy of another.")
        else:
            st.write(f"**{S.fmt_int(dup.duplicate_rows)}** rows repeat an earlier row "
                     f"({S.fmt_int(dup.duplicate_groups)} distinct rows are copied).")
            sample = df.iloc[dup.positions[:50]].copy()
            sample.insert(0, "Spreadsheet row", [p + 2 for p in dup.positions[:50]])
            st.caption("Repeated copies (first 50). Row numbers count the header as row 1.")
            ui.table(sample, height=300)
    with right:
        st.markdown("##### Repeated IDs")
        if repeated is None:
            st.info("This dataset type has no ID column. Choose a dataset type on the Upload "
                    "page to check IDs.")
        elif repeated.repeated_rows == 0:
            st.success(f"Every {repeated.id_column} is unique.")
        else:
            st.write(f"**{S.fmt_int(repeated.repeated_rows)}** rows reuse an earlier "
                     f"{repeated.id_column}: {S.fmt_int(repeated.exact_copies)} are exact copies "
                     f"and **{S.fmt_int(repeated.conflicting)}** have different values.")
            sample = df.iloc[repeated.positions[:50]].copy()
            sample.insert(0, "Spreadsheet row", [p + 2 for p in repeated.positions[:50]])
            ui.table(sample, height=300)
        if repeated is not None and repeated.missing_ids:
            st.warning(f"{S.fmt_int(repeated.missing_ids)} rows have no {repeated.id_column}.")

with tabs[2]:
    if not len(numeric_issues) and not len(date_issues):
        st.success("No invalid numbers or dates were found." if ds.preset_key or which == "cleaned"
                   else "No invalid values found. Without a dataset type, only generic checks "
                        "run; choose a type on the Upload page to check numbers and dates.")
    for title, part, key in (("Invalid numbers and calculations", numeric_issues, "num"),
                             ("Invalid dates", date_issues, "date")):
        if len(part):
            st.markdown(f"##### {title}")
            pivot = part.pivot_table(index="Column", columns="Problem", values="Count",
                                     aggfunc="sum", fill_value=0)
            pivot = pivot.loc[pivot.sum(axis=1).sort_values(ascending=False).index]
            ui.chart(charts.stacked_bars(pivot.index, {c: pivot[c].tolist() for c in pivot.columns},
                                         value_label="Invalid cells"), key=f"invalid_{key}")
            ui.table(part.drop(columns="problem_key"))
    rules = summary.comparison_violations
    if any(rules.values()):
        st.markdown("##### Rule checks")
        ui.table(pd.DataFrame({"Rule": list(rules), "Rows breaking it": list(rules.values())}))

with tabs[3]:
    if category_issues.empty:
        st.success("Every category value matches the known list." if ds.preset_key
                   else "No category lists apply to a generic dataset.")
    else:
        ui.chart(charts.ranked_bars(category_issues["Column"], category_issues["Count"],
                                    value_label="Unexpected values"), key="categories_chart")
        ui.table(category_issues.drop(columns=["problem_key", "Problem"]))
        st.caption("Values that differ only by capitalisation or spacing, or that have a known "
                   "alternative spelling, can be corrected on the Data cleaning page.")
    if summary.formatting_issues:
        st.markdown("##### Formatting")
        ui.table(pd.DataFrame([
            {"Column": c, "Extra spaces": v.get("leading_trailing_whitespace", 0),
             "Capitalisation differs": v.get("inconsistent_capitalization", 0)}
            for c, v in summary.formatting_issues.items()]))

with tabs[4]:
    issues = summary.issues_frame()
    if issues.empty:
        st.success("No issues found.")
    else:
        severities = ["error", "warning", "info"]
        counts = issues["severity"].value_counts()
        st.markdown(" &nbsp; ".join(f"{ui.severity_badge(s)} {int(counts.get(s, 0))}"
                                    for s in severities), unsafe_allow_html=True)
        chosen = st.multiselect("Show", severities, format_func=lambda s: s.capitalize(),
                                key=state.remember(state.widget_key(ds, "issue_filter"),
                                                   severities))
        shown = issues[issues["severity"].isin(chosen)].copy()
        shown["severity"] = shown["severity"].str.capitalize()
        ui.table(shown.rename(columns={"severity": "Severity", "category": "Check",
                                       "column": "Column", "count": "Count",
                                       "message": "Details"})[
            ["Severity", "Details", "Column", "Count", "Check"]], height=420)

st.write("")
if st.button("Continue: clean the data", type="primary", icon=":material/arrow_forward:"):
    ui.go_to("cleaning")
