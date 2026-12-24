"""Analysis: generic profiling for any dataset, business views for known types."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts, insights
from components import services as S
from components import state, ui
from src.data_analyzer import BusinessSummary, date_distribution
from src.schema import parse_numeric

ui.page_header("Business insights", "The figures that matter for your data, with charts and "
               "plain-language takeaways. Business views appear for retail, student and "
               "inventory data; every dataset gets the general profile.",
               eyebrow="Step 5 of 6", step="insights")
ds = ui.require_dataset("analyse it")
state.mark_step(ds, "insights")
ui.dataset_banner(ds)

which = ui.version_picker(ds, "analysis_version", "Analyse")
analysis, typed, converted = S.analysis_for(ds, which)
if which == "original" and converted:
    st.caption("For analysis only, text columns whose values are all numbers or dates are read "
               "as such: " + ", ".join(converted) + ". The data itself is not changed.")

summary, reason = S.business_summary_for(ds, which)
tab_names = ["Overview", "Numbers", "Categories", "Dates"]
if summary is not None:
    tab_names.insert(0, f"{ds.preset_label} insights")
tabs = dict(zip(tab_names, st.tabs(tab_names)))

# --------------------------------------------------------------------------- #
# Business views
# --------------------------------------------------------------------------- #
MONEY = ",.2f"


def money(x) -> str:
    return S.fmt_num(x, 2)


def short(x) -> str:
    """Compact amount for a card (3.90M); the full figure goes in the card's note."""
    return insights.fmt_compact(x)


def retail_view(s: BusinessSummary) -> None:
    m, t = s.metrics, s.tables
    ui.metric_cards([
        ("Total revenue", short(m["total_revenue"]), money(m["total_revenue"])),
        ("Orders", S.fmt_int(m["row_count"]), ""),
        ("Average order value", money(m["average_order_value"]),
         f"median {money(m['median_order_value'])}"),
        ("Units sold", S.fmt_int(m.get("total_quantity")), ""),
        ("Unique customers", S.fmt_int(m.get("unique_customers")), "excluding 'Unknown'"),
    ])
    if m.get("order_date_min"):
        st.caption(f"Orders from {m['order_date_min']} to {m['order_date_max']}. "
                   "Amounts are in the file's own currency.")
    if "revenue_by_month" in t and len(t["revenue_by_month"]):
        with st.container(border=True):
            st.markdown("##### Revenue by month")
            rm = t["revenue_by_month"]
            ui.chart(charts.line_trend(rm["month"], rm["revenue"], x_label="Month",
                                       y_label="Revenue", value_format=MONEY), key="rev_month")
    c1, c2 = st.columns(2, gap="large")
    with c1, st.container(border=True):
        st.markdown("##### Revenue by category")
        rc = t.get("revenue_by_category")
        if rc is not None:
            ui.chart(charts.ranked_bars(rc["category"], rc["revenue"], value_label="Revenue",
                                        value_format=MONEY,
                                        extra={"Orders": rc["orders"],
                                               "Share": [f"{v:.1f}%" for v in rc["revenue_share_percentage"]]}),
                     key="rev_cat")
    with c2, st.container(border=True):
        st.markdown("##### Top products by units sold")
        tp = t.get("top_products")
        if tp is not None:
            ui.chart(charts.ranked_bars(tp["product"], tp["quantity"], value_label="Units sold",
                                        extra={"Revenue": [money(v) for v in tp["revenue"]]}),
                     key="top_products")
    c3, c4 = st.columns(2, gap="large")
    with c3, st.container(border=True):
        st.markdown("##### Revenue by city")
        rcity = t.get("revenue_by_city")
        if rcity is not None:
            ui.chart(charts.ranked_bars(rcity["city"], rcity["revenue"], value_label="Revenue",
                                        value_format=MONEY, extra={"Orders": rcity["orders"]}),
                     key="rev_city")
    with c4, st.container(border=True):
        st.markdown("##### Revenue by payment method")
        rp = t.get("revenue_by_payment_method")
        if rp is not None:
            ui.chart(charts.ranked_bars(rp["payment_method"], rp["revenue"], value_label="Revenue",
                                        value_format=MONEY, extra={"Orders": rp["orders"]}),
                     key="rev_pay")


