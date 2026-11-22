import os

import duckdb
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ---------------------------------------------------------------------------
# Design tokens
# One neutral graphite ramp. Stamp red is reserved for one meaning: needs review.
# ---------------------------------------------------------------------------
PALETTES = {
    "dark": dict(BG="#16181B", SURFACE="#1F2226", INK="#E8EAED", INK_2="#A9AFB7", MUTED="#7D848D",
                 LINE="#2E3238", GRID="#24282D", CLEAN="#4A5058", CLEAN_DARK="#8A9199", FLAG="#E0574A"),
    "light": dict(BG="#FFFFFF", SURFACE="#F4F5F6", INK="#16181B", INK_2="#4D535B", MUTED="#858B93",
                  LINE="#E4E6E9", GRID="#EEF0F2", CLEAN="#C9CDD2", CLEAN_DARK="#8E949B", FLAG="#BF3A2E"),
}
THEME = "light" if getattr(st.context.theme, "type", None) == "light" else "dark"
_P = PALETTES[THEME]
BG, SURFACE, INK, INK_2, MUTED = _P["BG"], _P["SURFACE"], _P["INK"], _P["INK_2"], _P["MUTED"]
LINE, GRID, CLEAN, CLEAN_DARK, FLAG = _P["LINE"], _P["GRID"], _P["CLEAN"], _P["CLEAN_DARK"], _P["FLAG"]
FONT = "Archivo, sans-serif"

DB_PATH = "data/processed/supply_chain.duckdb"
STATUS_LABELS = {"Clean": "Clean", "Needs Review": "Needs review"}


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
        font=dict(family=FONT, size=12, color=INK_2),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=LINE, font=dict(family=FONT, size=12, color=INK)),
        showlegend=False,
    )
    axis = dict(
        gridcolor=GRID, zeroline=False, showline=False, ticks="",
        tickfont=dict(color=MUTED, size=11), title_font=dict(color=MUTED, size=12), automargin=True, title_standoff=12,
    )
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


CHART_CONFIG = {"displayModeBar": False, "responsive": True}

# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Inventory Control Tower",
    page_icon=":material/inventory_2:",
    layout="wide",
)

# Theme handling.
# 1. Streamlit follows the system theme unless the visitor picked one. On a first visit, store
#    Dark as the choice (reloading once if the system is light). The menu still offers Light and System.
# 2. Streamlit restyles its own widgets on a theme switch but does not rerun the script, so the
#    charts and custom HTML would keep the old palette. The script below compares the app background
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

