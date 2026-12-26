"""Streamlit rendering helpers shared by every page.

All user-supplied text (file names, column names, values) is HTML-escaped
before it is placed inside custom HTML, so an uploaded file cannot inject
markup or scripts into the page.
"""

from __future__ import annotations

import html
import logging
from contextlib import contextmanager
from typing import Iterable, Sequence

import pandas as pd
import streamlit as st

from components import brand, insights, state
from components.services import Dataset, fmt_int, fmt_size
from components.theme import CSS, SEVERITY_LABEL, STATUS

log = logging.getLogger("smartsheet")

PAGES = {
    "dashboard": "views/dashboard.py",
    "upload": "views/upload.py",
    "quality": "views/quality.py",
    "cleaning": "views/cleaning.py",
    "analysis": "views/analysis.py",
    "reports": "views/reports.py",
}

PLOTLY_CONFIG = {"displaylogo": False, "responsive": True,
                 "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d"]}


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "", eyebrow: str = "", step: str | None = None) -> None:
    """Page title; with ``step``, the guided-workflow progress bar below it."""
    parts = []
    if eyebrow:
        parts.append(f'<div class="ss-eyebrow">{esc(eyebrow)}</div>')
    parts.append(f'<h1 class="ss-title">{esc(title)}</h1>')
    if subtitle:
        parts.append(f'<p class="ss-subtitle">{esc(subtitle)}</p>')
    st.markdown("".join(parts), unsafe_allow_html=True)
    if step:
        workflow_progress(step)
    show_flash()


def workflow_done(ds: Dataset | None = None) -> set[str]:
    ds = state.get_dataset() if ds is None else ds
    if ds is None:
        return set()
    return insights.completed_steps(has_dataset=True, visited=state.visited_steps(ds),
                                    has_preview=ds.preview is not None, is_cleaned=ds.is_cleaned)


def workflow_progress(current: str, current_label: str = "You are here") -> None:
    """The six workflow steps, with the ones already done and the current one marked."""
    done = workflow_done()
    items = []
    for i, step in enumerate(insights.WORKFLOW, start=1):
        classes = ["ss-stepper-item"]
        if step.key in done:
            classes.append("done")
        if step.key == current:
            classes.append("current")
        status = "Done" if step.key in done else (current_label if step.key == current else "To do")
        mark = "&#10003;" if step.key in done else str(i)
        items.append(f'<div class="{" ".join(classes)}"><div class="ss-stepper-dot">{mark}</div>'
                     f'<div class="ss-stepper-label">{esc(step.title)}'
                     f'<span class="ss-stepper-state">{status}</span></div></div>')
    st.markdown(f'<div class="ss-stepper" role="list" aria-label="Workflow progress">'
                f'{"".join(items)}</div>', unsafe_allow_html=True)


def h2(title: str, subtitle: str = "") -> None:
    html_ = f'<h2 class="ss-h2">{esc(title)}</h2>'
    if subtitle:
        html_ += f'<p class="ss-h2-sub">{esc(subtitle)}</p>'
    st.markdown(html_, unsafe_allow_html=True)


def grade_class(grade: str) -> str:
    return {"Excellent": "good", "Good": "good", "Fair": "fair"}.get(grade, "bad")


def quality_meter(score: float | None, grade: str) -> None:
    """Large score, a 0-100 meter with the grade bands, and the grade."""
    if score is None:
        st.markdown('<div class="ss-score">—</div>', unsafe_allow_html=True)
        return
    st.markdown(
        f'<div class="ss-score">{score:.1f}<span class="ss-score-unit"> / 100</span></div>'
        f'<div class="ss-meter" aria-hidden="true"><div style="left:{max(0.0, min(score, 100.0))}%">'
        f'</div></div><div class="ss-meter-scale"><span>0</span><span>70 Fair</span>'
        f'<span>85 Good</span><span>100</span></div>'
        f'<span class="ss-grade {grade_class(grade)}">{esc(grade)}</span>',
        unsafe_allow_html=True)


