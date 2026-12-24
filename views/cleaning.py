"""Data cleaning: choose operations, preview the effect, then apply or reset.

The original upload is never modified.  "Preview" cleans a copy and shows
exactly what would change; "Apply" keeps that copy as the cleaned version;
"Reset" discards it.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components import insights, product
from components import services as S
from components import state, ui
from src.data_cleaner import CleaningConfigError
from src.presets import get_preset
from src.schema import is_text_series

_current = state.get_dataset()
ui.page_header("Clean data", "Choose what to fix, preview the result, then apply it. "
               "Your original data is never changed, and you can reset at any time.",
               eyebrow="Steps 3 and 4 of 6",
               step="apply" if _current is not None and (_current.preview is not None
                                                         or _current.is_cleaned) else "preview")
ds = ui.require_dataset("clean it")
ui.dataset_banner(ds)

if ds.options is None:
    ds.options = S.default_options(ds)
opts = ds.options
df = ds.original
columns = list(df.columns)
text_columns = [c for c in columns if is_text_series(df[c])]
preset = get_preset(ds.preset_key) if ds.preset_key else None


def K(name: str) -> str:
    return state.widget_key(ds, name)


def bound_checkbox(label: str, attr: str, help: str | None = None) -> None:
    setattr(opts, attr, st.checkbox(label, key=state.restore(K(attr), getattr(opts, attr)),
                                    help=help))


def bound_multiselect(label: str, attr: str, choices: list, **kwargs) -> None:
    current = [c for c in getattr(opts, attr) if c in choices]
    setattr(opts, attr, st.multiselect(label, choices, key=state.restore(K(attr), current),
                                       **kwargs))


# --------------------------------------------------------------------------- #
# Status
# --------------------------------------------------------------------------- #
if ds.is_cleaned:
    res = ds.cleaning
    with st.container(border=True):
        a, b = st.columns([4, 1])
        with a:
            st.markdown(f"##### Cleaning applied at {ds.cleaned_at:%H:%M}")
            st.caption("Analysis and exports now use the cleaned data. The original upload is "
                       "kept unchanged.")
        with b:
            if st.button("Reset to original", icon=":material/undo:", width="stretch"):
                S.reset_cleaning(ds)
                state.log_activity("Reset to the original data")
                state.flash("Cleaning was discarded. You are back to the original data.", "info")
                st.rerun()
        ui.metric_cards([
            ("Original rows", S.fmt_int(res.original_shape[0]), ""),
            ("Cleaned rows", S.fmt_int(len(res.cleaned)), ""),
            ("Rows removed", S.fmt_int(res.rows_removed), "each one listed in the report"),
            ("Cells changed", S.fmt_int(res.cells_changed), ""),
        ])
        with st.expander("Before and after", icon=":material/compare_arrows:"):
            after = insights.snapshot(S.validation_for(ds, "cleaned"),
                                      S.quality_for(ds, "cleaned").overall)
            ui.table(insights.comparison_table(product.original_snapshot(ds), after))

top_l, top_r = st.columns([3, 1])
with top_l:
    st.markdown(f"##### Cleaning settings")
    st.caption(f"Recommended settings for **{ds.preset_label}** are pre-selected. "
               "Change anything you like; nothing happens until you preview and apply.")
with top_r:
    if st.button("Restore recommended", icon=":material/restart_alt:", width="stretch"):
        ds.options = S.default_options(ds)
        ds.preview = ds.preview_signature = None
        state.forget(state.widget_key(ds, ""))
        st.rerun()

# --------------------------------------------------------------------------- #
# Options
# --------------------------------------------------------------------------- #
with st.expander("Text and spelling", expanded=True, icon=":material/text_fields:"):
    c1, c2 = st.columns(2)
    with c1:
        bound_checkbox("Trim spaces at the start and end of text", "strip_whitespace")
    with c2:
        bound_checkbox("Treat cells that contain only spaces as empty", "blank_as_missing")
    if preset:
        vocab_cols = sorted(set(preset.cleaning.category_mappings) | set(preset.cleaning.canonical_values))
        bound_checkbox(f"Correct known spellings and category names ({', '.join(vocab_cols)})",
                       "use_preset_vocabulary",
                       help="Uses the standard spellings of the dataset type. For example "
                            "'elec' or 'ELECTRONICS' becomes 'Electronics'. Values that are not "
                            "recognised are left as they are and reported.")
        if opts.use_preset_vocabulary and preset.cleaning.category_mappings:
            with st.popover("See the known alternative spellings"):
                rows = [{"Column": c, "Written as": k, "Becomes": v}
                        for c, m in preset.cleaning.category_mappings.items() for k, v in m.items()]
                ui.table(pd.DataFrame(rows), height=320)

    st.markdown("**Standardise capitalisation**")
    cap_cols = [c for c in opts.capitalization if c in text_columns]
    chosen = st.multiselect("Columns to re-capitalise", text_columns,
                            key=state.restore(K("cap_columns"), cap_cols),
                            placeholder="None selected")
    new_caps = {}
    if chosen:
        grid = st.columns(min(3, len(chosen)))
        modes = list(S.CAPITALIZATION_LABELS)
        for i, col in enumerate(chosen):
            with grid[i % len(grid)]:
                mode = opts.capitalization.get(col, "title")
                new_caps[col] = st.selectbox(f"Style for {col}", modes,
                                             format_func=S.CAPITALIZATION_LABELS.get,
                                             key=state.restore(K(f"cap_{col}"), mode))
    opts.capitalization = new_caps

with st.expander("Duplicates", expanded=True, icon=":material/content_copy:"):
    bound_checkbox("Remove rows that are exact copies of an earlier row (keep the first)",
                   "remove_duplicates")
    c1, c2 = st.columns([2, 1])
    with c1:
        bound_checkbox("Remove rows that reuse an earlier ID (keep the first)", "remove_repeated_ids",
                       help="Useful when each record should appear once, such as one row per "
                            "student or product.")
    with c2:
        id_choices = columns
        current_id = opts.id_column if opts.id_column in id_choices else None
        opts.id_column = st.selectbox("ID column", id_choices,
                                      key=state.restore(K("id_column"), current_id),
                                      placeholder="Choose a column",
                                      disabled=not opts.remove_repeated_ids)
    if opts.remove_repeated_ids and not opts.id_column:
        st.warning("Choose the ID column, or untick the option.")

with st.expander("Category names", icon=":material/label:"):
    st.caption("Map inconsistent labels to one name. Only the values you fill in are changed.")
    if not text_columns:
        st.info("There are no text columns.")
    else:
        map_col = st.selectbox("Column", text_columns, key=state.remember(
            K("map_column"), next(iter(opts.custom_mappings), text_columns[0]),
            valid=lambda v: v in text_columns))
        values = S.distinct_values(df, map_col)
        existing = opts.custom_mappings.get(map_col, {})
        values["Change to"] = pd.Series(
            [existing.get(v, "") for v in values["Current value"]], index=values.index, dtype=object)
        edited = st.data_editor(
            values, key=K(f"map_editor_{map_col}"), hide_index=True, width="stretch",
            num_rows="fixed", height=min(38 * (len(values) + 1) + 4, 360),
            disabled=["Current value", "Rows"],
            column_config={"Change to": st.column_config.TextColumn(
                "Change to", help="Leave empty to keep the value as it is.")})
        mapping = {str(r["Current value"]): str(r["Change to"]).strip()
                   for _, r in edited.iterrows()
                   if pd.notna(r["Change to"]) and str(r["Change to"]).strip()}
        if mapping:
            opts.custom_mappings[map_col] = mapping
        else:
            opts.custom_mappings.pop(map_col, None)
        if len(values) == 60:
            st.caption("Showing the 60 most common values.")
        if opts.custom_mappings:
            st.markdown("**Your mappings:** " + "; ".join(
                f"{c}: {len(m)} value(s)" for c, m in opts.custom_mappings.items()))

with st.expander("Numbers and dates", expanded=True, icon=":material/pin:"):
    bound_multiselect("Convert to numbers", "numeric_columns", columns, placeholder="None selected",
                      help="Values such as '1,299' or 'TBD' are not numbers and are treated as "
                           "invalid; nothing is guessed.")
    date_choices = [c for c in columns if c not in opts.numeric_columns]
    bound_multiselect("Convert to dates", "date_columns", date_choices, placeholder="None selected")
    if opts.date_columns:
        fmt_keys = list(S.DATE_FORMAT_CHOICES)
        bound_multiselect("Accepted date formats (tried in this order)", "date_formats", fmt_keys,
                          format_func=S.DATE_FORMAT_CHOICES.get)
        if not opts.date_formats:
            st.warning("Choose at least one date format.")
        if {"%d/%m/%Y", "%m/%d/%Y"} <= set(opts.date_formats):
            st.warning("Both day/month and month/day are selected. A date such as 03/04/2025 "
                       "will be read with whichever format is listed first.")
    actions = list(S.INVALID_ACTION_LABELS)
    opts.invalid_action = st.radio(
        "When a value is not a valid number or date", actions,
        format_func=S.INVALID_ACTION_LABELS.get, horizontal=True,
        key=state.restore(K("invalid_action"), opts.invalid_action))
    if preset:
        rules = preset.schema.numeric_columns
        described = "; ".join(f"{c} {r.describe()}" for c, r in rules.items() if r.has_range)
        comps = [c.name for c in preset.cleaning.comparisons]
        bound_checkbox(f"Apply {ds.preset_label.lower()} business rules", "use_preset_rules",
                       help="Rules: " + described + ("; " + "; ".join(comps) if comps else "")
                       + ". Each rule also sets how its invalid values are handled.")
        if opts.use_preset_rules:
            st.caption("Business rules: " + described + (". Rows must satisfy " + ", ".join(comps)
                                                         if comps else "") + ".")
        if preset.cleaning.calculated_columns:
            calc = preset.cleaning.calculated_columns[0]
            bound_checkbox(f"Recalculate {calc.target} when it is missing or wrong ({calc.name})",
                           "recalculate")
    else:
        st.caption("No range rules apply to a generic dataset, so zero and negative numbers are "
                   "kept as valid values.")

with st.expander("Missing values", expanded=True, icon=":material/check_box_outline_blank:"):
    missing_counts = S.validation_for(ds, "original").missing_values_per_column
    labels = S.MISSING_STRATEGY_LABELS
    base = pd.DataFrame({
        "Column": columns,
        "Missing cells": [missing_counts.get(c, 0) for c in columns],
        "Action": [labels[opts.missing_rules.get(c, ("keep", None))[0]] for c in columns],
        "Fill value": [str(opts.missing_rules.get(c, ("keep", None))[1] or "") for c in columns],
    })
    only_missing = st.toggle("Only show columns with missing values",
                             key=state.remember(K("only_missing"), True))
    view = base[base["Missing cells"] > 0] if only_missing else base
    if view.empty:
        st.success("No column has missing values.")
    else:
        edited = st.data_editor(
            view, key=K(f"missing_editor_{only_missing}"), hide_index=True, width="stretch",
            num_rows="fixed", disabled=["Column", "Missing cells"],
            column_config={
                "Action": st.column_config.SelectboxColumn("Action", options=list(labels.values()),
                                                           required=True),
                "Fill value": st.column_config.TextColumn(
                    "Fill value", help="Used only with 'Fill with a value'."),
            })
        reverse = {v: k for k, v in labels.items()}
        for _, row in edited.iterrows():
            strategy = reverse.get(row["Action"], "keep")
            if strategy == "keep":
                opts.missing_rules.pop(row["Column"], None)
            else:
                fill = row["Fill value"] if strategy == "fill_value" else None
                opts.missing_rules[row["Column"]] = (strategy, fill if fill else None)
        st.caption("Mean and median need a column converted to numbers. Removing rows with a "
                   "missing value is reported row by row in the preview.")

# --------------------------------------------------------------------------- #
# Preview and apply
# --------------------------------------------------------------------------- #
st.write("")
signature = opts.signature()
p1, p2, _ = st.columns([1, 1, 2])
with p1:
    preview_clicked = st.button("Preview cleaning", type="primary", icon=":material/visibility:",
                                width="stretch")
if preview_clicked:
    try:
        with st.spinner("Cleaning a copy of your data..."):
            ds.preview = S.run_cleaning(ds, opts)
        ds.preview_signature = signature
    except (S.ServiceError, CleaningConfigError) as exc:
        ds.preview = ds.preview_signature = None
        st.error(str(exc))

preview = ds.preview
is_current = preview is not None and ds.preview_signature == signature
with p2:
    apply_clicked = st.button("Apply cleaning", icon=":material/check:", width="stretch",
                              disabled=not is_current,
                              help="Keep the previewed result as the cleaned data.")
if apply_clicked and is_current:
    S.apply_preview(ds)
    state.log_activity(f"Applied cleaning: {S.fmt_int(len(preview.cleaned))} rows kept, "
                       f"{S.fmt_int(preview.rows_removed)} removed, "
                       f"{S.fmt_int(preview.cells_changed)} cells changed")
    state.flash("Cleaning applied. Analysis and exports now use the cleaned data.")
    st.rerun()

if preview is not None and not is_current:
    st.info("The settings changed since the last preview. Preview again before applying.")

if preview is not None and is_current:
    check_key = f"preview_check:{signature}"
    if check_key not in ds._cache:
        ds._cache[check_key] = product.preview_check(ds, preview, opts)
    before, after = product.original_snapshot(ds), ds._cache[check_key]
    with st.container(border=True):
        st.markdown("##### Preview")
        st.caption("Nothing has been applied yet. This is what the cleaned data would look like.")
        ui.metric_cards([
            ("Original rows", S.fmt_int(preview.original_shape[0]), ""),
            ("Cleaned rows", S.fmt_int(len(preview.cleaned)), ""),
            ("Rows removed", S.fmt_int(preview.rows_removed),
             f"{preview.rows_removed / max(preview.original_shape[0], 1):.1%} of rows"),
            ("Cells changed", S.fmt_int(preview.cells_changed), "trimmed, corrected or filled"),
            ("Quality after", S.fmt_pct(after.score),
             f"was {S.fmt_pct(before.score)}" if before.score is not None else ""),
        ])
        if preview.rows_removed:
            st.warning(f"{S.fmt_int(preview.rows_removed)} rows would be removed. Every one is "
                       "listed under **Removed rows** with its original row number and the "
                       "reason, and is included in the report. Nothing is removed until you "
                       "apply.", icon=":material/info:")
        for warning in preview.warnings:
            st.warning(warning)
        t0, t1, t2, t3, t4 = st.tabs(["Before and after", "What will change", "Cleaned data",
                                      f"Removed rows ({len(preview.removed_rows)})",
                                      f"Invalid values ({len(preview.invalid_values)})"])
        with t0:
            st.caption("The same checks as Review issues, run on the original and on the "
                       "previewed result.")
            ui.table(insights.comparison_table(before, after))
        with t1:
            ops = insights.operation_summary(preview)
            if ops.empty:
                st.info("These settings change nothing.")
            else:
                ui.table(ops, column_config={c: st.column_config.NumberColumn(format="localized")
                                             for c in ("Cells changed", "Rows removed")})
            with st.expander("Step-by-step detail"):
                ui.table(S.cleaning_steps_table(preview),
                         column_config={c: st.column_config.NumberColumn(format="localized")
                                        for c in ("Rows before", "Rows removed", "Cells changed",
                                                  "Rows after")})
        with t2:
            st.caption(f"First 100 of {S.fmt_int(len(preview.cleaned))} rows.")
            ui.table(preview.cleaned.head(100), height=380)
        with t3:
            if preview.removed_rows.empty:
                st.success("No rows would be removed.")
            else:
                st.markdown("**Why rows are removed**")
                st.markdown("\n".join(
                    f"- **{r['Reason']}: {r['Rows removed']:,} rows.** {r['What it means']}"
                    for _, r in insights.removal_reasons(preview).iterrows()))
                st.caption("Every removed row, with the step that removed it. 'source_row' is "
                           "the row number in the original file (the header is row 1).")
                ui.table(preview.removed_rows, height=380)
        with t4:
            if preview.invalid_values.empty:
                st.success("No invalid values were found.")
            else:
                ui.table(preview.invalid_values.rename(columns={
                    "source_row": "Row", "column": "Column", "value": "Value",
                    "problem": "Problem", "action": "What happens"}), height=380)
elif preview is None:
    st.caption("Click **Preview cleaning** to see the effect before applying anything.")

if ds.is_cleaned:
    st.write("")
    if st.button("Continue: explore insights", type="primary", icon=":material/arrow_forward:"):
        ui.go_to("analysis")
