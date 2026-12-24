"""File writing helpers that never silently overwrite existing files.

``write_*`` functions return one of:

* ``"created"``   the file did not exist and was written;
* ``"unchanged"`` the file exists with identical content, so it was left alone;
* ``"overwritten"`` the file existed with different content and ``force=True``.

If a file exists with *different* content and ``force`` is False, a
``FileExistsError`` is raised and nothing is written.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


class OverwriteRefused(FileExistsError):
    """Raised when a write would replace different existing content."""


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serialise a frame to CSV bytes identically on every operating system."""
    return df.to_csv(index=False, lineterminator="\n").encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def _check_existing(path: Path, same_content: bool, force: bool) -> str | None:
    """Decide what to do with an existing file. Returns a status or None to write."""
    if not path.exists():
        return None
    if same_content:
        return "unchanged"
    if not force:
        raise OverwriteRefused(
            f"{path} already exists with different content. "
            "Inspect it, then re-run with --force to replace it."
        )
    return None


def write_bytes_safely(path: Path, data: bytes, force: bool = False) -> str:
    """Write ``data`` to ``path`` unless an existing, different file is there."""
    path = Path(path)
    existed = path.exists()
    same = existed and path.read_bytes() == data
    status = _check_existing(path, same, force)
    if status:
        return status
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return "overwritten" if existed else "created"


def write_csv_safely(df: pd.DataFrame, path: Path, force: bool = False) -> str:
    return write_bytes_safely(path, dataframe_to_csv_bytes(df), force)


def json_bytes(obj: dict) -> bytes:
    """Deterministic, human-readable JSON serialisation."""
    text = json.dumps(obj, indent=2, ensure_ascii=False, default=_json_default) + "\n"
    return text.encode("utf-8")


def write_json_safely(obj: dict, path: Path, force: bool = False) -> str:
    return write_bytes_safely(path, json_bytes(obj), force)


def _json_default(value):
    """Convert NumPy scalars to plain Python for JSON."""
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    raise TypeError(f"Not JSON serialisable: {type(value)!r}")


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
def _normalise_cell(value):
    """Reduce a cell to a comparable form: None, a float, or a string."""
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (bool, np.bool_)):
        return str(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        return round(float(value), 6)
    return str(value)


def frames_equivalent(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    """True when two frames hold the same cells (numbers compared as floats).

    Used to compare an Excel file read back from disk with the frame that
    produced it, since Excel stores 799.0 as 799 and loses pandas dtypes.
    """
    if list(a.columns) != list(b.columns) or a.shape != b.shape:
        return False
    for col in a.columns:
        left = [_normalise_cell(v) for v in a[col].tolist()]
        right = [_normalise_cell(v) for v in b[col].tolist()]
        if left != right:
            return False
    return True


def read_excel_raw(path: Path) -> pd.DataFrame:
    """Read the first sheet, keeping each cell's own type (mixed columns stay mixed)."""
    return pd.read_excel(path, engine="openpyxl")


def _to_excel_bytes(df: pd.DataFrame, sheet_name: str) -> bytes:
    # Replace pandas missing markers with None so openpyxl writes empty cells.
    out = df.astype(object).where(df.notna(), None)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        out.to_excel(writer, index=False, sheet_name=sheet_name)
    return buffer.getvalue()


def would_conflict(path: Path, payload, kind: str) -> bool:
    """True if ``path`` exists and differs from what would be written.

    ``kind`` is "bytes" (payload is bytes) or "excel" (payload is a DataFrame).
    """
    path = Path(path)
    if not path.exists():
        return False
    if kind == "bytes":
        return path.read_bytes() != payload
    if kind == "excel":
        return not frames_equivalent(read_excel_raw(path), payload)
    raise ValueError(f"unknown kind {kind!r}")


def write_excel_safely(df: pd.DataFrame, path: Path, sheet_name: str = "Data",
                       force: bool = False) -> str:
    """Write ``df`` to .xlsx. Existing files are compared by cell content,
    because .xlsx bytes contain timestamps and differ on every save."""
    path = Path(path)
    existed = path.exists()
    same = existed and frames_equivalent(read_excel_raw(path), df)
    status = _check_existing(path, same, force)
    if status:
        return status
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_to_excel_bytes(df, sheet_name))
    return "overwritten" if existed else "created"
