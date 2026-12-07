import os

import duckdb
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ---------------------------------------------------------------------------
# Design tokens (design D)
# Cards on a quiet ground. Dark mode is graphite, light mode is warm paper.
# Red means a price problem or "needs review"; amber means a missing ELM code.
# BG must match backgroundColor in .streamlit/config.toml for each mode.
# ---------------------------------------------------------------------------
PALETTES = {
    "dark": dict(BG="#121416", SIDE="#16181B", CARD="#1A1D20", RAISE="#22252A", INK="#ECEEF0", INK_2="#A6ACB4",
                 MUTED="#858C95", LINE="#272A2F", GRID="#23262B", CLEAN="#3A3F46", CLEAN_DOT="#6B727B",
                 FLAG="#E5604F", FLAG_BG="rgba(229,96,79,.13)", WARN="#D9A04A", WARN_BG="rgba(217,160,74,.13)",
                 AREA="rgba(229,96,79,.08)", SHADOW="none"),
    "light": dict(BG="#F3F0EA", SIDE="#FAF8F4", CARD="#FFFEFB", RAISE="#EAE6DE", INK="#1A1A18", INK_2="#4A4843",
                  MUTED="#76726A", LINE="#E4DFD6", GRID="#EDE8E0", CLEAN="#D3CDC2", CLEAN_DOT="#A9A398",
                  FLAG="#B4321F", FLAG_BG="#F8E6E2", WARN="#8F5D10", WARN_BG="#F6ECDA",
                  AREA="rgba(180,50,31,.06)", SHADOW="0 1px 2px rgba(26,26,24,.05)"),
}
THEME = "light" if getattr(st.context.theme, "type", None) == "light" else "dark"
P = PALETTES[THEME]
FONT = "Archivo, sans-serif"
# Streamlit bundles Source Serif, so the serif needs no font file of its own.
SERIF = '"Source Serif", Georgia, serif'

DB_PATH = "data/processed/supply_chain.duckdb"
STATUSES = ["Clean", "Needs Review"]
STATUS_LABELS = {"Clean": "Clean", "Needs Review": "Needs review"}
# The pipeline fills a missing ELM code with REQUIRES-MANUAL-AUDIT; match the prefix.
MISSING_ELM_PREFIX = "REQUIRES"


def money(value: float) -> str:
    sign = "-" if value < 0 else ""
    v = abs(value)
    if v >= 1_000_000_000:
        return f"{sign}${v / 1_000_000_000:.2f}B"
    if v >= 1_000_000:
        return f"{sign}${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{sign}${v / 1_000:.1f}K"
    return f"{sign}${v:,.2f}"


def pct(part: float, whole: float) -> float:
    return (part / whole * 100) if whole else 0.0


def base_layout(fig: go.Figure, height: int) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(t=8, r=8, b=8, l=8, autoexpand=True),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, size=12, color=P["INK_2"]),
        hoverlabel=dict(bgcolor=P["CARD"], bordercolor=P["LINE"], font=dict(family=FONT, size=12, color=P["INK"])),
        showlegend=False,
    )
    axis = dict(
        gridcolor=P["GRID"], zeroline=False, showline=False, ticks="",
        tickfont=dict(color=P["MUTED"], size=11), title_font=dict(color=P["MUTED"], size=12),
        automargin=True, title_standoff=12,
    )
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


CHART_CONFIG = {"displayModeBar": False, "responsive": True}


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def card_head(title: str, sub: str = "") -> None:
    html(f'<div class="card-head"><h2>{title}</h2>{f"<p>{sub}</p>" if sub else ""}</div>')


def page_head(title: str, sub: str) -> None:
    html(f'<div class="page-head"><h1>{title}</h1><p>{sub}</p></div>')


# ---------------------------------------------------------------------------
# Page setup and theme handling
# ---------------------------------------------------------------------------
st.set_page_config(page_title="Inventory Control Tower", page_icon=":material/inventory_2:", layout="wide")

# 1. Streamlit follows the system theme unless the visitor picked one. On a first visit, store
#    Dark as the choice (reloading once if the system is light). The menu still offers Light and System.
# 2. Streamlit restyles its own widgets on a theme switch but does not rerun the script, so the
#    charts and custom HTML would keep the old palette. The script compares the app background
#    with the palette this run drew and clicks a hidden button to rerun when they differ.
if st.button("Sync theme", key="theme_sync"):
    pass

