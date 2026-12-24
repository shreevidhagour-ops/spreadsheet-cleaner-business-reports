"""Fixed seeds must reproduce the data byte-for-byte."""

from __future__ import annotations

import pandas as pd

import config as C
from conftest import regenerated
from fixtures import build_fixtures
from generate_datasets import main
from io_utils import dataframe_to_csv_bytes


def test_regenerated_csv_matches_file_on_disk(spec):
    df, _ = regenerated(spec.name)
    assert dataframe_to_csv_bytes(df) == spec.csv_path.read_bytes()


def test_same_seed_gives_identical_data_and_log(spec):
    df1, log1 = spec.generator(spec.seed, spec.plan)
    df2, log2 = spec.generator(spec.seed, spec.plan)
    pd.testing.assert_frame_equal(df1, df2)
    assert log1 == log2


def test_different_seed_gives_different_data(spec):
    df1, _ = spec.generator(spec.seed, spec.plan)
    df2, _ = spec.generator(spec.seed + 1, spec.plan)
    assert not df1.equals(df2)


def test_fixtures_reproducible_and_match_disk():
    first = build_fixtures(C.SEED_FIXTURES)
    second = build_fixtures(C.SEED_FIXTURES)
    for name, (data, _, _) in first.items():
        assert data == second[name][0], name
        assert (C.FIXTURES_DIR / name).read_bytes() == data, name


def test_generation_script_reports_everything_up_to_date(capsys):
    """--dry-run rebuilds all outputs in memory and compares them with disk."""
    exit_code = main(["--dry-run"])
    out = capsys.readouterr().out
    assert exit_code == 0, out
    assert "differs" not in out and "new" not in out.split()