def student_view(s: BusinessSummary) -> None:
    m, t = s.metrics, s.tables
    low_key = next(k for k in m if k.startswith("low_attendance_count_below_"))
    ui.metric_cards([
        ("Students", S.fmt_int(m["row_count"]), ""),
        ("Average attendance", S.fmt_pct(m["average_attendance_percentage"]),
         f"{S.fmt_int(m['students_missing_attendance'])} without a record"),
        ("Below 75% attendance", S.fmt_int(m[low_key]), "students"),
        ("Fee collection rate", S.fmt_pct(m["collection_rate_percentage"]),
         f"{short(m['total_fee_collected'])} of {short(m['total_fee_billed'])} collected"),
        ("Outstanding fees", short(m["total_fee_outstanding"]), money(m["total_fee_outstanding"])),
    ])
    by_class = t.get("by_class")
    if by_class is not None and len(by_class):
        c1, c2 = st.columns(2, gap="large")
        with c1, st.container(border=True):
            st.markdown("##### Average attendance by class")
            ui.chart(charts.vertical_bars(by_class["class"], by_class["average_attendance"],
                                          value_label="Average attendance", category_label="Class",
                                          value_format=".1f", suffix="%", y_range=(0, 100)),
                     key="att_class")
        with c2, st.container(border=True):
            st.markdown("##### Fees billed and collected by class")
            ui.chart(charts.grouped_bars(by_class["class"],
                                         {"Billed": by_class["fee_billed"].tolist(),
                                          "Collected": by_class["fee_collected"].tolist()},
                                         value_label="Fees", category_label="Class",
                                         value_format=MONEY), key="fees_class")
    c3, c4 = st.columns(2, gap="large")
    with c3, st.container(border=True):
        st.markdown("##### Fee status")
        fs = t.get("fee_status")
        if fs is not None:
            ui.chart(charts.ranked_bars(fs["value"], fs["count"], value_label="Students",
                                        extra={"Share": [f"{p:.1f}%" for p in fs["percentage"]]}),
                     key="fee_status")
    with c4, st.container(border=True):
        st.markdown("##### Lowest attendance")
        low = t.get("low_attendance")
        if low is None or low.empty:
            st.success("No student is below the threshold.")
        else:
            ui.table(low.head(50), height=300)
    out = t.get("outstanding_fees")
    if out is not None and len(out):
        with st.expander(f"Students with outstanding fees ({len(out)})"):
            ui.table(out, height=320)


def inventory_view(s: BusinessSummary, df: pd.DataFrame) -> None:
    m, t = s.metrics, s.tables
    ui.metric_cards([
        ("Products", S.fmt_int(m["row_count"]), ""),
        ("Units in stock", S.fmt_int(m["total_stock_units"]), ""),
        ("Stock value at cost", short(m["inventory_value_at_cost"]),
         money(m["inventory_value_at_cost"])),
        ("Potential gross profit", short(m["potential_gross_profit"]),
         f"average margin {S.fmt_pct(m['average_margin_percentage'])}"),
        ("At or below reorder level", S.fmt_int(m.get("items_at_or_below_reorder_level")),
         f"{S.fmt_int(m['items_out_of_stock'])} out of stock"),
    ])
    c1, c2 = st.columns(2, gap="large")
    with c1, st.container(border=True):
        st.markdown("##### Stock value by category")
        bc = t.get("by_category")
        if bc is not None:
            ui.chart(charts.ranked_bars(bc["category"], bc["value_at_cost"],
                                        value_label="Stock value at cost", value_format=MONEY,
                                        extra={"Products": bc["products"],
                                               "Avg margin": [f"{v:.1f}%" for v in bc["average_margin_percentage"]]}),
                     key="inv_cat")
    with c2, st.container(border=True):
        st.markdown("##### Stock value by supplier")
        bs = t.get("by_supplier")
        if bs is not None:
            ui.chart(charts.ranked_bars(bs["supplier"], bs["value_at_cost"],
                                        value_label="Stock value at cost", value_format=MONEY,
                                        extra={"Products": bs["products"]}), key="inv_sup")
    c3, c4 = st.columns(2, gap="large")
    with c3, st.container(border=True):
        st.markdown("##### Margin distribution")
        price, cost = parse_numeric(df["Selling_Price"]), parse_numeric(df["Unit_Cost"])
        margin = ((price - cost) / price.where(price > 0) * 100)
        ui.chart(charts.histogram(margin, label="Margin (%)"), key="margin_hist")
    with c4, st.container(border=True):
        st.markdown("##### Reorder list")
        rl = t.get("reorder_list")
        if rl is None or rl.empty:
            st.success("No product is at or below its reorder level.")
        else:
            st.caption("Products at or below their reorder level, largest shortfall first.")
            ui.table(rl, height=300)


if summary is not None:
    with tabs[tab_names[0]]:
        if which == "original":
            st.info("These figures use the original data, where invalid values are skipped. "
                    "They are most reliable after cleaning.")
        for note in summary.notes:
            st.caption(note)
        lines = insights.business_takeaways(ds.preset_key, summary)
        if lines:
            st.markdown("##### Key takeaways")
            ui.takeaways(lines)
            st.write("")
        if ds.preset_key == "retail":
            retail_view(summary)
        elif ds.preset_key == "students":
            student_view(summary)
        else:
            inventory_view(summary, typed)
elif ds.preset_key and reason:
    st.info(f"Business analysis is not available: {reason}")

