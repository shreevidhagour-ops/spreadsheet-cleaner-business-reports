"""Load CSV and Excel files into DataFrames, with clear, user-friendly errors.

Every cell is loaded as **text** (or missing), whatever the file type.  This
is deliberate: an upload's raw values (``"1,299"``, ``"TBD"``, ``" Pune "``)
must survive loading unchanged so the validators can report them and the
cleaner can decide what to do with them.  Typed Excel cells are converted to
text the same way every time (``749`` -> ``"749"``, a date -> ``"2025-06-01"``).

Every problem is raised as a ``DataLoadError`` subclass whose message can be
shown to an end user as is.  Non-fatal observations (a fallback encoding,
duplicated headers, blank rows dropped from a sheet, ...) are returned in
``LoadedData.warnings``.

Accepted sources: a path (``str`` / ``Path``), raw ``bytes`` plus a file name,
or a file-like object with ``read()`` and ``name`` (such as a Streamlit
``UploadedFile``).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import BinaryIO, Sequence, Union

import numpy as np
import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException

Source = Union[str, Path, bytes, bytearray, BinaryIO]

CSV_EXTENSIONS = (".csv",)
EXCEL_EXTENSIONS = (".xlsx", ".xlsm")
SUPPORTED_EXTENSIONS = CSV_EXTENSIONS + EXCEL_EXTENSIONS

_UNSUPPORTED_HINTS = {
    ".xls": "Old-style .xls workbooks are not supported. Open the file in Excel and "
            "save it as .xlsx, or export it as CSV.",
    ".xlsb": "Binary .xlsb workbooks are not supported. Save the file as .xlsx or CSV.",
    ".ods": "OpenDocument spreadsheets are not supported. Save the file as .xlsx or CSV.",
    ".numbers": "Apple Numbers files are not supported. Export the file as .xlsx or CSV.",
    ".txt": "Plain .txt files are not supported. If it contains comma-separated data, "
            "rename it to .csv.",
}

# Tried in this order when no encoding is given.  cp1252 (Windows "ANSI") is
# what older Excel versions use when saving "CSV"; it is only tried after
# UTF-8 fails, and a warning says so.
_FALLBACK_ENCODINGS = ("utf-8", "cp1252")
_DELIMITER_CANDIDATES = (",", ";", "\t", "|")


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
class DataLoadError(Exception):
    """Base class.  ``str(error)`` is a message suitable for end users."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class UnsupportedFileTypeError(DataLoadError):
    """The file extension is not one SmartSheet can read."""


class EmptyFileError(DataLoadError):
    """The file (or sheet) contains nothing at all."""


class FileEncodingError(DataLoadError):
    """The file's text could not be decoded."""


class FileParseError(DataLoadError):
    """The file is not valid CSV / Excel (corrupt, binary, ragged rows...)."""


class FileTooLargeError(DataLoadError):
    """The file is larger than the configured limit."""


class MissingColumnsError(DataLoadError):
    """One or more required columns are absent."""

    def __init__(self, missing: Sequence[str], found: Sequence[str]) -> None:
        self.missing = list(missing)
        self.found = list(found)
        noun = "column" if len(self.missing) == 1 else "columns"
        message = (f"The file is missing {len(self.missing)} required {noun}: "
                   f"{', '.join(self.missing)}.")
        hints = _similar_column_hints(self.missing, self.found)
        if hints:
            message += " Possible matches: " + "; ".join(hints) + "."
        super().__init__(message)


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #
@dataclass
class LoadedData:
    """A loaded table plus how it was read."""

    df: pd.DataFrame
    source_name: str
    file_type: str                      # "csv" or "excel"
    encoding: str | None = None         # CSV only
    delimiter: str | None = None        # CSV only
    sheet_name: str | None = None       # Excel only
    sheet_names: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        return int(len(self.df))

    @property
    def column_count(self) -> int:
        return int(self.df.shape[1])

    @property
    def has_rows(self) -> bool:
        return len(self.df) > 0


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def detect_file_type(filename: str) -> str:
    """Return ``"csv"`` or ``"excel"`` from a file name, or raise
    ``UnsupportedFileTypeError`` with advice on what to do instead."""
    ext = Path(str(filename)).suffix.lower()
    if ext in CSV_EXTENSIONS:
        return "csv"
    if ext in EXCEL_EXTENSIONS:
        return "excel"
    if not ext:
        raise UnsupportedFileTypeError(
            f"'{Path(str(filename)).name}' has no file extension. "
            f"Upload a {', '.join(SUPPORTED_EXTENSIONS)} file.")
    hint = _UNSUPPORTED_HINTS.get(ext, f"Upload a {', '.join(SUPPORTED_EXTENSIONS)} file.")
    raise UnsupportedFileTypeError(f"'{ext}' files are not supported. {hint}")


