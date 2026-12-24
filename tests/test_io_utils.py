"""The writers must never silently overwrite different content."""

from __future__ import annotations

import pandas as pd
import pytest

from io_utils import (
    OverwriteRefused,
    frames_equivalent,
    read_excel_raw,
    write_bytes_safely,
    write_excel_safely,
)


def test_bytes_writer_lifecycle(tmp_path):
    target = tmp_path / "sub" / "file.csv"
    assert write_bytes_safely(target, b"a,b\n1,2\n") == "created"
    assert write_bytes_safely(target, b"a,b\n1,2\n") == "unchanged"
    with pytest.raises(OverwriteRefused):
        write_bytes_safely(target, b"a,b\n9,9\n")
    assert target.read_bytes() == b"a,b\n1,2\n"  # untouched after refusal
    assert write_bytes_safely(target, b"a,b\n9,9\n", force=True) == "overwritten"
    assert target.read_bytes() == b"a,b\n9,9\n"


def test_excel_writer_lifecycle(tmp_path):
    target = tmp_path / "data.xlsx"
    df = pd.DataFrame({"name": ["  padded", "x", None], "value": [1.5, None, 3.0]})
    assert write_excel_safely(df, target) == "created"
    assert frames_equivalent(read_excel_raw(target), df)
    assert write_excel_safely(df, target) == "unchanged"
    changed = df.assign(value=[9.0, 9.0, 9.0])
    with pytest.raises(OverwriteRefused):
        write_excel_safely(changed, target)
    assert write_excel_safely(changed, target, force=True) == "overwritten"
    assert frames_equivalent(read_excel_raw(target), changed)
