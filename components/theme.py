"""Visual design tokens, CSS and the Plotly chart template.

Colours
-------
UI: indigo accent on a light slate page with navy text.  Charts use a single
series colour (the accent) and, when several series must be told apart, a
fixed-order categorical palette that has been checked for colour-vision
deficiency.  Status colours are reserved for issue severity and always
appear with a text label.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

# UI tokens: white surfaces, navy ink and hero, indigo/purple accents.
NAVY = "#0F1B3D"
NAVY_2 = "#1B2A5E"
PURPLE = "#7C3AED"
PRIMARY = "#4F46E5"
PRIMARY_SOFT = "#EEF2FF"
INK = "#0F172A"
INK_SECONDARY = "#475569"
MUTED = "#64748B"
BORDER = "#E2E8F0"
PAGE = "#F7F8FC"
SURFACE = "#FFFFFF"

# Chart tokens
GRID = "#E7E9EE"
AXIS = "#C2C7D0"
SERIES = PRIMARY                    # single-series colour
# Fixed-order categorical palette (validated reference instance, light mode).
CATEGORICAL = ["#257DE0", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#008A17",
               "#6A4CE2", "#EC4647"]
NEUTRAL_SERIES = "#94A3B8"          # "Other" / de-emphasised series

# Status palette: severity only, never a data series.
STATUS = {"error": "#DC3C3D", "warning": "#D98E04", "info": "#2563EB", "good": "#0A8F22"}
SEVERITY_LABEL = {"error": "Error", "warning": "Warning", "info": "Info"}

# Local system fonts only: no web-font download, so the page makes no external requests.
FONT_STACK = ('"Inter", "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto, '
              '"Helvetica Neue", Arial, sans-serif')


def register_plotly_template() -> None:
    """Register and activate the 'smartsheet' Plotly template."""
    axis = dict(gridcolor=GRID, gridwidth=1, linecolor=AXIS, linewidth=1, zeroline=False,
                ticks="", tickfont=dict(color=MUTED, size=12), title_font=dict(color=MUTED, size=12),
                automargin=True, showline=True)
    template = go.layout.Template(
        layout=go.Layout(
            font=dict(family=FONT_STACK, color=INK, size=13),
            paper_bgcolor=SURFACE, plot_bgcolor=SURFACE,
            colorway=CATEGORICAL,
            margin=dict(l=8, r=16, t=24, b=8),
            xaxis=axis, yaxis={**axis, "showline": False},
            hoverlabel=dict(bgcolor=SURFACE, bordercolor=BORDER,
                            font=dict(family=FONT_STACK, color=INK, size=12)),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
                        font=dict(color=INK_SECONDARY, size=12), title_text=""),
            bargap=0.38, barcornerradius=4,
            hovermode="closest",
        )
    )
    pio.templates["smartsheet"] = template
    pio.templates.default = "smartsheet"


CSS = f"""
<style>
:root {{
  --ss-navy: {NAVY};
  --ss-navy-2: {NAVY_2};
  --ss-purple: {PURPLE};
  --ss-primary: {PRIMARY};
  --ss-primary-soft: {PRIMARY_SOFT};
  --ss-ink: {INK};
  --ss-ink-2: {INK_SECONDARY};
  --ss-muted: {MUTED};
  --ss-border: {BORDER};
  --ss-surface: {SURFACE};
  --ss-good: {STATUS["good"]};
  --ss-warn: {STATUS["warning"]};
  --ss-bad: {STATUS["error"]};
  --ss-shadow: 0 1px 2px rgba(15, 23, 42, .04), 0 4px 16px rgba(15, 23, 42, .04);
}}
html, body, [data-testid="stAppViewContainer"] {{ font-family: {FONT_STACK}; }}
[data-testid="stMainBlockContainer"], .block-container {{
  padding-top: 2rem; padding-bottom: 4rem; max-width: 1240px;
}}
h1, h2, h3, h4, h5 {{ color: var(--ss-ink); letter-spacing: -0.015em; }}
[data-testid="stHeader"] {{ background: transparent; }}
footer {{ visibility: hidden; }}

