"""Upload data: CSV / XLSX upload, demo datasets, preview and column types."""

from __future__ import annotations

import streamlit as st

from components import services as S
from components import state, ui
from src.data_loader import DataLoadError
from src.presets import available_presets

ui.page_header("Upload your spreadsheet", "Add a CSV or Excel file, or try a synthetic demo "
               "dataset. Files are read into the app server's memory for this session and are "
               "never written to disk. On the online demo, that server is Streamlit Community "
               "Cloud.",
               eyebrow="Step 1 of 6", step="upload")

current = state.get_dataset()

mode = st.segmented_control(
    "Data source", ["upload", "demo"],
    format_func={"upload": "Upload a file", "demo": "Demo datasets"}.get,
    key=state.remember("ss_upload_tab", "upload"), label_visibility="collapsed")


def _loaded(ds: S.Dataset, how: str) -> None:
    state.set_dataset(ds)
    state.log_activity(f"{how} {ds.name} ({S.fmt_int(ds.rows)} rows, {S.fmt_int(ds.columns)} columns)")
    state.flash(f"Loaded {ds.name}: {S.fmt_int(ds.rows)} rows and {S.fmt_int(ds.columns)} columns.")
    st.rerun()


if mode == "demo":
    st.caption("These datasets are **synthetic demonstration data**: every record is invented "
               "and contains deliberate errors to show what SmartSheet can find and fix.")
    cols = st.columns(len(S.DEMO_DATASETS))
    for col, demo in zip(cols, S.DEMO_DATASETS.values()):
        with col, st.container(border=True):
            st.markdown(f'<span class="ss-pill">Synthetic demo</span>', unsafe_allow_html=True)
            st.markdown(f"##### {ui.esc(demo.title)}")
            st.write(demo.description)
            if st.button(f"Load {demo.title.lower()} demo", key=f"demo_{demo.key}",
                         type="primary", width="stretch"):
                try:
                    _loaded(S.load_demo_dataset(demo.key), "Loaded synthetic demo")
                except (S.ServiceError, DataLoadError) as exc:
                    st.error(str(exc))
    if current is not None:
        st.caption("Loading a demo replaces the dataset currently loaded, including any cleaning.")
else:
    st.markdown(
        '<div class="ss-chips" style="margin-bottom:.6rem">'
        '<span class="ss-chip">CSV <small>comma, semicolon, tab or pipe</small></span>'
        '<span class="ss-chip">Excel .xlsx <small>pick the sheet</small></span>'
        f'<span class="ss-chip">Up to {S.MAX_UPLOAD_MB} MB</span>'
        '<span class="ss-chip">Formulas and macros are never run</span></div>',
        unsafe_allow_html=True)
    uploaded = st.file_uploader(
        "Drag and drop a file here, or browse", type=list(S.ALLOWED_UPLOAD_TYPES),
        max_upload_size=S.MAX_UPLOAD_MB, key="ss_uploader",
        help=f"CSV or XLSX, up to {S.MAX_UPLOAD_MB} MB. Formulas are read as their saved "
             "values; macros are never run.")
    if uploaded is not None:
        data = uploaded.getvalue()
        name = uploaded.name
        is_excel = name.lower().endswith(".xlsx")
        with st.container(border=True):
            st.markdown("##### Selected file")
            ui.key_values([("Name", name), ("Size", S.fmt_size(len(data))),
                           ("Type", "Excel workbook" if is_excel else "CSV text file")])
            sheet = 0
            ready = True
            if is_excel:
                try:
                    sheets = S.excel_sheet_names(data, name)
                except DataLoadError as exc:
                    st.error(exc.user_message)
                    ready = False
                else:
                    if len(sheets) > 1:
                        sheet = st.selectbox("Sheet to load", sheets, key="ss_sheet_choice")
                    else:
                        st.caption(f"Sheet: {sheets[0]}")
            if current is not None:
                st.caption("Loading this file replaces the dataset currently loaded, "
                           "including any cleaning.")
            if ready and st.button("Load this file", type="primary", icon=":material/upload:"):
                try:
                    _loaded(S.load_uploaded_file(data, name, sheet), "Uploaded")
                except DataLoadError as exc:
                    st.error(exc.user_message)
                    state.log_activity(f"Upload failed for {name}")