def load_file(
    source: Source,
    *,
    filename: str | None = None,
    required_columns: Sequence[str] | None = None,
    sheet_name: str | int = 0,
    encoding: str | None = None,
    delimiter: str | None = None,
    max_size_bytes: int | None = None,
    normalize_headers: bool = False,
    allow_no_rows: bool = True,
) -> LoadedData:
    """Load a CSV or Excel file as a text DataFrame.

    Parameters
    ----------
    source:
        Path, bytes, or a file-like object (``read()`` + ``name``).
    filename:
        Name used for type detection and messages.  Required for bytes.
    required_columns:
        Columns that must exist; otherwise ``MissingColumnsError`` is raised.
    sheet_name:
        Excel sheet name or 0-based index (default: the first sheet).
    encoding:
        CSV encoding.  ``None`` detects UTF-8 (with or without BOM), UTF-16
        (BOM) and falls back to Windows-1252 with a warning.
    delimiter:
        CSV delimiter.  ``None`` detects ``,`` ``;`` tab or ``|`` from the header.
    max_size_bytes:
        Reject files larger than this.
    normalize_headers:
        Strip whitespace around column names (reported in ``warnings``).
    allow_no_rows:
        If False, a file with headers but no data rows raises ``EmptyFileError``.
    """
    data, name = _read_source(source, filename)
    file_type = detect_file_type(name)

    if max_size_bytes is not None and len(data) > max_size_bytes:
        raise FileTooLargeError(
            f"'{name}' is {_human_size(len(data))}, which is over the "
            f"{_human_size(max_size_bytes)} limit.")
    if len(data) == 0:
        raise EmptyFileError(f"'{name}' is empty (0 bytes). Choose a file that contains data.")

    if file_type == "csv":
        loaded = _load_csv(data, name, encoding=encoding, delimiter=delimiter)
    else:
        loaded = _load_excel(data, name, sheet_name=sheet_name)

    if normalize_headers:
        _normalize_headers(loaded)

    if not loaded.has_rows:
        where = f"sheet '{loaded.sheet_name}' of '{name}'" if loaded.sheet_name else f"'{name}'"
        if not allow_no_rows:
            raise EmptyFileError(f"{where} has column headers but no data rows.")
        loaded.warnings.append(f"{where} has column headers but no data rows.")

    if required_columns:
        check_required_columns(loaded.df, required_columns)
    return loaded


def load_csv(source: Source, **kwargs) -> LoadedData:
    """``load_file`` for a source that must be CSV."""
    return _load_checked(source, "csv", **kwargs)


def load_excel(source: Source, **kwargs) -> LoadedData:
    """``load_file`` for a source that must be an Excel workbook."""
    return _load_checked(source, "excel", **kwargs)


def find_missing_columns(columns: Sequence[str], required: Sequence[str]) -> list[str]:
    """Required column names that are not in ``columns`` (exact match), in order."""
    present = set(map(str, columns))
    return [c for c in required if c not in present]


