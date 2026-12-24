"""Plotly figure builders.  Pure functions: data in, ``go.Figure`` out.

Conventions (applied everywhere)
--------------------------------
* Categories are ranked horizontal bars, never pies: lengths compare better
  than angles, and long labels stay readable.
* One series -> one colour and no legend.  Several series -> the fixed-order
  categorical palette and a legend.  Never two y-axes.
* Thin marks: bars with 4px rounded ends, 2px lines, 8px markers with a
  white ring.  Hairline solid gridlines.
* Every mark has a tooltip with a readable, formatted value.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from components.theme import CATEGORICAL, NEUTRAL_SERIES, SERIES, SURFACE, register_plotly_template

register_plotly_template()

BAR_HEIGHT = 30          # px per bar row in horizontal bar charts
MIN_HEIGHT, MAX_HEIGHT = 220, 640


def _height_for(n_rows: int) -> int:
    return max(MIN_HEIGHT, min(MAX_HEIGHT, 70 + BAR_HEIGHT * n_rows))


def _empty(message: str) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font=dict(size=14),
                       xref="paper", yref="paper", x=0.5, y=0.5)
    fig.update_layout(height=MIN_HEIGHT, xaxis=dict(visible=False), yaxis=dict(visible=False))
    return fig


def ranked_bars(labels, values, *, value_label: str, value_format: str = ",.0f",
                suffix: str = "", max_bars: int = 20, extra: dict | None = None,
                other_label: str = "All others") -> go.Figure:
    """Horizontal bars sorted largest first.  Past ``max_bars`` the tail is
    folded into one neutral 'All others' bar instead of adding more rows."""
    df = pd.DataFrame({"label": [str(x) for x in labels], "value": list(values)})
    if extra:
        for k, v in extra.items():
            df[k] = list(v)
    df = df.dropna(subset=["value"]).sort_values(["value", "label"], ascending=[False, True])
    if df.empty:
        return _empty("Nothing to show")
    colors = [SERIES] * len(df)
    if len(df) > max_bars:
        head, tail = df.iloc[: max_bars - 1], df.iloc[max_bars - 1:]
        other = {"label": f"{other_label} ({len(tail)})", "value": tail["value"].sum()}
        df = pd.concat([head, pd.DataFrame([other])], ignore_index=True)
        colors = [SERIES] * len(head) + [NEUTRAL_SERIES]
    df = df.iloc[::-1]                       # largest at the top
    colors = colors[::-1]
    hover = f"<b>%{{y}}</b><br>{value_label}: %{{x:{value_format}}}{suffix}"
    custom = None
    if extra:
        cols = [c for c in extra if c in df.columns]
        custom = df[cols].to_numpy()
        for i, c in enumerate(cols):
            hover += f"<br>{c}: %{{customdata[{i}]}}"
    fig = go.Figure(go.Bar(
        x=df["value"], y=df["label"], orientation="h", marker=dict(color=colors),
        customdata=custom, hovertemplate=hover + "<extra></extra>",
    ))
    fig.update_layout(height=_height_for(len(df)), showlegend=False,
                      xaxis=dict(title=value_label, tickformat=value_format),
                      yaxis=dict(title=None, automargin=True))
    return fig


def vertical_bars(labels, values, *, value_label: str, category_label: str,
                  value_format: str = ",.0f", suffix: str = "",
                  y_range: tuple[float, float] | None = None) -> go.Figure:
    """Bars in a fixed (natural) order, e.g. classes or months."""
    labels = [str(x) for x in labels]
    if not labels:
        return _empty("Nothing to show")
    fig = go.Figure(go.Bar(
        x=labels, y=list(values), marker=dict(color=SERIES),
        hovertemplate=f"<b>%{{x}}</b><br>{value_label}: %{{y:{value_format}}}{suffix}<extra></extra>",
    ))
    fig.update_layout(height=340, showlegend=False,
                      xaxis=dict(title=category_label, type="category"),
                      yaxis=dict(title=value_label, range=list(y_range) if y_range else None))
    return fig


def grouped_bars(labels, series: dict[str, list], *, value_label: str, category_label: str,
                 value_format: str = ",.0f") -> go.Figure:
    """Two to four series on one shared axis (same unit), fixed palette order."""
    labels = [str(x) for x in labels]
    if not labels:
        return _empty("Nothing to show")
    fig = go.Figure()
    for i, (name, values) in enumerate(series.items()):
        fig.add_bar(name=name, x=labels, y=list(values),
                    marker=dict(color=CATEGORICAL[i % len(CATEGORICAL)]),
                    hovertemplate=f"<b>%{{x}}</b><br>{name}: %{{y:{value_format}}}<extra></extra>")
    fig.update_layout(height=360, barmode="group", bargroupgap=0.08,
                      xaxis=dict(title=category_label, type="category"),
                      yaxis=dict(title=value_label))
    return fig


def stacked_bars(labels, series: dict[str, list], *, value_label: str) -> go.Figure:
    """Horizontal stacked bars (e.g. problem types per column)."""
    labels = [str(x) for x in labels]
    if not labels:
        return _empty("Nothing to show")
    fig = go.Figure()
    for i, (name, values) in enumerate(series.items()):
        fig.add_bar(name=name, y=labels, x=list(values), orientation="h",
                    marker=dict(color=CATEGORICAL[i % len(CATEGORICAL)],
                                line=dict(color=SURFACE, width=2)),
                    hovertemplate=f"<b>%{{y}}</b><br>{name}: %{{x:,}}<extra></extra>")
    fig.update_layout(height=_height_for(len(labels)), barmode="stack",
                      xaxis=dict(title=value_label), yaxis=dict(title=None, autorange="reversed"),
                      showlegend=len(series) > 1)
    return fig


def line_trend(x, y, *, x_label: str, y_label: str, value_format: str = ",.0f",
               suffix: str = "") -> go.Figure:
    """A single time series: 2px line, 8px markers with a white ring."""
    x = list(x)
    if not x:
        return _empty("No dates to show")
    fig = go.Figure(go.Scatter(
        x=x, y=list(y), mode="lines+markers",
        line=dict(color=SERIES, width=2, shape="linear"),
        marker=dict(size=8, color=SERIES, line=dict(color=SURFACE, width=2)),
        hovertemplate=f"<b>%{{x}}</b><br>{y_label}: %{{y:{value_format}}}{suffix}<extra></extra>",
    ))
    fig.update_layout(height=340, showlegend=False, hovermode="x unified",
                      xaxis=dict(title=x_label, type="category"),
                      yaxis=dict(title=y_label, rangemode="tozero"))
    return fig


def histogram(values: pd.Series, *, label: str, bins: int = 30) -> go.Figure:
    values = pd.to_numeric(values, errors="coerce").dropna()
    if values.empty:
        return _empty("No numeric values to show")
    fig = go.Figure(go.Histogram(
        x=values, nbinsx=bins, marker=dict(color=SERIES, line=dict(color=SURFACE, width=1)),
        hovertemplate=f"{label}: %{{x}}<br>Rows: %{{y:,}}<extra></extra>",
    ))
    fig.update_layout(height=320, bargap=0.04, showlegend=False,
                      xaxis=dict(title=label), yaxis=dict(title="Rows"))
    return fig


def score_bars(names, scores, *, affected=None) -> go.Figure:
    """Quality dimensions on a fixed 0-100 scale, labelled at the bar end."""
    names, scores = list(names), list(scores)
    if not names:
        return _empty("No score available")
    custom = list(affected) if affected is not None else [None] * len(names)
    fig = go.Figure(go.Bar(
        x=scores, y=names, orientation="h", marker=dict(color=SERIES),
        text=[f"{s:.1f}%" if s is not None else "Not checked" for s in scores],
        textposition="outside", cliponaxis=False, customdata=custom,
        hovertemplate="<b>%{y}</b><br>Rows without problems: %{x:.1f}%"
                      "<br>Rows with problems: %{customdata:,}<extra></extra>",
    ))
    fig.update_layout(height=_height_for(len(names)), showlegend=False,
                      xaxis=dict(range=[0, 108], title="Rows without problems (%)",
                                 tickvals=[0, 25, 50, 75, 100]),
                      yaxis=dict(title=None, autorange="reversed"))
    return fig