st.markdown(
    f"""
<style>
:root {{
  --bg: {BG};
  --ink: {INK}; --ink-2: {INK_2}; --muted: {MUTED}; --line: {LINE};
  --clean: {CLEAN}; --flag: {FLAG}; --surface: {SURFACE};
  --ease: cubic-bezier(.2, .7, .2, 1);
}}
html, body, [class*="st-"] {{ font-variant-numeric: tabular-nums; }}
header[data-testid="stHeader"] {{ background: transparent; }}
.stAppDeployButton, [data-testid="stHeaderActionElements"] {{ display: none !important; }}
.block-container {{ padding: 56px 40px 96px; max-width: 1440px; }}
@media (max-width: 640px) {{ .block-container {{ padding: 56px 16px 64px; }} }}

/* Top bar */
.topbar {{ display: flex; justify-content: space-between; align-items: baseline;
  gap: 16px; flex-wrap: wrap; padding-bottom: 16px; }}
.wordmark {{ font-size: 17px; font-weight: 600; font-stretch: 112%; color: var(--ink);
  letter-spacing: -0.005em; margin: 0; line-height: 1.2; }}
.wordmark .mark {{ display: inline-block; width: 10px; height: 10px; background: var(--flag);
  margin-right: 10px; transform: translateY(-1px); }}
.source {{ font-size: 13px; color: var(--muted); margin: 0; }}
.source code {{ font-size: 12px; color: var(--ink-2); background: none; padding: 0; }}

/* Tabs */
[role="tablist"] {{ gap: 28px; }}
[data-testid="stTab"] {{ padding: 10px 0 12px; }}
[data-testid="stTab"] p {{ font-size: 14px; font-weight: 500; color: var(--muted);
  transition: color 160ms var(--ease); }}
[data-testid="stTab"]:hover p, [data-testid="stTab"][aria-selected="true"] p {{ color: var(--ink); }}
[data-testid="stTab"]:focus-visible {{ outline: 2px solid var(--ink); outline-offset: 4px; border-radius: 2px; }}
[data-testid="stTabPanel"] {{ padding-top: 40px; }}

/* Hero */
.stMarkdown .ledger p, .stMarkdown .sec p, .stMarkdown .queue span {{ margin-bottom: 0; }}
.hero-wrap {{ padding-top: 8px; }}
.hero-figure {{ font-size: clamp(56px, 7.2vw, 104px); line-height: 0.95; font-weight: 500;
  font-stretch: 125%; letter-spacing: -0.03em; color: var(--ink); margin: 0 0 20px; }}
.stMarkdown .hero-lede {{ font-size: 18px; line-height: 1.5; color: var(--ink-2); max-width: 34em; margin: 0 0 32px; }}
.hero-lede strong {{ color: var(--ink); font-weight: 500; }}
.ratio {{ display: flex; height: 14px; background: var(--clean); margin-bottom: 12px; }}
.ratio .seg {{ background: var(--flag); height: 100%; }}
.ratio-legend {{ display: flex; gap: 24px; flex-wrap: wrap; font-size: 13px; color: var(--ink-2); }}
.key {{ display: inline-block; width: 8px; height: 8px; margin-right: 8px; transform: translateY(-1px); }}
.key.flag {{ background: var(--flag); }} .key.clean {{ background: var(--clean); }}
.ratio-legend b {{ font-weight: 500; color: var(--ink); margin-left: 4px; }}

/* Ledger of figures */
.ledger {{ display: grid; grid-template-columns: 1fr 1fr; border-top: 1px solid var(--line); }}
.ledger > div {{ padding: 20px 0 20px 0; border-bottom: 1px solid var(--line); }}
.ledger > div:nth-child(odd) {{ padding-right: 20px; border-right: 1px solid var(--line); }}
.ledger > div:nth-child(even) {{ padding-left: 24px; }}
.stMarkdown .ledger .label {{ font-size: 13px; color: var(--ink-2); margin: 0 0 8px; }}
.stMarkdown .ledger .value {{ font-size: 32px; line-height: 1.1; font-weight: 500; font-stretch: 112%;
  color: var(--ink); margin: 0 0 4px; letter-spacing: -0.01em; }}
.stMarkdown .ledger .note {{ font-size: 13px; color: var(--muted); margin: 0; }}

/* Section heads */
.sec {{ margin: 64px 0 8px; padding-top: 24px; border-top: 1px solid var(--line); }}
.sec.tight {{ margin-top: 0; padding-top: 0; border-top: none; }}
.sec h2 {{ font-size: 20px; font-weight: 500; font-stretch: 112%; color: var(--ink);
  margin: 0 0 4px; padding: 0; letter-spacing: -0.005em; }}
.stMarkdown .sec p {{ font-size: 14px; color: var(--muted); margin: 0; max-width: 64ch; }}

/* Audit queue */
.queue {{ margin-top: 12px; }}
.queue-row {{ display: grid; grid-template-columns: 112px 1fr auto; gap: 16px; align-items: baseline;
  padding: 12px 0; border-bottom: 1px solid var(--line); }}
.queue-row:first-child {{ border-top: 1px solid var(--line); }}
.pid {{ font-family: "IBM Plex Mono", monospace; font-size: 12.5px; color: var(--ink); }}
.pname {{ font-size: 14px; color: var(--ink); line-height: 1.35; }}
.pname small {{ display: block; font-size: 12.5px; color: var(--flag); }}
.pval {{ font-size: 15px; font-weight: 500; color: var(--ink); text-align: right; }}

/* Reading pages */
.read {{ max-width: 720px; }}
.read h2 {{ font-size: 22px; font-weight: 500; font-stretch: 112%; margin: 48px 0 12px; padding: 0; }}
.read h3 {{ font-size: 16px; font-weight: 500; margin: 28px 0 8px; padding: 0; }}
.read p, .read li {{ font-size: 15.5px; line-height: 1.65; color: var(--ink-2); }}
.read strong {{ color: var(--ink); font-weight: 500; }}
.read table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
.read th {{ text-align: left; font-weight: 500; color: var(--ink-2); border-bottom: 1px solid var(--line);
  padding: 8px 12px 8px 0; background: none; }}
.read td {{ border: none; border-bottom: 1px solid var(--line); padding: 10px 12px 10px 0;
  color: var(--ink-2); vertical-align: top; }}
.read code {{ font-size: 12.5px; color: var(--ink); background: var(--surface); }}
.flow {{ display: grid; grid-template-columns: repeat(4, 1fr); border-top: 2px solid var(--ink); margin: 8px 0 8px; }}
.flow > div {{ padding: 16px 16px 4px 0; }}
.flow .n {{ font-size: 12px; color: var(--muted); margin: 0 0 4px; }}
.flow h4 {{ font-size: 15px; font-weight: 500; margin: 0 0 6px; padding: 0; color: var(--ink); }}
.flow p {{ font-size: 13.5px; line-height: 1.5; margin: 0; color: var(--ink-2); }}
@media (max-width: 720px) {{ .flow {{ grid-template-columns: 1fr 1fr; }} }}
.byline {{ margin-top: 56px; padding-top: 20px; border-top: 1px solid var(--line); font-size: 14px; color: var(--muted); }}
.byline strong {{ color: var(--ink); font-weight: 500; }}

/* Controls: text on the primary fill, toggle knob, both themes */
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] * {{ color: var(--bg) !important; }}
[data-testid="stCheckbox"] label[data-selected="true"] > div:not([data-testid]) > div {{ background-color: var(--bg) !important; }}

.st-key-theme_sync {{ display: none !important; }}

/* Sidebar */
[data-testid="stSidebar"] h3 {{ font-size: 15px; font-weight: 500; margin: 0; padding: 0; }}
.side-meta {{ font-size: 13px; color: var(--muted); line-height: 1.6; margin-top: 32px;
  padding-top: 16px; border-top: 1px solid var(--line); }}
.side-meta b {{ color: var(--ink-2); font-weight: 500; }}

/* Empty state */
.empty {{ padding: 48px 0; max-width: 48ch; }}
.empty h2 {{ font-size: 20px; font-weight: 500; margin: 0 0 8px; padding: 0; }}
.empty p {{ color: var(--ink-2); margin: 0; }}

@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
</style>
""",
    unsafe_allow_html=True,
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
    missing = frame["elm_code"].eq("REQUIRES-AUDIT")
    outlier = frame["is_price_anomaly"].astype(bool)
    frame["review_reason"] = np.select(
        [outlier & missing, outlier, missing],
        ["Price outlier, missing ELM code", "Price outlier", "Missing ELM code"],
        default="",
    )
    return frame


try:
    df = load_data()
except Exception as exc:  # surfaced, not swallowed
    st.error(f"DuckDB could not read `{DB_PATH}`: {exc}")
    st.stop()

if df is None:
    st.markdown(
        f"""<div class="empty"><h2>No database found</h2>
        <p>The dashboard reads <code>{DB_PATH}</code>, and that file is missing. Run the Mage pipeline
        to create it, then commit the file so the deployed app can read it.</p></div>""",
        unsafe_allow_html=True,
    )
    st.stop()

families_all = sorted(df["model_family_group"].dropna().unique())

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown('<div style="font-size:15px;font-weight:500;color:var(--ink);margin:0 0 12px">Filters</div>', unsafe_allow_html=True)
    status_select = st.segmented_control(
        "Record status",
        options=list(STATUS_LABELS),
        format_func=STATUS_LABELS.get,
        selection_mode="multi",
        default=list(STATUS_LABELS),
    )
    family_select = st.pills(
        "Part family",
        options=families_all,
        selection_mode="multi",
        default=families_all,
    )
    st.markdown(
        f"""<div class="side-meta">
        <b>Source</b><br>supply_chain.duckdb<br>Table master_parts_data<br>{len(df):,} records loaded
        <br><br><b>Built by</b><br>David Namgung<br>Computer Science and Statistics, McGill
        </div>""",
        unsafe_allow_html=True,
    )

fdf = df[df["data_health"].isin(status_select or []) & df["model_family_group"].isin(family_select or [])]
flagged = fdf[fdf["data_health"] == "Needs Review"]

total_val = fdf["stock_value"].sum()
risk_val = flagged["stock_value"].sum()
clean_val = total_val - risk_val

# ---------------------------------------------------------------------------
# Top bar
# ---------------------------------------------------------------------------
st.markdown(
    f"""<div class="topbar">
      <div class="wordmark" role="heading" aria-level="1"><span class="mark" aria-hidden="true"></span>Inventory Control Tower</div>
      <p class="source">{len(fdf):,} of {len(df):,} records shown</p>
    </div>""",
    unsafe_allow_html=True,
)

tab_overview, tab_records, tab_method, tab_runbook = st.tabs(
    ["Overview", "Records", "Methodology", "Runbook"]
)


def empty_state(message: str) -> None:
    st.markdown(
        f'<div class="empty"><h2>No records match these filters</h2><p>{message}</p></div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
with tab_overview:
    if fdf.empty:
        empty_state("Select at least one record status and one part family in the sidebar.")
    else:
        rate = pct(len(flagged), len(fdf))
        share = pct(risk_val, total_val)
        n_outlier = int(fdf["is_price_anomaly"].astype(bool).sum())
        n_missing = int(fdf["elm_code"].eq("REQUIRES-AUDIT").sum())

        hero, ledger = st.columns([7, 5], gap="large")
        with hero:
            st.markdown(
                f"""
<div class="hero-figure">{money(risk_val)}</div>
<div class="hero-lede">of {money(total_val)} in stock value sits on <strong>{len(flagged):,} records
that need review</strong>. They are {rate:.1f}% of records but {share:.1f}% of the value, because a
mispriced part counts for far more than an ordinary one.</div>
<div class="ratio" role="img" aria-label="{share:.1f}% of stock value needs review">
  <div class="seg" style="width:{share:.2f}%"></div>
</div>
<div class="ratio-legend">
  <span><i class="key flag"></i>Needs review<b>{money(risk_val)}</b></span>
  <span><i class="key clean"></i>Clean<b>{money(clean_val)}</b></span>
</div>""",
                unsafe_allow_html=True,
            )
        with ledger:
            st.markdown(
                f"""
<div class="ledger">
  <div><p class="label">Records</p><p class="value">{len(fdf):,}</p>
       <p class="note">{fdf['model_family_group'].nunique()} part families</p></div>
  <div><p class="label">Need review</p><p class="value">{len(flagged):,}</p>
       <p class="note">{100 - rate:.1f}% of records are clean</p></div>
  <div><p class="label">Price outliers</p><p class="value">{n_outlier:,}</p>
       <p class="note">Above Q3 + 1.5 × IQR</p></div>
  <div><p class="label">Missing ELM codes</p><p class="value">{n_missing:,}</p>
       <p class="note">Tagged REQUIRES-AUDIT</p></div>
</div>""",
                unsafe_allow_html=True,
            )

        if flagged.empty:
            st.markdown(
                '<div class="sec"><h2>Nothing to review</h2>'
                "<p>Every record in this selection passed the price and ELM code checks.</p></div>",
                unsafe_allow_html=True,
            )
        else:
            # --- Concentration of risk (the main chart) ---
            ranked = flagged["stock_value"].sort_values(ascending=False).to_numpy()
            cum = np.cumsum(ranked) / ranked.sum() * 100
            x = np.arange(1, len(ranked) + 1) / len(ranked) * 100
            idx = np.unique(np.geomspace(1, len(ranked), num=min(700, len(ranked))).astype(int) - 1)

            top_n = max(1, int(np.ceil(len(ranked) * 0.05)))
            top_share = cum[top_n - 1]

            st.markdown(
                f"""<div class="sec"><h2>Auditing the top {top_n:,} records clears {top_share:.0f}% of the value at risk</h2>
                <p>Flagged records ranked by stock value, with the share of flagged value covered as the audit works down the list.</p></div>""",
                unsafe_allow_html=True,
            )
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=[0, 100], y=[0, 100], mode="lines", hoverinfo="skip",
                line=dict(color=CLEAN, width=1.5, dash="dot"),
            ))
            fig.add_trace(go.Scatter(
                x=np.r_[0, x[idx]], y=np.r_[0, cum[idx]], mode="lines",
                line=dict(color=FLAG, width=2.5, shape="spline", smoothing=0.4),
                customdata=np.r_[0, idx + 1],
                hovertemplate="Top %{customdata:,} records<br>%{y:.1f}% of flagged value<extra></extra>",
            ))
            fig.add_trace(go.Scatter(
                x=[x[top_n - 1]], y=[top_share], mode="markers",
                marker=dict(color=FLAG, size=9, line=dict(color=BG, width=2)), hoverinfo="skip",
            ))
            fig.add_annotation(
                x=x[top_n - 1], y=top_share, xanchor="left", yanchor="middle", xshift=12, showarrow=False,
                text=f"<b>Top 5%</b> of flagged records<br>{top_share:.0f}% of flagged value",
                font=dict(color=INK, size=12), align="left",
            )
            fig.add_annotation(
                x=52, y=52, xanchor="left", yanchor="top", xshift=8, yshift=-4, showarrow=False,
                text="If value were spread evenly", font=dict(color=MUTED, size=11),
            )
            base_layout(fig, 400)
            fig.update_xaxes(title="Flagged records audited", ticksuffix="%", range=[0, 100.5], tickvals=[20, 40, 60, 80, 100], ticktext=["20%", "40%", "60%", "80%", "100%"])
            fig.update_yaxes(title="Flagged value covered", ticksuffix="%", range=[0, 102], tickvals=[0, 25, 50, 75, 100], ticktext=["0%", "25%", "50%", "75%", "100%"])
            st.plotly_chart(fig, width="stretch", config=CHART_CONFIG, theme=None)

            # --- Families and audit queue ---
            fam = (
                fdf.groupby("model_family_group")
                .agg(skus=("part_id", "size"),
                     flagged=("data_health", lambda s: (s == "Needs Review").sum()),
                     at_risk=("stock_value", lambda s: s[fdf.loc[s.index, "data_health"] == "Needs Review"].sum()))
                .reset_index()
            )
            fam["rate"] = fam["flagged"] / fam["skus"] * 100
            fam = fam.sort_values("rate")

            left, right = st.columns([7, 5], gap="large")
            with left:
                st.markdown(
                    f"""<div class="sec"><h2>Flag rate by part family</h2>
                    <p>Red marks families above the overall rate of {rate:.1f}%. SKU counts sit beside each name.</p></div>""",
                    unsafe_allow_html=True,
                )
                colors = [FLAG if r > rate else CLEAN for r in fam["rate"]]
                ticks = [f"{f}  <span style='color:{MUTED}'>{n:,}</span>" for f, n in zip(fam["model_family_group"], fam["skus"])]
                bar = go.Figure(go.Bar(
                    x=fam["rate"], y=ticks, orientation="h", marker=dict(color=colors), width=0.56,
                    text=[f"{r:.1f}%" for r in fam["rate"]], textposition="outside", cliponaxis=False,
                    textfont=dict(color=INK, size=12),
                    customdata=np.c_[fam["skus"], fam["flagged"], [money(v) for v in fam["at_risk"]]],
                    hovertemplate="%{customdata[1]:,} of %{customdata[0]:,} SKUs flagged<br>"
                                  "%{customdata[2]} at risk<extra></extra>",
                ))
                base_layout(bar, 44 * len(fam) + 56)
                bar.update_layout(margin=dict(t=16, r=56, b=8, l=8))
                bar.update_xaxes(ticksuffix="%", showgrid=False, showticklabels=False)
                bar.update_yaxes(showgrid=False, tickfont=dict(color=INK, size=13))
                st.plotly_chart(bar, width="stretch", config=CHART_CONFIG, theme=None)

            with right:
                st.markdown(
                    """<div class="sec"><h2>Audit these first</h2>
                    <p>Flagged records with the highest stock value.</p></div>""",
                    unsafe_allow_html=True,
                )
                top = flagged.nlargest(8, "stock_value")
                rows = "".join(
                    f'<div class="queue-row"><span class="pid">{r.part_id}</span>'
                    f'<span class="pname">{r.part_name}<small>{r.review_reason}</small></span>'
                    f'<span class="pval">{money(r.stock_value)}</span></div>'
                    for r in top.itertuples()
                )
                st.markdown(f'<div class="queue">{rows}</div>', unsafe_allow_html=True)

            # --- Price against quantity ---
            sample_clean = fdf[fdf["data_health"] == "Clean"]
            n_sample = min(15_000, len(sample_clean))
            sample_clean = sample_clean.sample(n_sample, random_state=1) if n_sample else sample_clean
            st.markdown(
                f"""<div class="sec"><h2>Unit price against units in stock</h2>
                <p>All {len(flagged):,} flagged records, over a sample of {n_sample:,} clean ones. Price is on a log scale.</p></div>""",
                unsafe_allow_html=True,
            )
            sc = go.Figure()
            for frame, color, size, opacity, name in (
                (sample_clean, CLEAN_DARK, 4, 0.28, "Clean"),
                (flagged, FLAG, 4, 0.5, "Needs review"),
            ):
                sc.add_trace(go.Scattergl(
                    x=frame["stock_quantity"], y=frame["base_price"], mode="markers", name=name,
                    marker=dict(color=color, size=size, opacity=opacity, line=dict(width=0)),
                    customdata=np.c_[frame["part_id"], frame["part_name"]],
                    hovertemplate="%{customdata[0]}  %{customdata[1]}<br>$%{y:,.2f} × %{x:,} units<extra></extra>",
                ))
            base_layout(sc, 440)
            sc.update_layout(
                showlegend=True,
                legend=dict(orientation="h", x=0, y=1.06, font=dict(color=INK_2, size=12), itemsizing="constant"),
                margin=dict(t=36, r=8, b=8, l=8),
            )
            sc.update_xaxes(title="Units in stock")
            sc.update_yaxes(title="Unit price", type="log", tickvals=[1, 10, 100, 1e3, 1e4, 1e5, 1e6],
                           ticktext=["$1", "$10", "$100", "$1K", "$10K", "$100K", "$1M"])
            st.plotly_chart(sc, width="stretch", config=CHART_CONFIG, theme=None)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