def finding_cards(findings: Sequence[insights.Finding]) -> None:
    cards = []
    for f in findings:
        cards.append(
            f'<div class="ss-finding {f.severity}"><div class="ss-finding-head">'
            f'<span class="ss-finding-title">{esc(f.title)}</span>'
            f'<span><span class="ss-finding-sev">{esc(insights.SEVERITY_LABEL[f.severity])}</span>'
            f' &nbsp;<span class="ss-finding-count">{f.count:,}</span></span></div>'
            f'<div class="ss-finding-detail">{esc(f.detail)}</div>'
            f'<div class="ss-finding-grid"><div><b>Why it matters</b>{esc(f.meaning)}</div>'
            f'<div><b>What to do</b>{esc(f.suggestion)}</div></div></div>')
    st.markdown("".join(cards), unsafe_allow_html=True)


def takeaways(lines: Sequence[str]) -> None:
    if lines:
        items = "".join(f"<li>{esc(line)}</li>" for line in lines)
        st.markdown(f'<ul class="ss-takeaways">{items}</ul>', unsafe_allow_html=True)


def contact_section(contact: brand.Contact | None = None, *, key: str = "ss_contact") -> None:
    """Optional service enquiry.  Shows only contact details that were configured."""
    contact = brand.contact_from_env() if contact is None else contact
    with st.container(key=key):
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown('<div class="ss-eyebrow">Services</div>'
                        '<h3 style="margin:.1rem 0 .4rem 0">Need help with your spreadsheets?</h3>'
                        '<p style="color:var(--ss-ink-2);margin:0 0 1rem 0">SmartSheet handles '
                        'common clean-ups on its own. For anything more specific, custom '
                        'services are available.</p>', unsafe_allow_html=True)
            st.markdown("".join(f'<div class="ss-service"><b>{esc(t)}</b><p>{esc(d)}</p></div>'
                                for t, d in brand.SERVICES), unsafe_allow_html=True)
        with right, st.container(border=True):
            st.markdown("##### Make an enquiry")
            if contact.configured:
                pairs = []
                if contact.name:
                    pairs.append(("Provider", contact.name))
                if contact.email:
                    pairs.append(("Email", contact.email))
                if contact.phone:
                    pairs.append(("Phone", contact.phone))
                key_values(pairs)
                st.write("")
                if contact.email:
                    st.link_button("Email an enquiry", contact.mailto(), type="primary",
                                   icon=":material/mail:", width="stretch")
                if contact.url:
                    st.link_button("Visit the website", contact.url, icon=":material/open_in_new:",
                                   width="stretch")
                st.caption("Your data is not sent with an enquiry. Share a file only if you "
                           "choose to.")
            else:
                st.markdown("Contact details for enquiries have not been added yet.")
                st.caption("Site owner: set SMARTSHEET_CONTACT_EMAIL (and optionally "
                           "SMARTSHEET_CONTACT_NAME, SMARTSHEET_CONTACT_PHONE, "
                           "SMARTSHEET_CONTACT_URL) before starting the app to show them here.")


def show_flash() -> None:
    msg = state.pop_flash()
    if msg:
        kind, text = msg
        {"success": st.success, "info": st.info, "warning": st.warning,
         "error": st.error}.get(kind, st.info)(text)


def metric_cards(items: Sequence[tuple[str, str, str]]) -> None:
    """A responsive grid of (label, value, note) cards."""
    cards = "".join(
        f'<div class="ss-card"><div class="ss-card-label">{esc(label)}</div>'
        f'<div class="ss-card-value">{esc(value)}</div>'
        + (f'<div class="ss-card-note">{esc(note)}</div>' if note else "") + "</div>"
        for label, value, note in items)
    st.markdown(f'<div class="ss-grid">{cards}</div>', unsafe_allow_html=True)


def key_values(pairs: Iterable[tuple[str, str]]) -> None:
    rows = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in pairs)
    st.markdown(f'<dl class="ss-kv">{rows}</dl>', unsafe_allow_html=True)


def section(title: str, caption: str = "") -> None:
    st.markdown(f"#### {esc(title)}")
    if caption:
        st.caption(caption)


def severity_badge(severity: str) -> str:
    label = SEVERITY_LABEL.get(severity, severity.capitalize())
    color = STATUS.get(severity, STATUS["info"])
    return f'<span class="ss-sev" style="color:{color}">● {esc(label)}</span>'


def chart(fig, key: str | None = None) -> None:
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, key=key)


