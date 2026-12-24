"""SmartSheet: from messy spreadsheets to business-ready reports.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:           # make `src` and `components` importable
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from components import ui  # noqa: E402

st.set_page_config(
    page_title="SmartSheet",
    page_icon=str(ROOT / "assets" / "icon.svg"),
    layout="wide",
    initial_sidebar_state="expanded",
)
ui.inject_css()
st.logo(str(ROOT / "assets" / "logo.svg"), size="large",
        icon_image=str(ROOT / "assets" / "icon.svg"))

navigation = st.navigation({
    "Start": [
        st.Page(ui.PAGES["dashboard"], title="Home", icon=":material/home:", default=True),
        st.Page(ui.PAGES["upload"], title="Upload spreadsheet", icon=":material/upload_file:"),
    ],
    "Prepare": [
        st.Page(ui.PAGES["quality"], title="Review issues", icon=":material/fact_check:"),
        st.Page(ui.PAGES["cleaning"], title="Clean data", icon=":material/cleaning_services:"),
    ],
    "Deliver": [
        st.Page(ui.PAGES["analysis"], title="Business insights", icon=":material/insights:"),
        st.Page(ui.PAGES["reports"], title="Reports & downloads", icon=":material/download:"),
    ],
})
ui.sidebar_status()

with ui.safe_page():
    navigation.run()