with tab_records:
    if fdf.empty:
        empty_state("Select at least one record status and one part family in the sidebar.")
    else:
        st.markdown(
            """<div class="sec tight"><h2>Records</h2>
            <p>Correct flagged records here, then download the corrected set for the procurement team.</p></div>""",
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
        query = c1.text_input("Search", placeholder="Part ID or name", label_visibility="collapsed")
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
                "part_id": st.column_config.TextColumn("Part ID", width="small"),
                "part_name": st.column_config.TextColumn("Name"),
                "model_family_group": st.column_config.SelectboxColumn("Family", options=families_all),
                "elm_code": st.column_config.TextColumn("ELM code", width="medium"),
                "base_price": st.column_config.NumberColumn("Unit price", format="dollar", min_value=0),
                "stock_quantity": st.column_config.NumberColumn("In stock", format="localized", min_value=0, step=1),
                "stock_value": st.column_config.NumberColumn("Stock value", format="dollar"),
                "data_health": st.column_config.SelectboxColumn("Status", options=list(STATUS_LABELS)),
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
        f2.download_button(
            "Download records as CSV",
            data=edited.to_csv(index=False).encode("utf-8"),
            file_name="supply_chain_audit.csv",
            mime="text/csv",
            type="primary",
            icon=":material/download:",
            width="stretch",
        )


# ---------------------------------------------------------------------------
# Methodology
# ---------------------------------------------------------------------------
with tab_method:
    st.markdown(
        f"""
<div class="read">
<div class="sec tight"><h2 style="margin:0 0 4px">How the pipeline works</h2>
<p>An ETL pipeline that turns messy inventory batches into one table the dashboard can trust.</p></div>

<p>In high-volume logistics, data integrity is the bottleneck for accurate procurement and financial
reporting. This project automates the life of supply chain data: a modular pipeline ingests messy batches
from several sources and turns them into a single source of truth, then this dashboard puts a dollar
figure on what is still unverified.</p>

<div class="flow">
  <div><p class="n">Step 1</p><h4>Extract</h4><p>A <code>glob</code> sweep picks up every new CSV batch in <code>data/raw</code>.</p></div>
  <div><p class="n">Step 2</p><h4>Transform</h4><p>Names are normalised, missing codes tagged and price outliers flagged.</p></div>
  <div><p class="n">Step 3</p><h4>Load</h4><p>Clean rows are appended to DuckDB, then the batch is archived.</p></div>
  <div><p class="n">Step 4</p><h4>Serve</h4><p>Streamlit reads the table and prices the records that need review.</p></div>
</div>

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
| `elm_code` | String | Engineering tracking code, tagged `REQUIRES-AUDIT` when missing |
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
""",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Runbook
# ---------------------------------------------------------------------------
with tab_runbook:
    st.markdown(
        """<div class="read"><div class="sec tight"><h2 style="margin:0 0 4px">Load a new batch</h2>
        <p>The dashboard reads a DuckDB file committed to GitHub, so a new batch goes through these four steps.</p></div></div>""",
        unsafe_allow_html=True,
    )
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
    for i, (title, body, code, lang) in enumerate(steps, start=1):
        col, _ = st.columns([720, 1440 - 720])
        with col:
            st.markdown(
                f"""<div class="read" style="margin-top:32px"><p class="n" style="font-size:12px;color:var(--muted);margin:0 0 4px">Step {i}</p>
                <h3 style="margin:0 0 6px">{title}</h3><p style="margin:0 0 4px">{body}</p></div>""",
                unsafe_allow_html=True,
            )
            st.code(code, language=lang)