st.html(
    """<script>
    (() => {
      try {
        const key = `stActiveTheme-${window.location.pathname}-v2`;
        const seen = "ict-default-theme-applied";
        if (!window.localStorage.getItem(seen)) {
          window.localStorage.setItem(seen, "1");
          const current = JSON.parse(window.localStorage.getItem(key) || '"System"');
          if (current === "System") {
            window.localStorage.setItem(key, JSON.stringify("Dark"));
            if (window.matchMedia("(prefers-color-scheme: light)").matches) { window.location.reload(); return; }
          }
        }
      } catch (e) {}
      if (window.__ictThemeWatch) return;
      window.__ictThemeWatch = true;
      const toRgb = (hex) => {
        const n = parseInt(hex.trim().replace("#", ""), 16);
        return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
      };
      let last = 0;
      setInterval(() => {
        const app = document.querySelector('[data-testid="stApp"]');
        const drawn = getComputedStyle(document.documentElement).getPropertyValue("--bg");
        if (!app || !drawn) return;
        if (getComputedStyle(app).backgroundColor !== toRgb(drawn) && Date.now() - last > 2000) {
          last = Date.now();
          document.querySelector(".st-key-theme_sync button")?.click();
        }
      }, 400);
    })();
    </script>""",
    unsafe_allow_javascript=True,
)

