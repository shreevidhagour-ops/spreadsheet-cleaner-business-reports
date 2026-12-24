"""Engine calls behind the customer-facing extras.

* ``sample_report`` builds a real report from the bundled synthetic retail
  demo with the recommended settings, so the home page can show (and offer
  for download) an actual deliverable instead of a mock-up.
* ``preview_check`` validates a cleaning *preview* so the cleaning page can
  show a before/after comparison before anything is applied.

No Streamlit import: the pages cache these results themselves.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, replace

from components import insights
from components import services as S
from src.data_cleaner import CleaningResult
from src.presets import get_preset
from src.report_generator import verify_workbook
from src.validators import validate_dataset


@dataclass(frozen=True)
class SampleReport:
    data: bytes
    filename: str
    sheets: dict[str, tuple[int, int]]        # sheet -> (rows incl. header, columns)
    rows_before: int
    rows_after: int
    rows_removed: int
    cells_changed: int
    score_before: float | None
    score_after: float | None
    headline: dict[str, str]
    preview: "object"                         # first rows of the cleaned data


def sample_report(key: str = "retail") -> SampleReport:
    """Run the full workflow on a synthetic demo and return the finished report."""
    ds = S.load_demo_dataset(key)
    before = S.quality_for(ds, "original")
    ds.options = S.default_options(ds)
    ds.preview = S.run_cleaning(ds, ds.options)
    S.apply_preview(ds)
    after = S.quality_for(ds, "cleaned")
    data, info, _ = S.full_report(ds)
    sheets = verify_workbook(io.BytesIO(data), expected_sheets=info.sheets)
    business, _ = S.business_summary_for(ds, "cleaned")
    headline: dict[str, str] = {}
    if business is not None and key == "retail":
        m = business.metrics
        headline = {"Total revenue": insights.fmt_compact(m["total_revenue"]),
                    "Orders": f"{m['row_count']:,}",
                    "Average order value": f"{m['average_order_value']:,.2f}",
                    "Unique customers": f"{m['unique_customers']:,}"}
    return SampleReport(
        data=data, filename=f"SmartSheet_sample_{key}_report.xlsx", sheets=sheets,
        rows_before=ds.rows, rows_after=len(ds.cleaning.cleaned),
        rows_removed=ds.cleaning.rows_removed, cells_changed=ds.cleaning.cells_changed,
        score_before=before.overall, score_after=after.overall, headline=headline,
        preview=ds.cleaning.cleaned.head(6))


def preview_check(ds: S.Dataset, preview: CleaningResult,
                  options: S.CleaningOptions | None) -> insights.Snapshot:
    """Headline counts and score for a cleaning preview (nothing is applied)."""
    schema = get_preset(ds.preset_key).schema if ds.preset_key else None
    if schema is not None and options is not None:
        fills = {c: str(v) for c, (strategy, v) in options.missing_rules.items()
                 if strategy == "fill_value" and v is not None and str(v).strip()}
        allowed = {c: (*v, fills[c]) if c in fills else tuple(v)
                   for c, v in schema.allowed_values.items()}
        schema = replace(schema, allowed_values=allowed)
    summary = validate_dataset(preview.cleaned, schema)
    score = S.quality_score(preview.cleaned, schema)
    return insights.snapshot(summary, score.overall)


def original_snapshot(ds: S.Dataset) -> insights.Snapshot:
    return insights.snapshot(S.validation_for(ds, "original"), S.quality_for(ds, "original").overall)
