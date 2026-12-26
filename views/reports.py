"""Reports and exports: cleaned data and formatted Excel reports, built in memory."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components import services as S
from components import state, ui
from src.report_generator import ReportError

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

ui.page_header("Reports and downloads", "Download a formatted Excel report to share, or just "
               "the data. Files are built in the app server's memory when you ask for them and are "
               "never written to disk. On the online demo, that server is Streamlit Community "
               "Cloud.", eyebrow="Step 6 of 6", step="report")
ds = ui.require_dataset("export it")
ui.dataset_banner(ds)

if not ds.is_cleaned:
    st.info("No cleaning has been applied, so exports contain the **original** data. "
            "Apply cleaning first to export the cleaned version.")
    if st.button("Go to data cleaning", icon=":material/cleaning_services:"):
        ui.go_to("cleaning")

version = "cleaned" if ds.is_cleaned else "original"
exports = st.session_state.setdefault(state.EXPORTS_KEY, {})


def _export_key(kind: str) -> str:
    """Cached files are tied to the dataset and its cleaning state."""
    stamp = ds.cleaned_at.isoformat() if ds.cleaned_at else "original"
    return f"{ds.id}:{ds.preset_key}:{stamp}:{kind}"


def _prepare(kind: str, builder) -> None:
    try:
        with st.spinner("Building the file..."):
            data, info, filename = builder()
    except (ReportError, S.ServiceError) as exc:
        exports.pop(_export_key(kind), None)
        st.error(f"The file could not be created: {exc}")
        state.log_activity(f"Export failed: {kind}")
        return
    except Exception:                     # unexpected: keep the app usable
        ui.log.exception("Export failed")
        exports.pop(_export_key(kind), None)
        st.error("The file could not be created because of an unexpected error. "
                 "Your data is unchanged; please try again.")
        return
    for key in [k for k in exports if k.endswith(f":{kind}") and k != _export_key(kind)]:
        del exports[key]                  # keep only the current version in memory
    exports[_export_key(kind)] = (data, info, filename)
    state.mark_step(ds, "report")
    state.log_activity(f"Prepared {filename}")


def _downloaded(name: str) -> None:
    state.mark_step(ds, "report")
    state.log_activity(f"Downloaded {name}")


def _download(kind: str, label: str):
    ready = exports.get(_export_key(kind))
    if not ready:
        return None
    data, info, filename = ready
    st.success(f"Ready: **{filename}** ({S.fmt_size(len(data))}, sheets: {', '.join(info.sheets)}).")
    for warning in info.warnings:
        st.warning(warning)
    st.download_button(label, data=data, file_name=filename, mime=XLSX_MIME, type="primary",
                       icon=":material/download:", key=f"dl_{kind}", width="stretch",
                       on_click=_downloaded, args=(filename,))
    return info


# --------------------------------------------------------------------------- #
# Deliverable summary
# --------------------------------------------------------------------------- #
before = S.quality_for(ds, "original")
after = S.quality_for(ds, "cleaned") if ds.is_cleaned else None
business, reason = S.business_summary_for(ds, version)
cards = [("Rows in the report", S.fmt_int(len(ds.working)),
          f"{version} data, {S.fmt_int(ds.working.shape[1])} columns")]
if after is not None:
    cards.append(("Data-quality score", S.fmt_pct(after.overall),
                  f"was {S.fmt_pct(before.overall)} before cleaning"))
    cards.append(("Rows removed", S.fmt_int(ds.cleaning.rows_removed), "each listed with a reason"))
    cards.append(("Cells corrected", S.fmt_int(ds.cleaning.cells_changed), ""))
else:
    cards.append(("Data-quality score", S.fmt_pct(before.overall), before.grade))
ui.metric_cards(cards)

report_col, data_col = st.columns([3, 2], gap="large")
with report_col, st.container(border=True):
    st.markdown("##### Formatted report (Excel)")
    st.caption("A workbook to share: the data plus summary sheets, with readable headers, "
               "frozen header rows, column widths and number formats.")
    include_quality = st.checkbox("Data-quality summary, issues and cleaning steps", value=True,
                                  key="rep_quality")
    include_analysis = st.checkbox("Statistics, missing values, dates and categories", value=True,
                                   key="rep_analysis")
    include_business = st.checkbox(
        f"{ds.preset_label} analysis sheets" if business is not None else "Business analysis sheets",
        value=business is not None, disabled=business is None, key="rep_business",
        help=None if business is not None else (reason or "Not available for this dataset."))
    if st.button("Prepare report", key="prep_report", type="primary", width="stretch",
                 icon=":material/description:"):
        _prepare("report", lambda: S.full_report(ds, include_quality=include_quality,
                                                 include_analysis=include_analysis,
                                                 include_business=include_business and business is not None))
    info = _download("report", "Download report")
    if info is not None:
        st.markdown("**Workbook contents**")
        ui.table(pd.DataFrame({"Sheet": list(info.sheets),
                               "Rows": [info.rows_written.get(name) for name in info.sheets]}),
                 height=35 * (len(info.sheets) + 1) + 3, column_config={"Rows": st.column_config.NumberColumn(format="localized")})
        st.caption("Rows written to each sheet, as recorded when the file was built and checked.")
    else:
        st.caption("Prepare the report to see its exact sheets and row counts before you "
                   "download it.")

with data_col, st.container(border=True):
    st.markdown(f"##### {version.capitalize()} data only")
    st.caption(f"One formatted sheet with the {version} data: "
               f"{S.fmt_int(len(ds.working))} rows and {S.fmt_int(ds.working.shape[1])} columns.")
    if st.button("Prepare Excel file", key="prep_data", width="stretch"):
        _prepare("data", lambda: S.cleaned_excel(ds))
    _download("data", "Download Excel file")
    csv_bytes, csv_name = S.cleaned_csv(ds)
    st.download_button("Download as CSV instead", data=csv_bytes, file_name=csv_name,
                       mime="text/csv", key="dl_csv", width="stretch",
                       on_click=_downloaded, args=(csv_name,))

with st.expander("What is in the report?"):
    st.markdown(
        "- **Cleaned Data** (or **Original Data**): the table itself.\n"
        "- **Data Quality**: headline numbers, the issue list and each cleaning step with rows "
        "removed and cells changed.\n"
        "- **Removed Rows** and **Invalid Values**: every row removed and every invalid cell found "
        "during cleaning, with its original row number.\n"
        "- **Numeric Statistics**, **Missing Values**, **Date Ranges**, **Categories**.\n"
        "- **Business sheets** for retail, student or inventory data (for example revenue by "
        "month, fees by class, reorder list).\n\n"
        "Sheets appear only when they have content: a report without cleaning, for example, has "
        "no Removed Rows sheet. Text that starts with '=' is saved as text, so no formula from "
        "the data can run when the file is opened.")

st.write("")
ui.contact_section()
