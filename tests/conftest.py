"""Shared pytest fixtures.

``scripts/`` is put on ``sys.path`` by ``pytest.ini`` (``pythonpath = scripts``).
Generated data is built once per test session and cached.
"""

from __future__ import annotations

import json
from functools import lru_cache

import pytest

from generate_datasets import DATASETS, FIXTURE_MANIFEST_PATH, build_dataset

SPEC_BY_NAME = {spec.name: spec for spec in DATASETS}
DATASET_NAMES = list(SPEC_BY_NAME)


@lru_cache(maxsize=None)
def regenerated(name: str):
    """(dataframe, injection log) rebuilt in memory from the configured seed."""
    return build_dataset(SPEC_BY_NAME[name])


@lru_cache(maxsize=None)
def stored_metadata(name: str) -> dict:
    with open(SPEC_BY_NAME[name].metadata_path, encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(params=DATASET_NAMES)
def spec(request):
    """Parametrises a test over every main dataset."""
    return SPEC_BY_NAME[request.param]


@pytest.fixture(scope="session")
def fixture_manifest() -> dict:
    with open(FIXTURE_MANIFEST_PATH, encoding="utf-8") as fh:
        return json.load(fh)