html(
    f"""
<style>
:root {{
  --bg: {P["BG"]}; --side: {P["SIDE"]}; --card: {P["CARD"]}; --raise: {P["RAISE"]};
  --ink: {P["INK"]}; --ink-2: {P["INK_2"]}; --muted: {P["MUTED"]}; --line: {P["LINE"]};
  --flag: {P["FLAG"]}; --flag-bg: {P["FLAG_BG"]}; --warn: {P["WARN"]}; --warn-bg: {P["WARN_BG"]};
  --clean: {P["CLEAN"]}; --shadow: {P["SHADOW"]};
  --serif: {SERIF}; --ease: cubic-bezier(.2, .7, .2, 1);
}}
/* Lining figures everywhere: Source Serif defaults to old-style digits that dip below the line. */
.stApp, .stApp * {{ font-variant-numeric: lining-nums tabular-nums; }}
header[data-testid="stHeader"] {{ background: transparent; }}
.stAppDeployButton, [data-testid="stHeaderActionElements"] {{ display: none !important; }}
.block-container {{ padding: 40px 36px 80px; max-width: 1360px; }}
@media (max-width: 640px) {{ .block-container {{ padding: 48px 14px 56px; }} }}
.stMarkdown p {{ margin-bottom: 0; }}
.st-key-theme_sync {{ display: none !important; }}

/* Sidebar: wordmark above the page links, then filters */
[data-testid="stSidebarNav"]::before {{
  content: "Inventory Control Tower"; display: block; padding: 0 12px 18px 30px; position: relative;
  font-family: var(--serif); font-size: 16px; font-weight: 600; color: var(--ink); letter-spacing: -0.005em;
  background: linear-gradient(var(--flag), var(--flag)) 12px 7px / 10px 10px no-repeat;
}}
[data-testid="stSidebarNav"] a {{ border-radius: 8px; }}
[data-testid="stSidebarNav"] a span {{ font-size: 14px; color: var(--ink-2); }}
[data-testid="stSidebarNav"] a[aria-current="page"] {{ background: var(--raise); }}
[data-testid="stSidebarNav"] a[aria-current="page"] span {{ color: var(--ink); font-weight: 500; }}
[data-testid="stSidebarNavSeparator"] {{ display: none; }}
.side-lbl {{ font-size: 12px; font-weight: 500; color: var(--muted); letter-spacing: .02em; margin: 14px 0 2px; }}
[data-testid="stSidebar"] [data-testid="stCheckbox"] label p {{ font-size: 13.5px; color: var(--ink-2); }}
[data-testid="stSidebar"] [data-testid="stCheckbox"] label {{ width: 100%; }}
[data-testid="stSidebar"] [data-testid="stCheckbox"] label > div:last-child,
[data-testid="stSidebar"] [data-testid="stCheckbox"] [data-testid="stWidgetLabel"] {{ flex: 1; width: 100%; }}
[data-testid="stSidebar"] [data-testid="stCheckbox"] label p {{ display: flex; width: 100%; }}
[data-testid="stSidebar"] [data-testid="stCheckbox"] label p::after {{
  margin-left: auto; padding-left: 12px; font-size: 12px; color: var(--muted); content: var(--count, "");
}}
/* Checked box: ink fill with a check in the background colour, so it reads in both modes */
[data-testid="stSidebar"] label[data-baseweb="checkbox"]:has(input:checked) > span {{
  background-color: var(--ink) !important; border-color: var(--ink) !important;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M4 8.5l2.5 2.5L12 5.5' fill='none' stroke='%23{P["BG"][1:]}' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") !important;
  background-size: 100% 100% !important; background-position: center !important;
}}
.side-foot {{ font-size: 12.5px; color: var(--muted); line-height: 1.7; margin-top: 24px;
  padding-top: 16px; border-top: 1px solid var(--line); }}
.side-foot b {{ display: block; color: var(--ink-2); font-weight: 500; }}

/* Page head */
.page-head h1 {{ font-family: var(--serif); font-size: 30px; font-weight: 600; letter-spacing: -0.015em;
  color: var(--ink); margin: 0; padding: 0; line-height: 1.15; }}
.page-head p {{ color: var(--muted); font-size: 13.5px; margin: 4px 0 0; }}

/* Cards: HTML cards and keyed Streamlit containers share one look */
.card, [class*="st-key-card"] {{ background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  box-shadow: var(--shadow); }}
.card {{ padding: 22px; }}
[class*="st-key-card"] {{ padding: 22px 22px 12px; }}
.card-head h2 {{ font-family: var(--serif); font-size: 19px; font-weight: 600; letter-spacing: -0.01em;
  line-height: 1.25; color: var(--ink); margin: 0; padding: 0; }}
.card-head p {{ color: var(--muted); font-size: 13px; margin: 4px 0 6px; max-width: 64ch; }}

/* Overview: hero and figures */
.ov {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px; margin: 6px 0 16px; }}
.hero {{ grid-column: span 2; grid-row: span 2; display: flex; flex-direction: column; justify-content: space-between; gap: 24px; }}
.eyebrow {{ font-size: 12.5px; color: var(--flag); font-weight: 500; display: flex; gap: 9px; align-items: center; }}
.eyebrow::before {{ content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--flag);
  box-shadow: 0 0 0 4px var(--flag-bg); }}
.big {{ font-family: var(--serif); font-size: clamp(56px, 6.6vw, 92px); line-height: .95; font-weight: 500;
  letter-spacing: -0.03em; color: var(--ink); margin: 18px 0 14px; }}
.hero .lede {{ font-family: var(--serif); color: var(--ink-2); font-size: 18px; line-height: 1.45; max-width: 27em; }}
.hero .lede b {{ color: var(--ink); font-weight: 600; }}
.ratio {{ display: flex; height: 8px; border-radius: 4px; overflow: hidden; background: var(--clean); }}
.ratio i {{ background: var(--flag); }}
.legend {{ display: flex; gap: 22px; flex-wrap: wrap; font-size: 12.5px; color: var(--ink-2); margin-top: 10px; }}
.legend b {{ color: var(--ink); margin-left: 5px; font-weight: 600; }}
.kpi {{ display: flex; flex-direction: column; }}
.kpi .top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; color: var(--muted); font-size: 12.5px; }}
.kpi strong {{ font-family: var(--serif); font-size: 40px; font-weight: 500; letter-spacing: -0.02em;
  line-height: 1.05; color: var(--ink); margin: 12px 0 2px; }}
.kpi.flag strong {{ color: var(--flag); }}
.kpi .note {{ color: var(--muted); font-size: 12.5px; }}
.tag {{ display: inline-flex; align-items: center; font-size: 11.5px; font-weight: 500; padding: 2px 9px;
  border-radius: 999px; background: var(--flag-bg); color: var(--flag); white-space: nowrap; }}
.tag.warn {{ background: var(--warn-bg); color: var(--warn); }}
.tag.neutral {{ background: var(--raise); color: var(--ink-2); }}
@media (max-width: 1100px) {{ .ov {{ grid-template-columns: 1fr 1fr; }} .hero {{ grid-column: span 2; grid-row: auto; }} }}
@media (max-width: 560px) {{ .kpi strong {{ font-size: 30px; }} .card {{ padding: 18px; }} }}

/* Audit queue */
.queue > div {{ display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; gap: 12px; padding: 11px 0;
  border-top: 1px solid var(--line); align-items: center; }}
.queue i {{ font-style: normal; font-family: var(--serif); color: var(--muted); font-size: 15px; }}
.queue .name {{ color: var(--ink); font-size: 14px; line-height: 1.3; }}
.queue code {{ display: block; font: 11.5px "IBM Plex Mono", monospace; color: var(--muted); background: none; padding: 0; margin-top: 2px; }}
.queue .val {{ text-align: right; }}
.queue .val b {{ display: block; font-family: var(--serif); font-size: 17px; font-weight: 500; color: var(--ink); margin-bottom: 3px; }}

/* Reading pages */
.read {{ max-width: 760px; }}
.read h2 {{ font-family: var(--serif); font-size: 24px; font-weight: 600; letter-spacing: -0.01em; margin: 44px 0 10px; padding: 0; color: var(--ink); }}
.read h3 {{ font-family: var(--serif); font-size: 18px; font-weight: 600; margin: 26px 0 6px; padding: 0; color: var(--ink); }}
.read p, .read li {{ font-size: 15.5px; line-height: 1.65; color: var(--ink-2); }}
.read p {{ margin-bottom: 10px !important; }}
.read strong {{ color: var(--ink); font-weight: 600; }}
.read table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
.read th {{ text-align: left; font-weight: 500; color: var(--ink-2); border-bottom: 1px solid var(--line); padding: 8px 12px 8px 0; background: none; }}
.read td {{ border: none; border-bottom: 1px solid var(--line); padding: 10px 12px 10px 0; color: var(--ink-2); vertical-align: top; }}
.read code {{ font-size: 12.5px; color: var(--ink); background: var(--raise); }}
.flow {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 22px 0 28px; }}
.flow .card {{ padding: 16px 16px 18px; }}
.flow .n {{ font-family: var(--serif); font-size: 22px; color: var(--flag); margin: 0 0 6px !important; line-height: 1; }}
.flow h4 {{ font-size: 15px; font-weight: 600; margin: 0 0 6px; padding: 0; color: var(--ink); }}
.flow p {{ font-size: 13.5px; line-height: 1.5; margin: 0 !important; color: var(--ink-2); }}
@media (max-width: 760px) {{ .flow {{ grid-template-columns: 1fr 1fr; }} }}
.byline {{ margin-top: 48px; padding-top: 18px; border-top: 1px solid var(--line); font-size: 14px; color: var(--muted); }}
.byline strong {{ color: var(--ink); font-weight: 600; }}
.stMarkdown p.step-n {{ font-family: var(--serif); font-size: 28px; line-height: 1; color: var(--flag); margin: 0 0 10px !important; }}

/* Controls */
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] * {{ color: var(--bg) !important; }}
.stMain [data-testid="stCheckbox"] label[data-selected="true"] > div:not([data-testid]) > div {{ background-color: var(--bg) !important; }}

/* Empty state */
.empty {{ padding: 32px 0; max-width: 48ch; }}
.empty h2 {{ font-family: var(--serif); font-size: 22px; font-weight: 600; margin: 0 0 8px; padding: 0; color: var(--ink); }}
.empty p {{ color: var(--ink-2); }}

@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
</style>
"""
)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_data() -> pd.DataFrame | None:
    if not os.path.exists(DB_PATH):
        return None
    conn = duckdb.connect(DB_PATH, read_only=True)
    try:
        frame = conn.execute("SELECT * FROM master_parts_data").df()
    finally:
        conn.close()
    frame["stock_value"] = frame["base_price"] * frame["stock_quantity"]
    missing = frame["elm_code"].fillna("").str.startswith(MISSING_ELM_PREFIX)
    outlier = frame["is_price_anomaly"].astype(bool)
    frame["review_reason"] = np.select(
        [outlier & missing, outlier, missing],
        ["Price + ELM", "Price outlier", "Missing ELM"],
        default="",
    )
    return frame