# --------------------------------------------------------------------------- #
# The loaded dataset
# --------------------------------------------------------------------------- #
ds = state.get_dataset()
if ds is None:
    st.stop()

st.divider()
head_l, head_r = st.columns([3, 1])
with head_l:
    ui.section("Loaded dataset")
    ui.dataset_banner(ds)
with head_r:
    if st.button("Remove dataset", icon=":material/delete:", width="stretch",
                 help="Discard the loaded data and any cleaning from this session."):
        name = ds.name
        state.clear_dataset()
        state.log_activity(f"Removed {name} from the session")
        state.flash(f"Removed {name}. Nothing was kept.", "info")
        st.rerun()

for warning in ds.load_warnings:
    st.warning(warning)

info_col, type_col = st.columns([3, 2], gap="large")
with info_col:
    with st.container(border=True):
        st.markdown("##### File information")
        pairs = [("File", ds.name),
                 ("Source", "Synthetic demonstration data" if ds.is_demo else "Uploaded file"),
                 ("Size", S.fmt_size(ds.size_bytes)),
                 ("Format", "CSV" if ds.file_type == "csv" else "Excel workbook")]
        if ds.file_type == "csv":
            pairs += [("Encoding", ds.encoding or "—"),
                      ("Delimiter", {",": "comma", ";": "semicolon", "\t": "tab",
                                     "|": "pipe"}.get(ds.delimiter, ds.delimiter or "—"))]
        else:
            pairs += [("Sheet", ds.sheet_name or "—"),
                      ("All sheets", ", ".join(ds.sheet_names) or "—")]
        pairs += [("Rows", S.fmt_int(ds.rows)), ("Columns", S.fmt_int(ds.columns))]
        ui.key_values(pairs)

with type_col:
    with st.container(border=True):
        st.markdown("##### Dataset type")
        options = [*available_presets(), S.GENERIC]
        current_type = ds.preset_key or S.GENERIC
        detected = S.PRESET_LABELS[ds.detected_preset] if ds.detected_preset else "no known type"
        st.caption(f"Detected from the column names: **{detected}**. The type decides which "
                   "business rules are checked and which analysis is shown.")
        choice = st.selectbox("Treat this data as", options, index=options.index(current_type),
                              format_func=S.PRESET_LABELS.get, key=f"preset_{ds.id}")
        if choice != current_type:
            had_cleaning = ds.is_cleaned
            S.change_preset(ds, None if choice == S.GENERIC else choice)
            state.clear_widget_state()
            state.log_activity(f"Changed dataset type to {S.PRESET_LABELS[choice]}")
            state.flash(f"Dataset type set to {S.PRESET_LABELS[choice]}."
                        + (" Cleaning was reset because it used the previous type's rules."
                           if had_cleaning else ""), "info")
            st.rerun()
        missing = S.missing_preset_columns(ds)
        if missing:
            st.warning("This type expects columns the file does not have: "
                       + ", ".join(missing) + ". Checks on them are skipped.")

if ds.rows == 0:
    st.warning("The file has column headers but no data rows, so there is nothing to check or clean.")

preview_tab, columns_tab = st.tabs(["Preview", "Columns and data types"])
with preview_tab:
    n = min(ds.rows, 200)
    st.caption(f"First {S.fmt_int(n)} of {S.fmt_int(ds.rows)} rows, exactly as loaded "
               "(every value is kept as text until you choose to convert it).")
    ui.table(ds.original.head(200), height=420)
with columns_tab:
    st.caption("Detected type is based on the values: a column is numeric or a date when at "
               "least 90% of its filled cells fit that type.")
    ui.table(S.column_types_table(ds.original),
             column_config={"Filled cells": st.column_config.NumberColumn(format="localized"),
                            "Empty cells": st.column_config.NumberColumn(format="localized"),
                            "Distinct values": st.column_config.NumberColumn(format="localized")})

st.write("")
if st.button("Continue: review issues", type="primary", icon=":material/arrow_forward:"):
    ui.go_to("quality")