/* ---------- Sidebar ---------- */
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"] {{ border-radius: 8px; }}
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"][aria-current="page"] {{
  background: var(--ss-primary-soft);
}}
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"][aria-current="page"] span {{
  color: var(--ss-primary); font-weight: 650;
}}
[data-testid="stSidebarNavSeparator"] + * {{ margin-top: .25rem; }}
.ss-sidebar-card {{ border: 1px solid var(--ss-border); border-radius: 12px; padding: .8rem .9rem;
  background: #FAFBFF; font-size: .85rem; line-height: 1.45; }}
.ss-sidebar-card b {{ color: var(--ss-ink); overflow-wrap: anywhere; }}
.ss-sidebar-card span {{ color: var(--ss-muted); }}
.ss-sidebar-progress {{ height: 6px; border-radius: 99px; background: #E9EBF5; margin: .55rem 0 .3rem;
  overflow: hidden; }}
.ss-sidebar-progress > div {{ height: 100%; border-radius: 99px;
  background: linear-gradient(90deg, var(--ss-primary), var(--ss-purple)); }}

/* ---------- Page header ---------- */
.ss-eyebrow {{ font-size: .74rem; font-weight: 700; letter-spacing: .09em;
  text-transform: uppercase; color: var(--ss-primary); margin-bottom: .3rem; }}
.ss-title {{ font-size: 1.95rem; font-weight: 750; color: var(--ss-ink); margin: 0 0 .35rem 0;
  line-height: 1.2; letter-spacing: -0.02em; }}
.ss-subtitle {{ color: var(--ss-ink-2); font-size: 1.02rem; margin: 0 0 1.1rem 0; max-width: 780px;
  line-height: 1.55; }}
.ss-h2 {{ font-size: 1.45rem; font-weight: 750; color: var(--ss-ink); margin: 2.4rem 0 .3rem 0;
  letter-spacing: -0.02em; }}
.ss-h2-sub {{ color: var(--ss-ink-2); margin: 0 0 1.1rem 0; max-width: 760px; }}

/* ---------- Workflow stepper ---------- */
.ss-stepper {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: .4rem;
  margin: .2rem 0 1.4rem 0; padding: .55rem; background: var(--ss-surface);
  border: 1px solid var(--ss-border); border-radius: 14px; box-shadow: var(--ss-shadow); }}
.ss-stepper-item {{ display: flex; align-items: center; gap: .55rem; padding: .45rem .55rem;
  border-radius: 10px; min-width: 0; }}
.ss-stepper-dot {{ flex: none; width: 26px; height: 26px; border-radius: 50%; display: flex;
  align-items: center; justify-content: center; font-size: .78rem; font-weight: 700;
  background: #EEF0F6; color: var(--ss-muted); }}
.ss-stepper-label {{ font-size: .82rem; font-weight: 600; color: var(--ss-muted); line-height: 1.2;
  overflow: hidden; text-overflow: ellipsis; }}
.ss-stepper-state {{ display: block; font-size: .68rem; font-weight: 600; letter-spacing: .03em;
  text-transform: uppercase; color: #94A3B8; }}
.ss-stepper-item.done .ss-stepper-dot {{ background: var(--ss-primary); color: #fff; }}
.ss-stepper-item.done .ss-stepper-label {{ color: var(--ss-ink); }}
.ss-stepper-item.done .ss-stepper-state {{ color: var(--ss-primary); }}
.ss-stepper-item.current {{ background: var(--ss-primary-soft); }}
.ss-stepper-item.current .ss-stepper-dot {{ box-shadow: 0 0 0 3px #C7D2FE; }}
.ss-stepper-item.current .ss-stepper-label {{ color: var(--ss-primary); }}
@media (max-width: 1100px) {{
  .ss-stepper {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
}}
@media (max-width: 640px) {{
  .ss-stepper {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}

/* ---------- Hero (a keyed Streamlit container, so real buttons sit inside) ---------- */
.st-key-ss_hero {{
  background: radial-gradient(1200px 400px at 85% -10%, rgba(124, 58, 237, .45), transparent 60%),
              linear-gradient(135deg, var(--ss-navy) 0%, var(--ss-navy-2) 100%);
  border-radius: 20px; padding: 2.6rem 2.6rem 2.2rem 2.6rem; margin-bottom: .6rem;
  box-shadow: 0 12px 40px rgba(15, 27, 61, .25);
}}
.st-key-ss_hero p, .st-key-ss_hero span, .st-key-ss_hero li {{ color: #DCE1F5; }}
.ss-hero-badge {{ display: inline-block; font-size: .74rem; font-weight: 700; letter-spacing: .08em;
  text-transform: uppercase; color: #C4B5FD !important; background: rgba(124, 58, 237, .18);
  border: 1px solid rgba(196, 181, 253, .35); padding: .25rem .7rem; border-radius: 999px; }}
.ss-hero-title {{ font-size: clamp(2rem, 1.4rem + 2.2vw, 3.1rem); line-height: 1.08; font-weight: 800;
  color: #FFFFFF !important; letter-spacing: -0.03em; margin: 1rem 0 .9rem 0; max-width: 820px; }}
.ss-hero-title em {{ font-style: normal; background: linear-gradient(90deg, #A5B4FC, #C4B5FD);
  -webkit-background-clip: text; background-clip: text; color: transparent; }}
.ss-hero-text {{ font-size: 1.1rem; line-height: 1.6; color: #CBD3EE !important; max-width: 720px;
  margin: 0 0 1.4rem 0; }}
.ss-hero-small {{ font-size: .85rem; color: #AEB8DC !important; margin-top: .4rem; }}
.st-key-ss_hero [data-testid="stBaseButton-secondary"] {{
  background: rgba(255, 255, 255, .08); color: #FFFFFF; border: 1px solid rgba(255, 255, 255, .35);
}}
.st-key-ss_hero [data-testid="stBaseButton-secondary"]:hover {{
  background: rgba(255, 255, 255, .16); border-color: #FFFFFF; color: #FFFFFF;
}}
.st-key-ss_hero [data-testid="stBaseButton-primary"] {{
  background: linear-gradient(90deg, var(--ss-primary), var(--ss-purple)); border: none;
}}
.st-key-ss_hero button {{ min-height: 2.9rem; font-weight: 650; padding: 0 1.4rem; }}
.ss-audience {{ display: flex; flex-wrap: wrap; gap: .4rem; margin-top: 1.6rem; }}
.ss-audience span {{ font-size: .78rem; color: #DCE1F5 !important; border: 1px solid rgba(255,255,255,.18);
  border-radius: 999px; padding: .2rem .65rem; background: rgba(255,255,255,.04); }}

/* Workspace header for a loaded dataset */
.ss-workspace {{ background: linear-gradient(135deg, var(--ss-navy) 0%, var(--ss-navy-2) 100%);
  border-radius: 18px; padding: 1.5rem 1.8rem; color: #fff; margin-bottom: 1rem;
  box-shadow: 0 10px 30px rgba(15, 27, 61, .18); }}
.ss-workspace .ss-eyebrow {{ color: #C4B5FD; }}
.ss-workspace h2 {{ color: #fff !important; font-size: 1.55rem; margin: .1rem 0 .3rem 0; }}
.ss-workspace p {{ color: #CBD3EE; margin: 0; }}

/* ---------- Cards and grids ---------- */
.ss-grid {{ display: grid; gap: .9rem; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  margin: .25rem 0 1.25rem 0; }}
.ss-card {{ background: var(--ss-surface); border: 1px solid var(--ss-border); border-radius: 14px;
  padding: 1rem 1.15rem; box-shadow: var(--ss-shadow); min-width: 0; }}
.ss-card-label {{ font-size: .72rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
  color: var(--ss-muted); }}
.ss-card-value {{ font-size: clamp(1.25rem, 1rem + .8vw, 1.7rem); font-weight: 750; color: var(--ss-ink);
  margin-top: .25rem; line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  font-variant-numeric: tabular-nums; }}
.ss-card-note {{ font-size: .8rem; color: var(--ss-muted); margin-top: .3rem; line-height: 1.35; }}
.ss-features {{ display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }}
.ss-feature {{ background: var(--ss-surface); border: 1px solid var(--ss-border); border-radius: 16px;
  padding: 1.25rem 1.3rem; box-shadow: var(--ss-shadow); }}
.ss-feature-icon {{ width: 38px; height: 38px; border-radius: 10px; display: flex; align-items: center;
  justify-content: center; background: var(--ss-primary-soft); color: var(--ss-primary);
  font-weight: 800; margin-bottom: .75rem; font-size: .85rem; letter-spacing: .02em; }}
.ss-feature h4 {{ font-size: 1.02rem; margin: 0 0 .35rem 0; color: var(--ss-ink); }}
.ss-feature p {{ font-size: .9rem; color: var(--ss-ink-2); margin: 0; line-height: 1.55; }}
.ss-steps3 {{ display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }}
.ss-step3 {{ position: relative; background: var(--ss-surface); border: 1px solid var(--ss-border);
  border-radius: 16px; padding: 1.3rem 1.3rem 1.2rem 1.3rem; box-shadow: var(--ss-shadow); }}
.ss-step3-num {{ font-size: .75rem; font-weight: 800; letter-spacing: .08em; color: var(--ss-purple); }}
.ss-step3 h4 {{ margin: .35rem 0 .35rem 0; font-size: 1.1rem; }}
.ss-step3 p {{ margin: 0; font-size: .92rem; color: var(--ss-ink-2); line-height: 1.55; }}

/* Legacy step list (kept for pages that still use it) */
.ss-hero {{ background: linear-gradient(135deg, #FFFFFF 0%, #F4F5FF 100%);
  border: 1px solid var(--ss-border); border-radius: 16px; padding: 1.8rem 2rem; margin-bottom: 1.2rem; }}
.ss-step {{ display: flex; gap: .75rem; align-items: flex-start; padding-bottom: .5rem; }}
.ss-step-num {{ flex: none; width: 28px; height: 28px; border-radius: 8px; background: var(--ss-primary-soft);
  color: var(--ss-primary); font-weight: 700; display: flex; align-items: center; justify-content: center;
  font-size: .85rem; }}
.ss-step-title {{ font-weight: 650; color: var(--ss-ink); }}
.ss-step-text {{ color: var(--ss-muted); font-size: .9rem; }}

/* ---------- Pills, chips, key-values, activity ---------- */
.ss-pill {{ display: inline-block; padding: .14rem .6rem; border-radius: 999px; font-size: .75rem;
  font-weight: 650; background: var(--ss-primary-soft); color: var(--ss-primary); }}
.ss-pill-muted {{ background: #F1F5F9; color: var(--ss-ink-2); }}
.ss-pill-good {{ background: #E8F6EC; color: #0A6E1C; }}
.ss-chips {{ display: flex; flex-wrap: wrap; gap: .45rem; }}
.ss-chip {{ display: inline-flex; align-items: center; gap: .35rem; font-size: .85rem; font-weight: 600;
  padding: .35rem .75rem; border-radius: 10px; border: 1px solid var(--ss-border);
  background: var(--ss-surface); color: var(--ss-ink); }}
.ss-chip small {{ color: var(--ss-muted); font-weight: 500; }}
.ss-chip.no {{ color: var(--ss-muted); background: #F8FAFC; text-decoration: line-through; }}
.ss-kv {{ display: grid; grid-template-columns: max-content 1fr; gap: .4rem 1rem; font-size: .92rem; }}
.ss-kv dt {{ color: var(--ss-muted); }}
.ss-kv dd {{ margin: 0; color: var(--ss-ink); font-weight: 550; overflow-wrap: anywhere; }}
.ss-activity {{ list-style: none; padding: 0; margin: 0; }}
.ss-activity li {{ display: flex; gap: .75rem; padding: .45rem 0; border-bottom: 1px solid var(--ss-border);
  font-size: .9rem; color: var(--ss-ink); }}
.ss-activity li:last-child {{ border-bottom: none; }}
.ss-activity time {{ color: var(--ss-muted); font-variant-numeric: tabular-nums; flex: none; }}
.ss-sev {{ font-weight: 650; }}
.ss-footer {{ color: var(--ss-muted); font-size: .8rem; margin-top: 2.5rem; padding-top: 1rem;
  border-top: 1px solid var(--ss-border); }}

/* ---------- Quality ---------- */
.ss-score {{ font-size: 3.2rem; font-weight: 800; color: var(--ss-ink); line-height: 1;
  letter-spacing: -0.03em; font-variant-numeric: tabular-nums; }}
.ss-score-unit {{ font-size: 1.15rem; color: var(--ss-muted); font-weight: 600; letter-spacing: 0; }}
.ss-meter {{ position: relative; height: 10px; border-radius: 99px; margin: .9rem 0 .4rem 0;
  background: linear-gradient(90deg, #F8D7D7 0%, #F8D7D7 70%, #FBEBC8 70%, #FBEBC8 85%,
  #DDF2E1 85%, #DDF2E1 100%); }}
.ss-meter > div {{ position: absolute; top: -4px; width: 4px; height: 18px; border-radius: 2px;
  background: var(--ss-navy); transform: translateX(-2px); }}
.ss-meter-scale {{ display: flex; justify-content: space-between; font-size: .7rem; color: var(--ss-muted); }}
.ss-grade {{ display: inline-block; font-weight: 700; font-size: .85rem; padding: .18rem .65rem;
  border-radius: 999px; margin-top: .4rem; }}
.ss-grade.good {{ background: #E8F6EC; color: #0A6E1C; }}
.ss-grade.fair {{ background: #FFF4DB; color: #8A5A00; }}
.ss-grade.bad {{ background: #FDECEC; color: #B42324; }}
.ss-verdict {{ font-size: 1.02rem; color: var(--ss-ink); line-height: 1.55; margin: .2rem 0 0 0; }}
.ss-finding {{ background: var(--ss-surface); border: 1px solid var(--ss-border); border-left-width: 4px;
  border-radius: 12px; padding: 1rem 1.15rem; margin-bottom: .7rem; box-shadow: var(--ss-shadow); }}
.ss-finding.high {{ border-left-color: var(--ss-bad); }}
.ss-finding.medium {{ border-left-color: var(--ss-warn); }}
.ss-finding.low {{ border-left-color: #2563EB; }}
.ss-finding-head {{ display: flex; justify-content: space-between; gap: 1rem; align-items: baseline;
  flex-wrap: wrap; }}
.ss-finding-title {{ font-weight: 700; color: var(--ss-ink); font-size: 1rem; }}
.ss-finding-count {{ font-weight: 750; color: var(--ss-ink); font-variant-numeric: tabular-nums; }}
.ss-finding-sev {{ font-size: .72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; }}
.ss-finding.high .ss-finding-sev {{ color: var(--ss-bad); }}
.ss-finding.medium .ss-finding-sev {{ color: #A86E00; }}
.ss-finding.low .ss-finding-sev {{ color: #2563EB; }}
.ss-finding-detail {{ color: var(--ss-ink-2); font-size: .9rem; margin: .3rem 0 .55rem 0; }}
.ss-finding-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: .8rem; }}
.ss-finding-grid div {{ font-size: .88rem; color: var(--ss-ink-2); line-height: 1.5; }}
.ss-finding-grid b {{ display: block; font-size: .72rem; text-transform: uppercase; letter-spacing: .05em;
  color: var(--ss-muted); margin-bottom: .15rem; }}
@media (max-width: 760px) {{ .ss-finding-grid {{ grid-template-columns: 1fr; }} }}

/* ---------- Insights ---------- */
.ss-takeaways {{ list-style: none; margin: 0 !important; padding: 0 !important; display: grid; gap: .55rem;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); }}
.ss-takeaways li {{ background: linear-gradient(135deg, #FFFFFF, #F7F6FF); border: 1px solid #E4E2FB;
  border-radius: 12px; padding: .75rem .95rem .75rem 2.2rem; position: relative; font-size: .92rem;
  color: var(--ss-ink); line-height: 1.5; margin: 0 !important; }}
.ss-takeaways li::before {{ content: ""; position: absolute; left: .95rem; top: 1.05rem; width: 8px;
  height: 8px; border-radius: 50%; background: var(--ss-purple); }}

/* ---------- Report preview ---------- */
.ss-report {{ background: var(--ss-surface); border: 1px solid var(--ss-border); border-radius: 16px;
  box-shadow: 0 10px 30px rgba(15, 23, 42, .08); overflow: hidden; }}
.ss-report-bar {{ display: flex; align-items: center; gap: .5rem; padding: .7rem 1rem;
  background: #F8FAFC; border-bottom: 1px solid var(--ss-border); font-size: .85rem;
  color: var(--ss-ink-2); }}
.ss-report-bar i {{ width: 10px; height: 10px; border-radius: 50%; background: #E2E8F0; display: inline-block; }}
.ss-report-bar b {{ color: var(--ss-ink); margin-left: .4rem; }}
.ss-report-body {{ padding: 1.1rem 1.2rem; }}
.ss-report-title {{ font-weight: 750; font-size: 1.05rem; color: var(--ss-ink); margin-bottom: .6rem; }}
.ss-report-kpis {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .6rem;
  margin-bottom: .9rem; }}
.ss-report-kpis div {{ border: 1px solid var(--ss-border); border-radius: 10px; padding: .55rem .7rem; }}
.ss-report-kpis small {{ display: block; font-size: .68rem; text-transform: uppercase; letter-spacing: .05em;
  color: var(--ss-muted); font-weight: 700; }}
.ss-report-kpis span {{ font-weight: 750; color: var(--ss-ink); font-size: 1.05rem; }}
.ss-report-tabs {{ display: flex; flex-wrap: wrap; gap: .3rem; padding: .6rem 1rem; border-top: 1px solid var(--ss-border);
  background: #F8FAFC; }}
.ss-report-tabs span {{ font-size: .74rem; padding: .2rem .55rem; border-radius: 6px; background: #fff;
  border: 1px solid var(--ss-border); color: var(--ss-ink-2); white-space: nowrap; }}
.ss-report-tabs span:first-child {{ background: var(--ss-primary); color: #fff; border-color: var(--ss-primary); }}
@media (max-width: 760px) {{ .ss-report-kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}

/* ---------- Contact / services ---------- */
.st-key-ss_contact {{ background: linear-gradient(135deg, #F5F3FF 0%, #EEF2FF 100%);
  border: 1px solid #DDD6FE; border-radius: 18px; padding: 1.8rem 2rem; margin-top: .5rem; }}
.ss-service {{ border-left: 3px solid var(--ss-purple); padding: .1rem 0 .1rem .8rem; margin-bottom: .8rem; }}
.ss-service b {{ color: var(--ss-ink); }}
.ss-service p {{ margin: .15rem 0 0 0; color: var(--ss-ink-2); font-size: .9rem; }}

/* ---------- Streamlit widgets ---------- */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{
  border-radius: 14px;
}}
.stTabs [data-baseweb="tab-list"] {{ gap: .25rem; }}
.stTabs [data-baseweb="tab"] {{ padding: .5rem .9rem; font-weight: 600; }}
[data-testid="stMetricValue"] {{ font-weight: 700; }}
[data-testid="stFileUploaderDropzone"] {{ border-radius: 14px; background: var(--ss-surface);
  border: 2px dashed #C7D2FE; padding: 1.6rem; }}
[data-testid="stBaseButton-primary"] {{ font-weight: 650; }}
</style>
"""