# --------------------------------------------------------------------------- #
# Generic views
# --------------------------------------------------------------------------- #
with tabs["Overview"]:
    o = analysis.overview
    ui.metric_cards([
        ("Rows", S.fmt_int(o["rows"]), ""),
        ("Columns", S.fmt_int(o["columns"]), ""),
        ("Missing cells", S.fmt_int(o["missing_cells"]), S.fmt_pct(o["missing_percentage"])),
        ("Duplicate rows", S.fmt_int(o["duplicate_rows"]), ""),
    ])
    c1, c2 = st.columns(2, gap="large")
    with c1, st.container(border=True):
        st.markdown("##### Column types")
        ui.key_values([("Numeric", ", ".join(o["numeric_columns"]) or "None"),
                       ("Dates", ", ".join(o["date_columns"]) or "None"),
                       ("Text", ", ".join(o["text_columns"]) or "None")])
    with c2, st.container(border=True):
        st.markdown("##### Missing values by column")
        mv = analysis.missing_values
        ui.table(mv.rename(columns={"column": "Column", "missing": "Empty", "blank": "Spaces only",
                                    "total_missing": "Total", "missing_percentage": "% of rows"}),
                 height=260)

with tabs["Numbers"]:
    stats = analysis.numeric_statistics
    if stats.empty:
        st.info("There are no numeric columns" + (" yet. Convert columns to numbers on the Data "
                                                    "cleaning page." if which == "original" else "."))
    else:
        st.markdown("##### Summary statistics")
        ui.table(stats.rename(columns={"column": "Column", "count": "Count", "missing": "Missing",
                                       "mean": "Mean", "std": "Std dev", "min": "Min", "q1": "25%",
                                       "median": "Median", "q3": "75%", "max": "Max", "sum": "Sum",
                                       "zeros": "Zeros", "negatives": "Negatives"}),
                 column_config={c: st.column_config.NumberColumn(format="%.2f")
                                for c in ("Mean", "Std dev", "Min", "25%", "Median", "75%", "Max",
                                          "Sum")})
        col = st.selectbox("Distribution of", stats["column"].tolist(),
                           key=state.remember(state.widget_key(ds, "num_col"), stats["column"].iloc[0],
                                              valid=lambda v: v in set(stats["column"])))
        with st.container(border=True):
            ui.chart(charts.histogram(typed[col], label=col), key="num_hist")

with tabs["Categories"]:
    cats = analysis.categorical
    if not cats:
        st.info("There are no text columns with a manageable number of distinct values "
                "(30 or fewer).")
    else:
        names = list(cats)
        col = st.selectbox("Column", names,
                           key=state.remember(state.widget_key(ds, "cat_col"), names[0],
                                              valid=lambda v: v in names))
        dist = cats[col]
        c1, c2 = st.columns([3, 2], gap="large")
        with c1, st.container(border=True):
            ui.chart(charts.ranked_bars(dist["value"], dist["count"], value_label="Rows",
                                        extra={"Share": [f"{p:.1f}%" for p in dist["percentage"]]}),
                     key="cat_chart")
        with c2:
            ui.table(dist.rename(columns={"value": "Value", "count": "Rows",
                                          "percentage": "% of rows"}), height=360)

with tabs["Dates"]:
    ranges = analysis.date_ranges
    if ranges.empty:
        st.info("There are no date columns" + (" yet. Convert columns to dates on the Data "
                                                 "cleaning page." if which == "original" else "."))
    else:
        ui.table(ranges.rename(columns={"column": "Column", "valid": "Valid dates",
                                        "missing_or_invalid": "Missing or invalid",
                                        "earliest": "Earliest", "latest": "Latest",
                                        "span_days": "Span (days)"}))
        c1, c2 = st.columns([2, 1])
        with c1:
            col = st.selectbox("Date column", ranges["column"].tolist(),
                               key=state.remember(state.widget_key(ds, "date_col"),
                                                  ranges["column"].iloc[0],
                                                  valid=lambda v: v in set(ranges["column"])))
        with c2:
            freq = st.segmented_control("Group by", ["W", "M", "Q", "Y"],
                                        format_func={"W": "Week", "M": "Month", "Q": "Quarter",
                                                     "Y": "Year"}.get,
                                        key=state.remember(state.widget_key(ds, "date_freq"), "M"))
        trend = date_distribution(typed, col, freq or "M")
        with st.container(border=True):
            st.markdown(f"##### Rows per {'week month quarter year'.split()['WMQY'.index(freq or 'M')]}")
            ui.chart(charts.line_trend(trend["period"], trend["count"], x_label="Period",
                                       y_label="Rows"), key="date_trend")

st.write("")
if st.button("Continue: download the report", type="primary", icon=":material/arrow_forward:"):
    ui.go_to("reports")
