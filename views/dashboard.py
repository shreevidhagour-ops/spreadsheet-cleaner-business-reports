"""Home: the product landing page, or the workspace once a dataset is loaded."""

from __future__ import annotations

import streamlit as st

from components import brand, insights, product
from components import services as S
from components import state, ui

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

ds = state.get_dataset()


@st.cache_resource(show_spinner=False)
def _sample_report() -> product.SampleReport:
    """A real report built from the synthetic retail demo (built once per server)."""
    return product.sample_report("retail")


def _try_demo() -> None:
    st.session_state["ss_upload_tab"] = "demo"
    ui.go_to("upload")


# --------------------------------------------------------------------------- #
# Landing page (no dataset loaded)
# --------------------------------------------------------------------------- #
def landing() -> None:
    with st.container(key="ss_hero"):
        st.markdown(
            '<span class="ss-hero-badge">Spreadsheet cleaning &amp; business reporting</span>'
            '<h1 class="ss-hero-title">From messy spreadsheets to '
            '<em>business-ready reports.</em></h1>'
            f'<p class="ss-hero-text">{ui.esc(brand.VALUE_PROPOSITION)}</p>',
            unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small"):
            if st.button("Upload a spreadsheet", type="primary", icon=":material/upload_file:"):
                ui.go_to("upload")
            if st.button("Try a demo dataset", icon=":material/play_circle:"):
                _try_demo()
        st.markdown(
            '<p class="ss-hero-small">CSV or Excel (.xlsx), up to 50 MB · processed in server '
            'memory, never written to disk · online demo runs on Streamlit Community Cloud · '
            'no account needed</p>'
            '<div class="ss-audience">'
            + "".join(f"<span>{ui.esc(a)}</span>" for a in brand.AUDIENCES) + "</div>",
            unsafe_allow_html=True)
    ui.show_flash()
    st.info("No dataset is loaded yet. Figures about your data appear here once you upload a "
            "spreadsheet or open a demo.", icon=":material/info:")

    ui.h2("How it works", "Three steps from the file you have to the report you need.")
    st.markdown('<div class="ss-steps3">' + "".join(
        f'<div class="ss-step3"><div class="ss-step3-num">STEP {i}</div>'
        f'<h4>{ui.esc(title)}</h4><p>{ui.esc(text)}</p></div>'
        for i, (title, text) in enumerate(brand.HOME_STEPS, start=1)) + "</div>",
        unsafe_allow_html=True)

    ui.h2("Why SmartSheet", "Built for people who rely on spreadsheets but do not have time "
                            "to fix them by hand.")
    st.markdown('<div class="ss-features">' + "".join(
        f'<div class="ss-feature"><div class="ss-feature-icon">{i:02d}</div>'
        f'<h4>{ui.esc(title)}</h4><p>{ui.esc(text)}</p></div>'
        for i, (title, text) in enumerate(brand.BENEFITS, start=1)) + "</div>",
        unsafe_allow_html=True)

    ui.h2("Supported files")
    st.markdown(
        '<div class="ss-chips">'
        '<span class="ss-chip">CSV <small>.csv · comma, semicolon, tab or pipe</small></span>'
        '<span class="ss-chip">Excel <small>.xlsx · choose the sheet</small></span>'
        '<span class="ss-chip">Up to 50 MB</span>'
        '<span class="ss-chip">UTF-8, UTF-16 or Windows-1252 text</span>'
        '<span class="ss-chip no">.xls, .xlsm, .ods</span>'
        '</div><div style="height:.6rem"></div>', unsafe_allow_html=True)
    st.caption("Retail sales, student and inventory spreadsheets are recognised from their "
               "column names and get business rules and insights. Any other table is checked "
               "and cleaned with general rules. Formulas and macros are never run.")

    ui.h2("What you receive", "A real report, built by SmartSheet from the synthetic retail "
                              "demo with the recommended settings.")
    try:
        with st.spinner("Preparing the sample report..."):
            sample = _sample_report()
    except Exception:                          # the home page must never fail
        ui.log.exception("Sample report failed")
        st.caption("The sample report is not available right now.")
    else:
        sample_report_preview(sample)

    st.write("")
    ui.contact_section()


def sample_report_preview(sample: product.SampleReport) -> None:
    left, right = st.columns([3, 2], gap="large")
    with left:
        kpis = "".join(f"<div><small>{ui.esc(k)}</small><span>{ui.esc(v)}</span></div>"
                       for k, v in sample.headline.items())
        tabs = "".join(f"<span>{ui.esc(name)}</span>" for name in sample.sheets)
        st.markdown(
            '<div class="ss-report"><div class="ss-report-bar"><i></i><i></i><i></i>'
            f'<b>{ui.esc(sample.filename)}</b></div><div class="ss-report-body">'
            '<div class="ss-report-title">Retail sales (synthetic demo): cleaned data and '
            f'analysis</div><div class="ss-report-kpis">{kpis}</div></div>'
            f'<div class="ss-report-tabs">{tabs}</div></div>', unsafe_allow_html=True)
        st.caption(f"The workbook's {len(sample.sheets)} sheets, as generated. Amounts are in "
                   "the demo file's own currency.")
    with right:
        ui.key_values([
            ("Rows in the file", f"{sample.rows_before:,}"),
            ("Rows after cleaning", f"{sample.rows_after:,}"),
            ("Rows removed (each listed)", f"{sample.rows_removed:,}"),
            ("Cells corrected", f"{sample.cells_changed:,}"),
            ("Data-quality score", f"{sample.score_before:.1f} → {sample.score_after:.1f} out of 100"),
        ])
        st.write("")
        st.download_button("Download the sample report", data=sample.data,
                           file_name=sample.filename, mime=XLSX_MIME,
                           icon=":material/download:", width="stretch", key="dl_sample")
        st.caption("Every record in the demo is invented. Your own report is built the same "
                   "way from your file.")


# --------------------------------------------------------------------------- #
# Workspace (a dataset is loaded)
# --------------------------------------------------------------------------- #
def workspace(ds: S.Dataset) -> None:
    done = ui.workflow_done(ds)
    nxt = insights.next_step(done)
    source = "Synthetic demo data" if ds.is_demo else "Your uploaded file"
    st.markdown(
        f'<div class="ss-workspace"><div class="ss-eyebrow">Your workspace</div>'
        f'<h2>{ui.esc(ds.name)}</h2>'
        f'<p>{ui.esc(source)} · {ui.esc(ds.preset_label)} · {S.fmt_int(ds.rows)} rows · '
        f'{S.fmt_int(ds.columns)} columns · '
        f'{"cleaned version ready" if ds.is_cleaned else "not cleaned yet"}</p></div>',
        unsafe_allow_html=True)
    ui.show_flash()
    ui.workflow_progress(nxt.key if len(done) < len(insights.WORKFLOW) else "", "Next")

    summary = S.validation_for(ds, "original")
    quality = S.quality_for(ds, "original")
    missing_cells = sum(summary.missing_values_per_column.values())
    repeated = summary.repeated_ids.repeated_rows if summary.repeated_ids else None

    with st.container(border=True):
        a, b = st.columns([3, 1], vertical_alignment="center")
        with a:
            if len(done) == len(insights.WORKFLOW):
                st.markdown("##### All steps are done")
                st.caption("Your report has been prepared. You can download it again, explore "
                           "the insights, or load another spreadsheet.")
            else:
                st.markdown(f"##### Next step: {nxt.title}")
                st.caption({
                    "review": "See what is wrong with the data, explained in plain language.",
                    "preview": "Choose the fixes and preview their effect. Nothing changes yet.",
                    "apply": "Apply the previewed fixes. Your original stays available.",
                    "insights": "Explore the figures and charts for your data.",
                    "report": "Download the cleaned data and a formatted Excel report.",
                }.get(nxt.key, ""))
        with b:
            target = nxt.page if len(done) < len(insights.WORKFLOW) else "reports"
            if st.button("Continue", type="primary", icon=":material/arrow_forward:",
                         width="stretch", key="ws_next"):
                ui.go_to(target)

    ui.section("Current dataset")
    ui.dataset_banner(ds)
    if ds.is_cleaned:
        c_summary = S.validation_for(ds, "cleaned")
        c_quality = S.quality_for(ds, "cleaned")
        ui.metric_cards([
            ("Rows", S.fmt_int(ds.rows), f"{S.fmt_int(len(ds.cleaning.cleaned))} after cleaning"),
            ("Columns", S.fmt_int(ds.columns), ""),
            ("Missing values", S.fmt_int(sum(c_summary.missing_values_per_column.values())),
             f"after cleaning; was {S.fmt_int(missing_cells)}"),
            ("Duplicate rows", S.fmt_int(c_summary.duplicates.duplicate_rows),
             f"after cleaning; was {S.fmt_int(summary.duplicates.duplicate_rows)}"),
            ("Quality score", S.fmt_pct(c_quality.overall),
             f"{c_quality.grade}; was {S.fmt_pct(quality.overall)}"),
        ])
    else:
        ui.metric_cards([
            ("Rows", S.fmt_int(ds.rows), "in the loaded file"),
            ("Columns", S.fmt_int(ds.columns), ""),
            ("Missing values", S.fmt_int(missing_cells), "empty or blank cells"),
            ("Duplicate rows", S.fmt_int(summary.duplicates.duplicate_rows),
             f"{S.fmt_int(repeated)} rows reuse an ID" if repeated is not None else "exact copies"),
            ("Quality score", S.fmt_pct(quality.overall), quality.grade),
        ])

    overview, activity = st.columns([3, 2], gap="large")
    with overview:
        with st.container(border=True):
            st.markdown("##### Dataset overview")
            pairs = [
                ("File", ds.name),
                ("Source", "Synthetic demonstration data" if ds.is_demo else "Uploaded file"),
                ("Dataset type", ds.preset_label
                 + (" (detected)" if ds.detected_preset == ds.preset_key and ds.preset_key else "")),
                ("Format", "CSV" if ds.file_type == "csv" else f"Excel, sheet '{ds.sheet_name}'"),
                ("Loaded", ds.loaded_at.strftime("%d %b %Y, %H:%M")),
                ("Issues found", f"{summary.error_count} errors, {summary.warning_count} warnings"),
            ]
            if ds.is_cleaned:
                pairs.append(("Cleaned", f"{S.fmt_int(len(ds.cleaning.cleaned))} rows kept, "
                                         f"{S.fmt_int(ds.cleaning.rows_removed)} removed, "
                                         f"{S.fmt_int(ds.cleaning.cells_changed)} cells changed"))
            else:
                pairs.append(("Cleaned", "Not yet"))
            ui.key_values(pairs)
            st.write("")
            c1, c2, c3 = st.columns(3)
            if c1.button("Review issues", width="stretch"):
                ui.go_to("quality")
            if c2.button("Clean data", width="stretch"):
                ui.go_to("cleaning")
            if c3.button("Get the report", width="stretch"):
                ui.go_to("reports")
    with activity:
        with st.container(border=True):
            st.markdown("##### Recent activity")
            entries = state.activity()
            if not entries:
                st.caption("Nothing yet in this session.")
            else:
                items = "".join(
                    f'<li><time>{e["time"]:%H:%M}</time><span>{ui.esc(e["message"])}</span></li>'
                    for e in entries[:8])
                st.markdown(f'<ul class="ss-activity">{items}</ul>', unsafe_allow_html=True)
            if st.button("Load another spreadsheet", icon=":material/upload_file:",
                         width="stretch"):
                ui.go_to("upload")

    with st.container(border=True):
        st.markdown("##### Preview")
        st.caption(f"First rows of the {'cleaned' if ds.is_cleaned else 'original'} data.")
        ui.table(ds.working.head(10))

    st.write("")
    ui.contact_section()


if ds is None:
    landing()
else:
    with ui.safe_page():
        workspace(ds)