def table(df: pd.DataFrame, *, height: int | str = "auto", column_config: dict | None = None,
          hide_index: bool = True) -> None:
    """A read-only table.  Date columns without a time of day show as dates only."""
    config = dict(column_config or {})
    for col in df.columns:
        if col not in config and pd.api.types.is_datetime64_any_dtype(df[col]):
            values = df[col].dropna()
            if values.empty or (values == values.dt.normalize()).all():
                config[col] = st.column_config.DateColumn(format="YYYY-MM-DD")
    st.dataframe(df, width="stretch", height=height, hide_index=hide_index,
                 column_config=config or None)


def go_to(page: str) -> None:
    st.switch_page(PAGES[page])


def empty_state(title: str, body: str, *, action: str = "Upload a spreadsheet",
                target: str = "upload", key: str = "empty_action") -> None:
    with st.container(border=True):
        st.markdown(f"##### {esc(title)}")
        st.write(body)
        if st.button(action, type="primary", key=key):
            go_to(target)


def require_dataset(what: str) -> Dataset:
    """Return the current dataset, or show an empty state and stop the page."""
    ds = state.get_dataset()
    if ds is None:
        empty_state("No dataset loaded yet",
                    f"Upload a CSV or Excel spreadsheet, or try one of the synthetic demo "
                    f"datasets, to {what}.")
        st.stop()
    return ds


def dataset_banner(ds: Dataset) -> None:
    """One line telling the user which data a page is showing."""
    source = "Synthetic demo data" if ds.is_demo else "Uploaded file"
    status = "cleaned version available" if ds.is_cleaned else "not cleaned yet"
    st.markdown(
        f'<span class="ss-pill">{esc(ds.preset_label)}</span> '
        f'<span class="ss-pill ss-pill-muted">{esc(source)}</span> '
        f'<span style="color:var(--ss-muted);font-size:.9rem">&nbsp;{esc(ds.name)} · '
        f'{fmt_int(ds.rows)} rows · {fmt_int(ds.columns)} columns · {esc(status)}</span>',
        unsafe_allow_html=True)
    st.write("")


def version_picker(ds: Dataset, key: str, label: str = "Show data") -> str:
    """Original / cleaned selector.  Defaults to cleaned once it exists."""
    if not ds.is_cleaned:
        return "original"
    choice = st.segmented_control(label, ["Cleaned", "Original"],
                                  key=state.remember(state.widget_key(ds, key), "Cleaned"))
    return "original" if choice == "Original" else "cleaned"


def sidebar_status() -> None:
    ds = state.get_dataset()
    with st.sidebar:
        st.markdown('<div style="height:.5rem"></div>', unsafe_allow_html=True)
        if ds is None:
            st.markdown('<div class="ss-sidebar-card"><span>No dataset loaded</span></div>',
                        unsafe_allow_html=True)
        else:
            source = "Synthetic demo" if ds.is_demo else f"Upload · {fmt_size(ds.size_bytes)}"
            cleaned = "Cleaned" if ds.is_cleaned else "Not cleaned"
            done = workflow_done(ds)
            total = len(insights.WORKFLOW)
            nxt = insights.next_step(done)
            progress = (f"All {total} steps done" if len(done) == total
                        else f"{len(done)} of {total} steps · next: {nxt.title.lower()}")
            st.markdown(
                f'<div class="ss-sidebar-card"><b>{esc(ds.name)}</b><br>'
                f'<span>{esc(ds.preset_label)} · {esc(source)}</span><br>'
                f'<span>{fmt_int(ds.rows)} rows · {fmt_int(ds.columns)} columns · '
                f'{esc(cleaned)}</span>'
                f'<div class="ss-sidebar-progress"><div style="width:{100 * len(done) / total:.0f}%">'
                f'</div></div><span>{esc(progress)}</span></div>', unsafe_allow_html=True)
        st.caption("Your data is held in the app server's memory for this session only; "
                   "SmartSheet does not save it to disk. On the online demo, that server "
                   "is Streamlit Community Cloud.")


@contextmanager
def safe_page():
    """Show a friendly message instead of a stack trace if a page fails."""
    try:
        yield
    except Exception:            # Streamlit's stop/rerun signals are BaseException
        log.exception("Page error")
        st.error("Something went wrong while showing this page. Your data is still loaded; "
                 "try again, or reload the dataset if the problem continues.")