def check_required_columns(df: pd.DataFrame, required: Sequence[str]) -> None:
    """Raise ``MissingColumnsError`` if any required column is absent."""
    missing = find_missing_columns(list(df.columns), required)
    if missing:
        raise MissingColumnsError(missing, [str(c) for c in df.columns])


def list_excel_sheets(source: Source, *, filename: str | None = None) -> list[str]:
    """Sheet names of a workbook, in workbook order."""
    data, name = _read_source(source, filename)
    if detect_file_type(name) != "excel":
        raise UnsupportedFileTypeError(f"'{name}' is not an Excel workbook.")
    if not data:
        raise EmptyFileError(f"'{name}' is empty (0 bytes).")
    with _open_workbook(data, name) as book:
        return list(book.sheet_names)


def decode_text(data: bytes, encoding: str | None = None) -> tuple[str, str, list[str]]:
    """Decode CSV bytes.  Returns ``(text, encoding used, warnings)``."""
    if encoding:
        try:
            return data.decode(encoding), encoding, []
        except LookupError:
            raise DataLoadError(f"'{encoding}' is not a known text encoding.") from None
        except UnicodeDecodeError as exc:
            raise FileEncodingError(
                f"The file could not be read as {encoding} text (invalid byte at "
                f"position {exc.start}). Try another encoding, or save the file "
                "as 'CSV UTF-8' and upload it again.") from None

    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig", []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16"), "utf-16", []
        except UnicodeDecodeError:
            raise FileEncodingError(
                "The file starts with a UTF-16 marker but its text is damaged. "
                "Save it as 'CSV UTF-8' and upload it again.") from None

    for enc in _FALLBACK_ENCODINGS:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        warnings = [] if enc == "utf-8" else [
            f"The file is not UTF-8; it was read as {enc} (Windows-1252). Check that "
            "accented or special characters look right."]
        return text, enc, warnings
    raise FileEncodingError(
        "The file's text encoding could not be recognised. Save it as 'CSV UTF-8' "
        "and upload it again.")


# --------------------------------------------------------------------------- #
# CSV
# --------------------------------------------------------------------------- #
def _load_csv(data: bytes, name: str, *, encoding: str | None,
              delimiter: str | None) -> LoadedData:
    if data.startswith(b"PK\x03\x04"):
        raise FileParseError(
            f"'{name}' looks like an Excel workbook, not a CSV file. "
            "Rename it to .xlsx, or export it from Excel as CSV.")
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise FileParseError(
            f"'{name}' contains binary data and is not a readable CSV file.")

    text, used_encoding, warnings = decode_text(data, encoding)
    if not text.strip():
        raise EmptyFileError(f"'{name}' contains only blank lines or spaces.")

    header_line = next(line for line in text.splitlines() if line.strip())
    sep = delimiter or _detect_delimiter(header_line)

    try:
        df = pd.read_csv(io.StringIO(text), dtype=str, sep=sep, keep_default_na=True)
    except pd.errors.EmptyDataError:
        raise EmptyFileError(f"'{name}' contains no columns or data.") from None
    except pd.errors.ParserError as exc:
        raise FileParseError(
            f"'{name}' could not be read as CSV: {_parser_detail(exc)} Check that every "
            "row has the same number of columns and that quotes are closed.") from None

    header = next(csv.reader([header_line], delimiter=sep))
    dupes = sorted({h for h in header if header.count(h) > 1})
    if dupes:
        warnings.append(
            "Duplicate column names were renamed so each is unique: "
            + ", ".join(dupes) + " (later copies get a .1, .2 suffix).")
    unnamed = [c for c in df.columns if str(c).startswith("Unnamed: ")]
    if unnamed:
        warnings.append(f"{len(unnamed)} column(s) have no header: {', '.join(unnamed)}.")
    if sep != ",":
        warnings.append(f"Detected {_delimiter_name(sep)} as the delimiter.")

    return LoadedData(df=df, source_name=name, file_type="csv", encoding=used_encoding,
                      delimiter=sep, warnings=warnings)


