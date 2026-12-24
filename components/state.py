"""Per-session state: the loaded dataset, the activity log and widget values.

Everything lives in ``st.session_state``, which is private to one browser
session and held in server memory only.  Closing the tab (or "Remove
dataset") discards it; nothing is written to disk.

Widget values on the cleaning page must survive page switches, but Streamlit
deletes a widget's state when its page is not shown.  ``restore`` re-seeds a
widget key from our own store before the widget is drawn, the pattern
Streamlit documents for keeping widget values across pages.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import streamlit as st

from components.services import Dataset

DATASET_KEY = "ss_dataset"
ACTIVITY_KEY = "ss_activity"
FLASH_KEY = "ss_flash"
EXPORTS_KEY = "ss_exports"
PROGRESS_KEY = "ss_progress"
MAX_ACTIVITY = 25


def get_dataset() -> Dataset | None:
    ds = st.session_state.get(DATASET_KEY)
    return ds if isinstance(ds, Dataset) else None


def set_dataset(ds: Dataset) -> None:
    """Make ``ds`` the current dataset (replacing any previous one)."""
    clear_widget_state()
    st.session_state.pop(EXPORTS_KEY, None)
    st.session_state.pop(PROGRESS_KEY, None)
    st.session_state[DATASET_KEY] = ds


def clear_dataset() -> None:
    """Forget the dataset, its cleaned version and any prepared export files."""
    clear_widget_state()
    st.session_state.pop(EXPORTS_KEY, None)
    st.session_state.pop(PROGRESS_KEY, None)
    st.session_state.pop(DATASET_KEY, None)


def log_activity(message: str) -> None:
    log = st.session_state.setdefault(ACTIVITY_KEY, [])
    log.insert(0, {"time": datetime.now(), "message": message})
    del log[MAX_ACTIVITY:]


def activity() -> list[dict]:
    return list(st.session_state.get(ACTIVITY_KEY, []))


def flash(message: str, kind: str = "success") -> None:
    """A message to show once on the next page run (e.g. after st.switch_page)."""
    st.session_state[FLASH_KEY] = (kind, message)


def pop_flash() -> tuple[str, str] | None:
    return st.session_state.pop(FLASH_KEY, None)


# --------------------------------------------------------------------------- #
# Guided-workflow progress
# --------------------------------------------------------------------------- #
def mark_step(ds: Dataset, step: str) -> None:
    """Record that the user reached a workflow step (review, insights, report)
    for this dataset.  Loading another dataset starts the progress again."""
    progress = st.session_state.get(PROGRESS_KEY)
    if not isinstance(progress, dict) or progress.get("id") != ds.id:
        progress = {"id": ds.id, "steps": set()}
    progress["steps"].add(step)
    st.session_state[PROGRESS_KEY] = progress


def visited_steps(ds: Dataset | None) -> set[str]:
    progress = st.session_state.get(PROGRESS_KEY)
    if ds is None or not isinstance(progress, dict) or progress.get("id") != ds.id:
        return set()
    return set(progress["steps"])


# --------------------------------------------------------------------------- #
# Widget persistence
# --------------------------------------------------------------------------- #
WIDGET_PREFIX = "w::"


def widget_key(ds: Dataset, name: str) -> str:
    """A key unique to the dataset, so loading another file starts fresh."""
    return f"{WIDGET_PREFIX}{ds.id}::{name}"


def restore(key: str, value: Any) -> str:
    """Seed ``key`` with ``value`` unless the widget is live.  Returns the key."""
    if key not in st.session_state:
        st.session_state[key] = value
    return key


KEPT_SUFFIX = "::kept"


def remember(key: str, default: Any, valid: Callable[[Any], bool] | None = None) -> str:
    """Like :func:`restore`, for widgets whose value is not stored anywhere else.

    Streamlit deletes a widget's value when its page is not shown, so a copy
    is kept under ``key + "::kept"`` (same prefix, so :func:`forget` clears
    both) and used to seed the widget when the page is shown again.  A kept
    value that ``valid`` rejects (say, a column that no longer exists) falls
    back to ``default``.  Returns the key.
    """
    kept = key + KEPT_SUFFIX
    if key in st.session_state:
        st.session_state[kept] = st.session_state[key]
    else:
        value = st.session_state.get(kept, default)
        if valid is not None and not valid(value):
            value = default
        st.session_state[key] = value
    return key


def forget(prefix: str) -> None:
    """Drop widget values whose key starts with ``prefix``."""
    for key in [k for k in st.session_state if str(k).startswith(prefix)]:
        del st.session_state[key]


def clear_widget_state() -> None:
    forget(WIDGET_PREFIX)
