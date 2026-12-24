"""Helpers for injecting controlled data-quality problems.

Design rule: each anomaly is applied to its *own* set of rows, drawn without
replacement from one random permutation (``RowAllocator``).  Because anomalies
never overlap, the number of rows affected by each one is known exactly, which
lets tests check the profiler against the injection log one-to-one.
"""

from __future__ import annotations

import numpy as np


class RowAllocator:
    """Hands out disjoint row positions from a seeded random permutation."""

    def __init__(self, rng: np.random.Generator, n_rows: int) -> None:
        self._order = rng.permutation(n_rows)
        self._pos = 0

    def take(self, k: int) -> list[int]:
        """Return ``k`` row positions that have not been handed out before."""
        if k < 0:
            raise ValueError("k must be non-negative")
        if self._pos + k > len(self._order):
            raise ValueError(
                f"Not enough clean rows left: requested {k}, "
                f"{len(self._order) - self._pos} remaining"
            )
        rows = self._order[self._pos:self._pos + k]
        self._pos += k
        return [int(r) for r in rows]

    @property
    def remaining(self) -> int:
        return len(self._order) - self._pos


def pick(rng: np.random.Generator, options: list):
    """Choose one element of ``options`` and return it as a plain Python value."""
    return options[int(rng.integers(len(options)))]


def _alternating_case(value: str) -> str:
    """'Mumbai' -> 'mUmBaI' (lower-case first, then alternate)."""
    out, upper = [], False
    for ch in value:
        if ch.isalpha():
            out.append(ch.upper() if upper else ch.lower())
            upper = not upper
        else:
            out.append(ch)
    return "".join(out)


def case_variant(value: str, rng: np.random.Generator) -> str:
    """Return a mis-capitalised version of ``value`` that differs from it."""
    options = [value.lower(), value.upper(), _alternating_case(value)]
    options = [o for o in options if o != value]
    if not options:  # e.g. a value with no letters
        raise ValueError(f"Cannot build a case variant of {value!r}")
    return pick(rng, options)


_WHITESPACE_PATTERNS = ("  {}", "{}  ", " {} ", "   {}   ", "{} ")


def whitespace_variant(value: str, rng: np.random.Generator) -> str:
    """Return ``value`` padded with leading and/or trailing spaces."""
    return pick(rng, list(_WHITESPACE_PATTERNS)).format(value)


def empty_injection_log() -> dict:
    """Skeleton for the ground-truth record of what was injected.

    Its keys mirror the profiler output in ``rules.py`` so the two can be
    compared directly.
    """
    return {
        "duplicate_row_count": 0,
        "duplicate_id_count": 0,
        "missing_values_per_column": {},
        "invalid_values_per_column": {},
        "formatting_issues_per_column": {},
    }


def log_count(log: dict, section: str, column: str, rule: str | None, n: int) -> None:
    """Add ``n`` affected rows to the injection log."""
    if rule is None:
        log[section][column] = log[section].get(column, 0) + n
    else:
        col = log[section].setdefault(column, {})
        col[rule] = col.get(rule, 0) + n