def _detect_delimiter(header_line: str) -> str:
    counts = {d: header_line.count(d) for d in _DELIMITER_CANDIDATES}
    best = max(counts, key=lambda d: (counts[d], d == ","))
    return best if counts[best] > 0 else ","


def _delimiter_name(sep: str) -> str:
    return {"\t": "tab", ";": "semicolon (;)", "|": "pipe (|)"}.get(sep, repr(sep))


def _parser_detail(exc: Exception) -> str:
    msg = str(exc).strip().splitlines()[-1] if str(exc).strip() else "invalid structure"
    match = re.search(r"Expected (\d+) fields in line (\d+), saw (\d+)", msg)
    if match:
        expected, line, saw = match.groups()
        return f"line {line} has {saw} values but the header has {expected}."
    return msg.rstrip(".") + "."


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
def _open_workbook(data: bytes, name: str) -> pd.ExcelFile:
    try:
        return pd.ExcelFile(io.BytesIO(data), engine="openpyxl")
    except (zipfile.BadZipFile, InvalidFileException, KeyError, ValueError, OSError) as exc:
        raise FileParseError(
            f"'{name}' could not be opened as an Excel workbook. It may be damaged, "
            "password-protected, or not really an .xlsx file.") from exc


def _load_excel(data: bytes, name: str, *, sheet_name: str | int) -> LoadedData:
    with _open_workbook(data, name) as book:
        sheets = list(book.sheet_names)
        if isinstance(sheet_name, int):
            if not 0 <= sheet_name < len(sheets):
                raise DataLoadError(
                    f"'{name}' has {len(sheets)} sheet(s); sheet number {sheet_name + 1} "
                    "does not exist.")
            chosen = sheets[sheet_name]
        else:
            if sheet_name not in sheets:
                raise DataLoadError(
                    f"'{name}' has no sheet named '{sheet_name}'. Available sheets: "
                    f"{', '.join(sheets)}.")
            chosen = sheet_name
        grid = pd.read_excel(book, sheet_name=chosen, header=None, dtype=object)

    if grid.empty or grid.isna().all().all():
        raise EmptyFileError(f"Sheet '{chosen}' of '{name}' is empty.")

    warnings: list[str] = []
    # Drop columns with neither a header nor any data (formatting leftovers).
    header_cells = grid.iloc[0]
    keep = [c for c in grid.columns if not (pd.isna(header_cells[c]) and grid[c].isna().all())]
    if len(keep) < grid.shape[1]:
        warnings.append(f"Ignored {grid.shape[1] - len(keep)} completely empty column(s).")
    grid = grid[keep]

    header = [_header_text(v, i) for i, v in enumerate(grid.iloc[0])]
    body = grid.iloc[1:]
    blank_rows = body.isna().all(axis=1)
    if blank_rows.any():
        warnings.append(f"Ignored {int(blank_rows.sum())} completely blank row(s).")
        body = body[~blank_rows]

    columns = _dedupe_names(header, warnings)
    frame = pd.DataFrame(
        {col: pd.Series([_cell_to_text(v) for v in body[src]], dtype="str")
         for col, src in zip(columns, body.columns)},
        columns=columns,
    )
    frame.index = pd.RangeIndex(len(frame))
    unnamed = [c for c in columns if c.startswith("Unnamed: ")]
    if unnamed:
        warnings.append(f"{len(unnamed)} column(s) have no header: {', '.join(unnamed)}.")
    return LoadedData(df=frame, source_name=name, file_type="excel", sheet_name=chosen,
                      sheet_names=sheets, warnings=warnings)


def _header_text(value, position: int) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return f"Unnamed: {position}"
    text = _cell_to_text(value)
    return text if text else f"Unnamed: {position}"