try:
    df = load_data()
except Exception as exc:  # surfaced, not swallowed
    st.error(f"DuckDB could not read `{DB_PATH}`: {exc}")
    st.stop()

if df is None:
    html(
        f"""<div class="empty"><h2>No database found</h2>
        <p>The dashboard reads <code>{DB_PATH}</code>, and that file is missing. Run the Mage pipeline
        to create it, then commit the file so the deployed app can read it.</p></div>"""
    )
    st.stop()

families_all = sorted(df["model_family_group"].dropna().unique())


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def empty_state() -> None:
    html('<div class="empty"><h2>No records match these filters</h2>'
         "<p>Select at least one record status and one part family in the sidebar.</p></div>")


def overview() -> None:
    head, action = st.columns([4, 1], vertical_alignment="bottom")
    with head:
        page_head("Overview", f"{len(fdf):,} of {len(df):,} records · supply_chain.duckdb")
    if fdf.empty:
        empty_state()
        return
    with action:
        export = flagged.sort_values("stock_value", ascending=False).drop(columns=["review_reason"])
        st.download_button("Export audit list", data=export.to_csv(index=False).encode("utf-8"),
                           file_name="audit_list.csv", mime="text/csv", type="primary",
                           icon=":material/download:", width="stretch", disabled=flagged.empty)

    rate = pct(len(flagged), len(fdf))
    share = pct(risk_val, total_val)
    n_outlier = int(fdf["is_price_anomaly"].astype(bool).sum())
    n_missing = int(fdf["elm_code"].fillna("").str.startswith(MISSING_ELM_PREFIX).sum())
    n_fam = fdf["model_family_group"].nunique()

    html(f"""
<div class="ov">
  <div class="card hero">
    <div><div class="eyebrow">Stock value that needs review</div>
      <div class="big">{money(risk_val)}</div>
      <p class="lede">of {money(total_val)} sits on <b>{len(flagged):,} records</b>: {rate:.1f}% of records,
      but {share:.1f}% of the value, because one mispriced part counts for far more than an ordinary one.</p></div>
    <div><div class="ratio" role="img" aria-label="{share:.1f}% of stock value needs review"><i style="width:{share:.2f}%"></i></div>
      <div class="legend"><span>Needs review<b>{money(risk_val)}</b></span><span>Clean<b>{money(clean_val)}</b></span></div></div>
  </div>
  <div class="card kpi"><div class="top">Records<span class="tag neutral">{n_fam} {"family" if n_fam == 1 else "families"}</span></div>
    <strong>{len(fdf):,}</strong><span class="note">Loaded from DuckDB</span></div>
  <div class="card kpi flag"><div class="top">Need review<span class="tag">{rate:.1f}%</span></div>
    <strong>{len(flagged):,}</strong><span class="note">{100 - rate:.1f}% of records are clean</span></div>
  <div class="card kpi"><div class="top">Price outliers<span class="tag">{pct(n_outlier, len(fdf)):.1f}%</span></div>
    <strong>{n_outlier:,}</strong><span class="note">Above Q3 + 1.5 × IQR</span></div>
  <div class="card kpi"><div class="top">Missing ELM codes<span class="tag warn">{pct(n_missing, len(fdf)):.1f}%</span></div>
    <strong>{n_missing:,}</strong><span class="note">No code on file</span></div>
</div>""")

    if flagged.empty:
        html('<div class="card"><div class="card-head"><h2>Nothing to review</h2>'
             "<p>Every record in this selection passed the price and ELM code checks.</p></div></div>")
        return

    # --- Concentration of risk, beside the audit queue ---
    ranked = flagged["stock_value"].sort_values(ascending=False).to_numpy()
    cum = np.cumsum(ranked) / ranked.sum() * 100
    x = np.arange(1, len(ranked) + 1) / len(ranked) * 100
    idx = np.unique(np.geomspace(1, len(ranked), num=min(700, len(ranked))).astype(int) - 1)
    top_n = max(1, int(np.ceil(len(ranked) * 0.05)))
    top_share = cum[top_n - 1]

    left, right = st.columns([1.45, 1], gap="medium")
    with left, st.container(key="card_curve"):
        card_head(f"Auditing the top {top_n:,} records clears {top_share:.0f}% of the value at risk",
                  "Flagged records ranked by stock value, with the share of flagged value covered as the audit works down the list.")
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=np.r_[0, x[idx]], y=np.r_[0, cum[idx]], mode="lines", fill="tozeroy", fillcolor=P["AREA"],
            line=dict(color=P["FLAG"], width=2.5, shape="spline", smoothing=0.4),
            customdata=np.r_[0, idx + 1],
            hovertemplate="Top %{customdata:,} records<br>%{y:.1f}% of flagged value<extra></extra>",
        ))
        fig.add_trace(go.Scatter(x=[0, 100], y=[0, 100], mode="lines", hoverinfo="skip",
                                 line=dict(color=P["MUTED"], width=1, dash="dot")))
        fig.add_trace(go.Scatter(x=[x[top_n - 1]], y=[top_share], mode="markers", hoverinfo="skip",
                                 marker=dict(color=P["FLAG"], size=10, line=dict(color=P["CARD"], width=2))))
        fig.add_annotation(x=x[top_n - 1], y=top_share, xanchor="left", yanchor="middle", xshift=12, showarrow=False,
                           text=f"<b>Top 5%</b> of flagged records<br>{top_share:.0f}% of flagged value",
                           font=dict(color=P["INK"], size=12), align="left")
        fig.add_annotation(x=70, y=66, xanchor="left", yanchor="top", showarrow=False, text="Even spread",
                           font=dict(color=P["MUTED"], size=11))
        base_layout(fig, 420)
        fig.update_xaxes(title="Flagged records audited", range=[0, 100.5], tickvals=[20, 40, 60, 80, 100],
                         ticktext=["20%", "40%", "60%", "80%", "100%"])
        fig.update_yaxes(title=None, range=[0, 102], tickvals=[0, 25, 50, 75, 100],
                         ticktext=["0%", "25%", "50%", "75%", "100%"])
        st.plotly_chart(fig, width="stretch", config=CHART_CONFIG, theme=None)

    with right, st.container(key="card_queue"):
        card_head("Audit these first", "Flagged records with the highest stock value.")
        top = flagged.nlargest(7, "stock_value")
        tag_class = {"Price outlier": "", "Price + ELM": "", "Missing ELM": "warn"}
        rows = "".join(
            f'<div><i>{i}</i><span class="name">{r.part_name}<code>{r.part_id}</code></span>'
            f'<span class="val"><b>{money(r.stock_value)}</b><span class="tag {tag_class.get(r.review_reason, "")}">{r.review_reason}</span></span></div>'
            for i, r in enumerate(top.itertuples(), start=1)
        )
        html(f'<div class="queue">{rows}</div>')

    # --- Families and price/quantity ---
    fam = (
        fdf.groupby("model_family_group")
        .agg(skus=("part_id", "size"),
             flagged=("data_health", lambda s: (s == "Needs Review").sum()),
             at_risk=("stock_value", lambda s: s[fdf.loc[s.index, "data_health"] == "Needs Review"].sum()))
        .reset_index()
    )
    fam["rate"] = fam["flagged"] / fam["skus"] * 100
    fam = fam.sort_values("rate")

    left, right = st.columns([1, 1.45], gap="medium")
    with left, st.container(key="card_family"):
        # Only a family at least one point above the overall rate is a real outlier;
        # colouring every family over the mean would dramatise rounding noise.
        outlier = fam["rate"] >= rate + 1.0
        if outlier.any():
            note = f"Red marks families at least one point above the overall rate of {rate:.1f}%."
        else:
            note = f"Every family flags within a point of the overall {rate:.1f}%, so no single family drives the problem."
        card_head("Flag rate by part family", note)
        colors = [P["FLAG"] if o else P["CLEAN_DOT"] for o in outlier]
        ticks = [f"{f}  <span style='color:{P['MUTED']}'>{n:,}</span>" for f, n in zip(fam["model_family_group"], fam["skus"])]
        bar = go.Figure(go.Bar(
            x=fam["rate"], y=ticks, orientation="h", marker=dict(color=colors, cornerradius=4), width=0.56,
            text=[f"{r:.1f}%" for r in fam["rate"]], textposition="outside", cliponaxis=False,
            textfont=dict(color=P["INK"], size=12),
            customdata=np.c_[fam["skus"], fam["flagged"], [money(v) for v in fam["at_risk"]]],
            hovertemplate="%{customdata[1]:,} of %{customdata[0]:,} SKUs flagged<br>%{customdata[2]} at risk<extra></extra>",
        ))
        base_layout(bar, 44 * len(fam) + 64)
        bar.add_vline(x=rate, line=dict(color=P["MUTED"], width=1, dash="dot"))
        bar.add_annotation(x=rate, y=1, yref="paper", yanchor="bottom", showarrow=False,
                           text=f"Overall {rate:.1f}%", font=dict(color=P["MUTED"], size=11))
        bar.update_layout(margin=dict(t=28, r=48, b=8, l=8))
        bar.update_xaxes(showgrid=False, showticklabels=False, rangemode="tozero")
        bar.update_yaxes(showgrid=False, tickfont=dict(color=P["INK"], size=13))
        st.plotly_chart(bar, width="stretch", config=CHART_CONFIG, theme=None)

    with right, st.container(key="card_scatter"):
        sample_clean = fdf[fdf["data_health"] == "Clean"]
        n_sample = min(15_000, len(sample_clean))
        sample_clean = sample_clean.sample(n_sample, random_state=1) if n_sample else sample_clean
        card_head("Unit price against units in stock",
                  f"All {len(flagged):,} flagged records over a sample of {n_sample:,} clean ones. Price is on a log scale.")
        sc = go.Figure()
        for frame, color, opacity, name in (
            (sample_clean, P["CLEAN_DOT"], 0.3, "Clean"),
            (flagged, P["FLAG"], 0.55, "Needs review"),
        ):
            sc.add_trace(go.Scattergl(
                x=frame["stock_quantity"], y=frame["base_price"], mode="markers", name=name,
                marker=dict(color=color, size=4, opacity=opacity, line=dict(width=0)),
                customdata=np.c_[frame["part_id"], frame["part_name"]],
                hovertemplate="%{customdata[0]}  %{customdata[1]}<br>$%{y:,.2f} × %{x:,} units<extra></extra>",
            ))
        base_layout(sc, 44 * len(fam) + 64)
        sc.update_layout(showlegend=True, margin=dict(t=30, r=8, b=8, l=8),
                         legend=dict(orientation="h", x=0, y=1.1, font=dict(color=P["INK_2"], size=12), itemsizing="constant"))
        sc.update_xaxes(title="Units in stock")
        sc.update_yaxes(title=None, type="log", tickvals=[1, 10, 100, 1e3, 1e4, 1e5, 1e6],
                        ticktext=["$1", "$10", "$100", "$1K", "$10K", "$100K", "$1M"])
        st.plotly_chart(sc, width="stretch", config=CHART_CONFIG, theme=None)


