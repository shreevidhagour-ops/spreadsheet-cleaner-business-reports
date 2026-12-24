"""Generate every SmartSheet Phase 1 dataset, fixture and metadata file.

Usage (from the project root)::

    .venv\\Scripts\\python.exe scripts\\generate_datasets.py            # create / verify
    .venv\\Scripts\\python.exe scripts\\generate_datasets.py --dry-run  # report only
    .venv\\Scripts\\python.exe scripts\\generate_datasets.py --force    # replace changed files

The script works in three phases so it never leaves a half-written project:

1. Build every dataset, fixture and metadata document in memory.  Metadata is
   computed from the exact CSV bytes that will be written.
2. Compare each target with any file already on disk.  If an existing file
   differs and ``--force`` is not given, list the conflicts and stop without
   writing anything.
3. Write the files.  Files whose content is already identical are left alone.
"""

from __future__ import annotations

import argparse
import io
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Allow ``python scripts/generate_datasets.py`` from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

import config as C  # noqa: E402
from fixtures import build_fixtures, describe_fixture  # noqa: E402
from generators import (  # noqa: E402
    generate_inventory_management,
    generate_retail_sales,
    generate_student_management,
)
from io_utils import (  # noqa: E402
    dataframe_to_csv_bytes,
    json_bytes,
    sha256_bytes,
    would_conflict,
    write_bytes_safely,
    write_excel_safely,
    write_json_safely,
)
from rules import RULES, load_raw_csv  # noqa: E402


@dataclass(frozen=True)
class DatasetSpec:
    """Everything needed to build one dataset and its metadata."""

    name: str
    kind: str            # key into rules.RULES
    role: str            # "demo" or "validation"
    directory: Path
    seed: int
    plan: dict
    generator: Callable
    description: str

    @property
    def csv_path(self) -> Path:
        return self.directory / f"{self.name}.csv"

    @property
    def xlsx_path(self) -> Path:
        return self.directory / f"{self.name}.xlsx"

    @property
    def metadata_path(self) -> Path:
        return C.METADATA_DIR / f"{self.name}_metadata.json"


DATASETS: list[DatasetSpec] = [
    DatasetSpec("retail_sales", "retail", "demo", C.DEMO_DIR, C.SEED_RETAIL,
                C.RETAIL_PLAN, generate_retail_sales,
                "Retail sales orders for 2025 (development / demo data)."),
    DatasetSpec("student_management", "students", "demo", C.DEMO_DIR, C.SEED_STUDENTS,
                C.STUDENT_PLAN, generate_student_management,
                "Fictional school records: attendance and fees."),
    DatasetSpec("inventory_management", "inventory", "demo", C.DEMO_DIR, C.SEED_INVENTORY,
                C.INVENTORY_PLAN, generate_inventory_management,
                "Warehouse stock, costs, prices and suppliers."),
    DatasetSpec("retail_validation", "retail", "validation", C.VALIDATION_DIR,
                C.SEED_RETAIL_VALIDATION, C.RETAIL_VALIDATION_PLAN, generate_retail_sales,
                "Independent retail hold-out set for 2026: different seed, order IDs, "
                "customers, year, size and anomaly mix. Not derived from retail_sales."),
]

FIXTURE_MANIFEST_PATH = C.METADATA_DIR / "fixtures_manifest.json"


def rel(path: Path) -> str:
    """Path relative to the project root, with forward slashes."""
    return path.relative_to(C.PROJECT_ROOT).as_posix()


def build_dataset(spec: DatasetSpec) -> tuple[pd.DataFrame, dict]:
    """Generate one dataset in memory. Returns (dataframe, injection log)."""
    return spec.generator(spec.seed, spec.plan)


def _plan_for_json(plan: dict) -> dict:
    """Plans use (column, rule) tuple keys; turn them into 'column.rule'."""
    out = {k: v for k, v in plan.items() if k != "anomalies"}
    anomalies = {}
    for section, counts in plan["anomalies"].items():
        anomalies[section] = {(".".join(k) if isinstance(k, tuple) else k): v
                              for k, v in counts.items()}
    out["anomalies"] = anomalies
    return out


def build_metadata(spec: DatasetSpec, csv_bytes: bytes, injection_log: dict) -> dict:
    """Compute metadata and expected results from the dataset's CSV bytes."""
    rules = RULES[spec.kind]
    raw = load_raw_csv(io.BytesIO(csv_bytes))
    profile = rules["profile"](raw)
    cleaned, steps = rules["clean"](raw)
    return {
        "dataset": spec.name,
        "role": spec.role,
        "description": spec.description,
        "generator_version": C.GENERATOR_VERSION,
        "seed": spec.seed,
        "generation_plan": _plan_for_json(spec.plan),
        "files": {"csv": rel(spec.csv_path), "xlsx": rel(spec.xlsx_path)},
        "csv_sha256": sha256_bytes(csv_bytes),
        **profile,
        "injected_anomalies": injection_log,
        "cleaning_assumptions": rules["assumptions"],
        "cleaning_steps": steps,
        "expected_row_count_after_cleaning": int(len(cleaned)),
        "expected_summary_statistics": rules["summarize"](cleaned),
    }


def plan_outputs() -> list[tuple[Path, object, str, str]]:
    """Build every output in memory: (path, payload, kind, label)."""
    targets: list[tuple[Path, object, str, str]] = []
    for spec in DATASETS:
        df, log = build_dataset(spec)
        csv_bytes = dataframe_to_csv_bytes(df)
        meta = build_metadata(spec, csv_bytes, log)
        targets += [
            (spec.csv_path, csv_bytes, "bytes", spec.name),
            (spec.xlsx_path, df, "excel", spec.name),
            (spec.metadata_path, meta, "json", spec.name),
        ]

    manifest = {"generator_version": C.GENERATOR_VERSION, "seed": C.SEED_FIXTURES,
                "fixtures": []}
    for name, (data, description, handling) in build_fixtures(C.SEED_FIXTURES).items():
        targets.append((C.FIXTURES_DIR / name, data, "bytes", "fixture"))
        manifest["fixtures"].append(describe_fixture(name, data, description, handling))
    targets.append((FIXTURE_MANIFEST_PATH, manifest, "json", "fixture"))
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--force", action="store_true",
                        help="replace existing files whose content differs")
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would change without writing")
    args = parser.parse_args(argv)

    targets = plan_outputs()

    conflicts = []
    for path, payload, kind, _ in targets:
        if kind == "json":
            if would_conflict(path, json_bytes(payload), "bytes"):
                conflicts.append(path)
        elif would_conflict(path, payload, kind):
            conflicts.append(path)

    if args.dry_run:
        for path, *_ in targets:
            state = "differs" if path in conflicts else ("same" if path.exists() else "new")
            print(f"{state:8} {rel(path)}")
        return 1 if conflicts else 0

    if conflicts and not args.force:
        print("Refusing to overwrite files whose content differs:")
        for path in conflicts:
            print(f"  {rel(path)}")
        print("Inspect them, then re-run with --force to replace them. Nothing was written.")
        return 1

    for path, payload, kind, label in targets:
        if kind == "bytes":
            status = write_bytes_safely(path, payload, force=args.force)
        elif kind == "excel":
            status = write_excel_safely(payload, path, force=args.force)
        else:
            status = write_json_safely(payload, path, force=args.force)
        print(f"{status:11} {rel(path)}")

    print("\nRow counts:")
    for spec in DATASETS:
        raw = load_raw_csv(spec.csv_path)
        print(f"  {spec.name:22} {len(raw):5} rows x {raw.shape[1]} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