def _dedupe_names(names: list[str], warnings: list[str]) -> list[str]:
    """Rename repeated headers 'X', 'X' -> 'X', 'X.1' (same as pandas does for CSV)."""
    seen: dict[str, int] = {}
    out, dupes = [], set()
    for n in names:
        if n in seen:
            dupes.add(n)
            seen[n] += 1
            candidate = f"{n}.{seen[n]}"
            while candidate in seen:
                seen[n] += 1
                candidate = f"{n}.{seen[n]}"
            seen[candidate] = 0
            out.append(candidate)
        else:
            seen[n] = 0
            out.append(n)
    if dupes:
        warnings.append(
            "Duplicate column names were renamed so each is unique: "
            + ", ".join(sorted(dupes)) + " (later copies get a .1, .2 suffix).")
    return out


def _cell_to_text(value) -> str | None:
    """Convert one Excel cell to text, consistently with how CSV stores it."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (bool, np.bool_)):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        if np.isnan(value):
            return None
        f = float(value)
        return str(int(f)) if f.is_integer() and abs(f) < 1e15 else repr(f)
    if isinstance(value, (pd.Timestamp, datetime)):
        if pd.isna(value):
            return None
        if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
            return value.strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    return str(value)


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
def _load_checked(source: Source, expected: str, **kwargs) -> LoadedData:
    data, name = _read_source(source, kwargs.pop("filename", None))
    actual = detect_file_type(name)
    if actual != expected:
        raise UnsupportedFileTypeError(
            f"'{name}' is a{'n' if actual == 'excel' else ''} {actual} file, "
            f"but a{'n' if expected == 'excel' else ''} {expected} file was expected.")
    return load_file(data, filename=name, **kwargs)


def _read_source(source: Source, filename: str | None) -> tuple[bytes, str]:
    if isinstance(source, (str, Path)):
        path = Path(source)
        name = filename or path.name
        if not path.exists():
            raise DataLoadError(f"File not found: '{path}'.")
        if path.is_dir():
            raise DataLoadError(f"'{path}' is a folder, not a file.")
        try:
            return path.read_bytes(), name
        except PermissionError:
            raise DataLoadError(
                f"'{name}' could not be opened. It may be open in another program "
                "(such as Excel); close it and try again.") from None
    if isinstance(source, (bytes, bytearray)):
        if not filename:
            raise ValueError("filename is required when loading from bytes")
        return bytes(source), filename
    if hasattr(source, "read"):
        name = filename or getattr(source, "name", None)
        if not name:
            raise ValueError("filename is required for a file object without a name")
        if hasattr(source, "seek"):
            try:
                source.seek(0)
            except (OSError, ValueError):
                pass
        data = source.read()
        if isinstance(data, str):
            data = data.encode("utf-8")
        return bytes(data), Path(str(name)).name
    raise TypeError(f"Cannot load from {type(source).__name__}; pass a path, bytes or file.")


def _normalize_headers(loaded: LoadedData) -> None:
    renamed = {c: str(c).strip() for c in loaded.df.columns if str(c) != str(c).strip()}
    if not renamed:
        return
    new_names = [renamed.get(c, c) for c in loaded.df.columns]
    if len(set(new_names)) != len(new_names):
        loaded.warnings.append(
            "Column names were not trimmed because trimming would create duplicates.")
        return
    loaded.df = loaded.df.rename(columns=renamed)
    loaded.warnings.append(
        "Trimmed spaces around column names: "
        + ", ".join(f"'{old}' -> '{new}'" for old, new in renamed.items()) + ".")


def _canonical_name(name: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(name)).lower()


def _similar_column_hints(missing: Sequence[str], found: Sequence[str]) -> list[str]:
    by_key: dict[str, str] = {}
    for col in found:
        by_key.setdefault(_canonical_name(col), col)
    hints = []
    for req in missing:
        match = by_key.get(_canonical_name(req))
        if match is not None:
            hints.append(f"'{match}' for '{req}'")
    return hints


def _human_size(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} bytes" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} bytes"  # pragma: no cover