def records() -> None:
    page_head("Records", "Correct flagged records here, then download the corrected set for the procurement team.")
    if fdf.empty:
        empty_state()
        return
    st.space("small")
    c1, c2 = st.columns([3, 2], vertical_alignment="center")
    query = c1.text_input("Search", placeholder="Search by part ID or name", label_visibility="collapsed",
                          icon=":material/search:")
    only_flagged = c2.toggle("Only records that need review", value=True)

    view = fdf[fdf["data_health"] == "Needs Review"] if only_flagged else fdf
    if query:
        q = query.strip()
        view = view[view["part_id"].str.contains(q, case=False, regex=False)
                    | view["part_name"].str.contains(q, case=False, regex=False)]
    view = view.sort_values("stock_value", ascending=False).drop(columns=["review_reason"]).reset_index(drop=True)

    edited = st.data_editor(
        view,
        key="records_editor",
        width="stretch",
        height=560,
        hide_index=True,
        num_rows="dynamic",
        column_order=["part_id", "part_name", "model_family_group", "elm_code", "base_price",
                      "stock_quantity", "stock_value", "data_health", "is_price_anomaly"],
        disabled=["stock_value"],
        column_config={
            "part_id": st.column_config.TextColumn("Part ID", width=104),
            "part_name": st.column_config.TextColumn("Name"),
            "model_family_group": st.column_config.SelectboxColumn("Family", options=families_all),
            "elm_code": st.column_config.TextColumn("ELM code", width="medium"),
            "base_price": st.column_config.NumberColumn("Unit price", format="dollar", min_value=0),
            "stock_quantity": st.column_config.NumberColumn("In stock", format="localized", min_value=0, step=1),
            "stock_value": st.column_config.NumberColumn("Stock value", format="dollar"),
            "data_health": st.column_config.SelectboxColumn("Status", options=STATUSES),
            "is_price_anomaly": st.column_config.CheckboxColumn("Price outlier", width="small"),
        },
    )

    state = st.session_state.get("records_editor", {})
    n_changes = len(state.get("edited_rows", {})) + len(state.get("added_rows", [])) + len(state.get("deleted_rows", []))
    f1, f2 = st.columns([3, 2], vertical_alignment="center")
    f1.caption(
        f"{len(view):,} records, sorted by stock value. "
        + (f"{n_changes:,} rows changed in this session. " if n_changes else "")
        + "Edits stay in your browser session; the public demo does not write back to DuckDB."
    )
    f2.download_button("Download records as CSV", data=edited.to_csv(index=False).encode("utf-8"),
                       file_name="supply_chain_audit.csv", mime="text/csv", type="primary",
                       icon=":material/download:", width="stretch")


def methodology() -> None:
    page_head("Methodology", "An ETL pipeline that turns messy inventory batches into one table the dashboard can trust.")
    html(f"""
<div class="read">
<div class="flow">
  <div class="card"><p class="n">1</p><h4>Extract</h4><p>A <code>glob</code> sweep picks up every new CSV batch in <code>data/raw</code>.</p></div>
  <div class="card"><p class="n">2</p><h4>Transform</h4><p>Names are normalised, missing codes tagged and price outliers flagged.</p></div>
  <div class="card"><p class="n">3</p><h4>Load</h4><p>Clean rows are appended to DuckDB, then the batch is archived.</p></div>
  <div class="card"><p class="n">4</p><h4>Serve</h4><p>Streamlit reads the table and prices the records that need review.</p></div>
</div>

<p>In high-volume logistics, data integrity is the bottleneck for accurate procurement and financial
reporting. This project automates the life of supply chain data: a modular pipeline ingests messy batches
from several sources and turns them into a single source of truth, then this dashboard puts a dollar
figure on what is still unverified.</p>

<h2>The problem</h2>
<p>Logistics data decays in three predictable ways:</p>
<ul>
<li><strong>Entry errors.</strong> A part keyed at $5,000 instead of $5.00 skews the valuation of the whole warehouse.</li>
<li><strong>Inconsistent names.</strong> "ENG", "motor" and "Engine" split one category into three.</li>
<li><strong>Missing metadata.</strong> Blank ELM (Engineering Logistics Management) codes stall procurement.</li>
</ul>

<h2>Goals</h2>
<ul>
<li><strong>Automation.</strong> Replace manual spreadsheet audits with a code-first orchestrator.</li>
<li><strong>Risk in dollars.</strong> Isolate anomalous prices and missing data before they reach the balance sheet.</li>
<li><strong>Scale.</strong> Process incremental daily batches of 100,000+ rows with sub-second queries.</li>
</ul>

<h2>Data dictionary</h2>
<p>The master table, <code>master_parts_data</code>, currently holds {len(df):,} records.</p>

| Column | Type | Description |
| :--- | :--- | :--- |
| `part_id` | String | Unique SKU identifier, such as PRT-001001 |
| `part_name` | String | Descriptive name of the component |
| `elm_code` | String | Engineering tracking code, tagged `REQUIRES-MANUAL-AUDIT` when missing |
| `model_family_group` | Category | Normalised family: Engine, Transmission, Electrical and others |
| `base_price` | Float | Unit cost in USD |
| `stock_quantity` | Integer | Units currently in stock |
| `data_health` | String | `Clean` or `Needs Review` |
| `is_price_anomaly` | Boolean | True when the price is a statistical outlier |

<h2>Extract</h2>
<p>Mage AI runs the pipeline as a DAG of modular blocks. Extraction follows a sweep-and-archive pattern:
Python's <code>glob</code> scans <code>data/raw</code> for new batches, and each batch moves to
<code>data/archive</code> once it is loaded, so running the pipeline twice never duplicates data.</p>

<h2>Transform</h2>
<p>Three layers of business logic run on every batch:</p>
<ul>
<li><strong>Normalisation.</strong> Regex mapping folds variants into one name, for example <code>motor</code> to <code>Engine</code>.</li>
<li><strong>Imputation.</strong> Missing critical fields get a searchable audit tag.</li>
<li><strong>Anomaly detection.</strong> Tukey's fences on the interquartile range flag any price above Q3 + 1.5 × IQR.</li>
</ul>

<h2>Load</h2>
<p>Clean records land in DuckDB, an in-process OLAP engine. <code>INSERT INTO</code> grows the historical
table instead of overwriting it, and the full table answers the dashboard's queries in under a second.</p>

<h2>Lessons learned</h2>
<h3>Loading the same batch twice</h3>
<p>An early run loaded 100,000 records. The source file stayed in place, so the next run appended the same
100,000 again and doubled the inventory valuation on paper. The fix is a post-write archive step that moves a
file only after DuckDB confirms the commit.</p>
<h3>Dependency conflicts</h3>
<p>Running Mage AI and DuckDB together on macOS with Python 3.12 needed careful version pinning, so that Mage's
SQLite metadata store and the analytical DuckDB file did not conflict.</p>

<h2>Next steps</h2>
<ul>
<li><strong>Live sources.</strong> Replace the local CSV sweep with an Airbyte or REST connector to an ERP such as SAP.</li>
<li><strong>Alerts.</strong> Add a Slack or Twilio block that messages the warehouse manager when a flagged record exceeds $15,000.</li>
<li><strong>Better imputation.</strong> Predict missing ELM codes from <code>part_name</code> and <code>model_family_group</code> with a random forest or XGBoost model.</li>
<li><strong>Scheduled runs.</strong> Use Mage triggers to sweep a cloud bucket nightly at 2:00 (<code>0 2 * * *</code>), so the dashboard is current before the morning shift.</li>
</ul>

<div class="byline"><strong>David Namgung</strong><br>Computer Science and Statistics, McGill University<br>
Mage AI, DuckDB, Streamlit, Python, pandas and Plotly</div>
</div>
""")


def runbook() -> None:
    page_head("Runbook", "The dashboard reads a DuckDB file committed to GitHub, so a new batch goes through these four steps.")
    steps = [
        ("Stage the raw data",
         "Drop the new inventory batch, as a CSV file, into the raw folder.",
         "inventory-control-tower/data/raw/", "text"),
        ("Run the pipeline",
         "Activate the environment and start Mage, then open localhost:6789, choose the pipeline and click Run@once. "
         "Mage cleans the batch, appends it to supply_chain.duckdb and moves the CSV into data/archive.",
         "source venv/bin/activate\nmage start mage_pipeline", "bash"),
        ("Check it locally",
         "In a second terminal, with Mage still running, start the dashboard and confirm the figures changed.",
         "streamlit run app.py", "bash"),
        ("Publish",
         "Commit the updated database. Streamlit Community Cloud picks up the new file and refreshes within a minute.",
         'git add data/processed/supply_chain.duckdb\ngit commit -m "Load new inventory batch"\ngit push origin main', "bash"),
    ]
    col, _ = st.columns([3, 1])
    with col:
        for i, (title, body, code, lang) in enumerate(steps, start=1):
            with st.container(key=f"card_step_{i}"):
                html(f'<p class="step-n">{i}</p><div class="card-head"><h2>{title}</h2><p>{body}</p></div>')
                st.code(code, language=lang)


# ---------------------------------------------------------------------------
# Navigation and filters (sidebar)
# ---------------------------------------------------------------------------
nav = st.navigation(
    [st.Page(overview, title="Overview", default=True), st.Page(records, title="Records"),
     st.Page(methodology, title="Methodology"), st.Page(runbook, title="Runbook")],
    position="sidebar",
)

status_counts = df["data_health"].value_counts()
family_counts = df["model_family_group"].value_counts()
with st.sidebar:
    html('<div class="side-lbl">Record status</div>')
    status_select = [s for s in STATUSES if st.checkbox(STATUS_LABELS[s], value=True, key=f"status_{s}")]
    html('<div class="side-lbl">Part family</div>')
    family_select = [f for f in families_all if st.checkbox(f, value=True, key=f"family_{f}")]
    html('<div class="side-foot"><b>Built by</b>David Namgung<br>Computer Science and Statistics, McGill</div>')

# Record counts sit at the right edge of each filter (CSS reads --count).
counts_css = "".join(
    f'.st-key-status_{s.replace(" ", "-")} {{ --count: "{status_counts.get(s, 0):,}"; }}' for s in STATUSES
) + "".join(f'.st-key-family_{f.replace(" ", "-")} {{ --count: "{family_counts.get(f, 0):,}"; }}' for f in families_all)
html(f"<style>{counts_css}</style>")

fdf = df[df["data_health"].isin(status_select) & df["model_family_group"].isin(family_select)]
flagged = fdf[fdf["data_health"] == "Needs Review"]
total_val = fdf["stock_value"].sum()
risk_val = flagged["stock_value"].sum()
clean_val = total_val - risk_val

nav.run()
