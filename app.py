"""
Language Access Data Explorer
Internal navigation tool for the 911 dispatch / language access research team.

Runs on the real, de-identified dataset exported from the study's SPSS file
(see data/prep_data.py to regenerate data/calls.csv from a new .sav export).
"""

import json
import math
from pathlib import Path

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

try:
    import gspread
    from google.oauth2.service_account import Credentials
except ImportError:  # missing until pip install -r requirements.txt
    gspread = None
    Credentials = None

# ---------------------------------------------------------------------------
# Page setup + brand colors
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Language Access Data Explorer",
    layout="wide",
    initial_sidebar_state="expanded",
)

PURPLE = "#865391"
LAVENDER = "#b98cc4"
CORAL = "#D85A30"
TEAL = "#1D9E75"

st.markdown(
    f"""
    <style>
    .main-header {{
        background-color: {PURPLE};
        padding: 1.1rem 1.5rem;
        border-radius: 6px;
        color: white;
        margin-bottom: 1.2rem;
    }}
    .main-header h1 {{
        color: white;
        font-size: 1.5rem;
        margin: 0;
    }}
    .stat-card {{
        background-color: {LAVENDER};
        border-radius: 8px;
        padding: 0.9rem 1rem;
        text-align: center;
        color: white;
    }}
    .stat-card .value {{
        font-size: 1.8rem;
        font-weight: 700;
    }}
    .stat-card .label {{
        font-size: 0.8rem;
        opacity: 0.9;
    }}
    /* Top summary numbers: deliberately quieter than the call center tabs. */
    .kpi-quiet {{
        border: 1px solid rgba(134, 83, 145, 0.35);
        border-radius: 8px;
        padding: 0.6rem 0.9rem;
        display: flex;
        flex-direction: column;
        gap: 0.1rem;
    }}
    .kpi-quiet .value {{
        font-size: 1.35rem;
        font-weight: 650;
        line-height: 1.2;
        color: {PURPLE};
    }}
    .kpi-quiet .label {{
        font-size: 0.78rem;
        opacity: 0.7;
    }}
    .nav-label {{
        font-size: 0.72rem;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        opacity: 0.7;
        margin: 0 0 0.45rem 0;
    }}
    .showing {{
        font-size: 0.85rem;
        opacity: 0.8;
        margin: 0.2rem 0 0.4rem 0;
    }}
    /* Call center tabs as large pills (the only st.tabs on the page). */
    [data-testid="stTab"] {{
        border: 1.5px solid {PURPLE};
        border-radius: 999px;
        padding: 0.55rem 1.1rem;
        height: auto;
    }}
    [data-testid="stTab"] p {{
        font-size: 1rem;
        font-weight: 600;
    }}
    [data-testid="stTab"][aria-selected="true"] {{
        background-color: {PURPLE};
    }}
    [data-testid="stTab"][aria-selected="true"] p {{
        color: white;
    }}
    @media (prefers-color-scheme: dark) {{
        .kpi-quiet .value {{ color: {LAVENDER}; }}
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="main-header"><h1>Language Access Data Explorer</h1></div>',
    unsafe_allow_html=True,
)

SHEETS_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


NUMERIC_COLUMNS = ["interpreter_connect_min", "response_time_min", "onscene_time_min"]
# Newer columns the Google Sheet may not have yet; the charts that use them
# show a note instead of crashing when they're missing.
OPTIONAL_NUMERIC_COLUMNS = ["ll_initiation_sec"]


def _clean_zip(series: pd.Series) -> pd.Series:
    """Treat zip codes as a category: strip float artifacts from Sheets
    (e.g. 98501.0 -> "98501") and turn blank cells into real nulls."""
    zip_str = series.astype("string").str.replace(r"\.0$", "", regex=True)
    return zip_str.replace("", pd.NA)


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    # Google Sheets returns empty cells as "" rather than null. Turn them into
    # real nulls so dropna()/notna() work the same as with the local CSV.
    text_cols = df.select_dtypes(include="object").columns
    df[text_cols] = df[text_cols].replace("", pd.NA)
    df["zip_code"] = _clean_zip(df["zip_code"])
    df["call_date"] = pd.to_datetime(df["call_date"])
    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in OPTIONAL_NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _sheet_id_and_tab():
    """Support either top-level sheet_id or [gsheet] block in secrets.toml."""
    if "gsheet" in st.secrets:
        sid = st.secrets["gsheet"]["sheet_id"]
        tab = st.secrets["gsheet"].get("worksheet", "calls")
    else:
        sid = st.secrets["sheet_id"]
        tab = st.secrets.get("worksheet", "calls")
    return sid, tab


def _has_sheet_secrets() -> bool:
    try:
        return "gcp_service_account" in st.secrets and (
            "sheet_id" in st.secrets or "gsheet" in st.secrets
        )
    except Exception:
        return False


def _load_from_sheet() -> pd.DataFrame:
    if gspread is None or Credentials is None:
        raise RuntimeError("Install gspread and google-auth to load from Google Sheets.")
    creds = Credentials.from_service_account_info(
        dict(st.secrets["gcp_service_account"]), scopes=SHEETS_SCOPES
    )
    sheet_id, worksheet_name = _sheet_id_and_tab()
    worksheet = gspread.authorize(creds).open_by_key(sheet_id).worksheet(worksheet_name)
    return pd.DataFrame(worksheet.get_all_records())


# ---------------------------------------------------------------------------
# Data loading — Google Sheet only (credentials in Streamlit secrets, never in git)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300)
def load_data():
    return _normalize(_load_from_sheet())


if not _has_sheet_secrets():
    st.error(
        "This app reads the study data from a private Google Sheet. "
        "Add the GCP service account and sheet_id to Streamlit secrets "
        "(see `.streamlit/secrets.toml.example`). "
        "`data/calls.csv` is not shipped in this repo."
    )
    st.stop()

df = load_data()

# ---------------------------------------------------------------------------
# Sidebar filters — shared across every call-center tab below. Call Center
# itself isn't a sidebar filter anymore; the tabs are the call-center filter.
# ---------------------------------------------------------------------------
st.sidebar.header("Filters")

call_centers_all = sorted(df["call_center"].dropna().unique())

dated = df["call_date"].dropna()
min_date, max_date = dated.min().date(), dated.max().date()
date_range = st.sidebar.date_input(
    "Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date,
)

interp_choice = st.sidebar.radio(
    "Interpreter Used?", options=["All", "Yes", "No"], horizontal=True,
)

lang_group_options = sorted(df["lang_group"].dropna().unique())
lang_group_sel = st.sidebar.multiselect("Language Group", options=lang_group_options, default=[])

zip_options = sorted(df["zip_code"].dropna().unique())
zip_sel = st.sidebar.multiselect("Zip Code", options=zip_options, default=[])

tod_options = [c for c in df["time_of_day"].cat.categories] if hasattr(df["time_of_day"], "cat") else sorted(df["time_of_day"].dropna().unique())
tod_sel = st.sidebar.multiselect("Time of Day", options=tod_options, default=[])

# ---------------------------------------------------------------------------
# Apply the shared filters (everything except call center, which the tabs
# below handle).
# ---------------------------------------------------------------------------
base_filtered = df

if isinstance(date_range, tuple) and len(date_range) == 2:
    start, end = date_range
    in_range = (base_filtered["call_date"].dt.date >= start) & (base_filtered["call_date"].dt.date <= end)
    base_filtered = base_filtered[in_range | base_filtered["call_date"].isna()]

if interp_choice != "All":
    base_filtered = base_filtered[base_filtered["interpreter_used"] == interp_choice]

if lang_group_sel:
    base_filtered = base_filtered[base_filtered["lang_group"].isin(lang_group_sel)]

if zip_sel:
    base_filtered = base_filtered[base_filtered["zip_code"].isin(zip_sel)]

if tod_sel:
    base_filtered = base_filtered[base_filtered["time_of_day"].isin(tod_sel)]

CORAL_TEAL = {"Yes": CORAL, "No": TEAL}

# Compliance colors. Deliberately NOT coral/teal: elsewhere on the site coral
# means "LL used", so reusing it for "no compliance" was confusing.
GRAY = "#9A95A1"
COMPLIANCE_COLORS = {"Compliance": PURPLE, "No compliance": GRAY}

# 5-level compliance detail, ordered from least to most compliant.
COMPLIANCE_DETAIL_ORDER = [
    "No acknowledgement",
    "Refused",
    "Unable / good reason not to",
    "Says they will follow",
    "Actively following",
]
COMPLIANCE_DETAIL_COLORS = {
    "No acknowledgement": "#5F5B66",
    "Refused": "#8A8591",
    "Unable / good reason not to": "#C9C5CE",
    "Says they will follow": LAVENDER,
    "Actively following": PURPLE,
}

LL_LABELS = {"Yes": "LL", "No": "No LL"}
LL_COLORS = {"LL": CORAL, "No LL": TEAL}
SMALL_N = 10  # groups with fewer calls than this are faded + hatched


def wilson_ci(k: int, n: int, z: float = 1.96):
    """95% Wilson score interval for a proportion k/n, returned in percent.
    Better than the normal approximation for small n or rates near 100%."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return (max(0.0, center - half) * 100, min(1.0, center + half) * 100)


def empty_notice():
    st.info("No calls match the current filters.")


def _zip_metrics(filtered: pd.DataFrame) -> pd.DataFrame:
    """One row per zip code (highest volume first) with the measures shown in
    the zip heat map grid and map."""
    g = filtered.dropna(subset=["zip_code"]).groupby("zip_code")
    m = pd.DataFrame({
        "Calls": g["call_id"].count(),
        "% LL calls": g["interpreter_used"].apply(lambda x: (x == "Yes").mean() * 100),
        "System delay (min)": g["interpreter_connect_min"].mean(),
        "Dispatch (min)": g["response_time_min"].mean(),
        "Onscene (min)": g["onscene_time_min"].mean(),
        "% hang-ups": g["hangup"].apply(lambda x: (x == "Yes").mean() * 100),
    })
    return m.sort_values("Calls", ascending=False)


@st.cache_data
def load_zip_centroids() -> pd.DataFrame:
    """Center point of every US zip code tabulation area (zip, lat, lon), from the
    Census Bureau's 2023 Gazetteer file. Public geography, not study data."""
    return pd.read_csv(
        Path(__file__).parent / "data" / "zip_centroids.csv", dtype={"zip_code": str}
    )


MAP_MEASURES = ["% LL calls", "System delay (min)", "Dispatch (min)", "Onscene (min)",
                "% hang-ups", "Calls"]
MAP_STYLE_SHADED = "Shaded zip code areas"
MAP_STYLE_BUBBLES = "Bubbles"
REGION_ALL = "All areas in the data"


@st.cache_resource
def load_zip_boundaries() -> dict:
    """Zip code boundary shapes for California and Washington, keyed by zip code.
    Simplified from the Census Bureau's 2020 cartographic boundary file (public
    geography, not study data). Zip codes outside CA/WA have no shape here."""
    path = Path(__file__).parent / "data" / "zip_boundaries_ca_wa.geojson"
    with open(path) as f:
        return {ft["properties"]["zip_code"]: ft for ft in json.load(f)["features"]}


def zip_state(zip_code: str) -> str:
    """State from the zip code's first three digits (USPS ranges)."""
    prefix = int(zip_code[:3])
    if 900 <= prefix <= 961:
        return "California"
    if 980 <= prefix <= 994:
        return "Washington"
    return "Other"


def scope_to_region(filtered: pd.DataFrame, region: str) -> pd.DataFrame:
    if region == REGION_ALL:
        return filtered
    if region in ("California", "Washington", "Other"):
        return filtered[filtered["zip_code"].map(lambda z: isinstance(z, str) and zip_state(z) == region)]
    return filtered[filtered["call_center"] == region.removeprefix("Area served by ")]


def region_options(filtered: pd.DataFrame) -> list:
    """Presets worth offering for the calls in view: each state, and each call
    center's area, when there is more than one of them."""
    zips = filtered["zip_code"].dropna()
    states = sorted({zip_state(z) for z in zips})
    centers = sorted(filtered["call_center"].dropna().unique())
    return (
        [REGION_ALL]
        + (states if len(states) > 1 else [])
        + ([f"Area served by {c}" for c in centers] if len(centers) > 1 else [])
    )


def _zip_map(filtered: pd.DataFrame, measure: str, style: str):
    """Zip code map. Shaded: each zip code's area is colored by `measure`.
    Bubbles: one bubble per zip code, size = calls, color = `measure`.
    Returns (figure or None, number of zip codes left off the map)."""
    m = _zip_metrics(filtered).reset_index().merge(
        load_zip_centroids(), on="zip_code", how="left"
    )
    shapes = load_zip_boundaries()
    if style == MAP_STYLE_SHADED:
        m = m[m["zip_code"].isin(shapes)]
        left_off = len(_zip_metrics(filtered)) - len(m)
    else:
        left_off = int(m["lat"].isna().sum())
    left_off += int(m[measure].isna().sum())
    m = m.dropna(subset=["lat", "lon", measure])
    if m.empty:
        return None, left_off
    lat_span = m["lat"].max() - m["lat"].min()
    lon_span = (m["lon"].max() - m["lon"].min()) * math.cos(math.radians(m["lat"].mean()))
    zoom = max(3.0, min(11.0, math.log2(360 / max(lat_span, lon_span, 0.05)) - 0.8))
    center = dict(lat=m["lat"].mean(), lon=m["lon"].mean())
    scale = [[0, "#E3C7E9"], [1, "#4B1F57"]]
    hover = {c: ":.1f" for c in MAP_MEASURES if c != "Calls"}
    hover.update({"Calls": True, "lat": False, "lon": False})
    if style == MAP_STYLE_SHADED:
        # Only ship the shapes being drawn, not all of CA and WA, to keep the page light.
        geojson = {"type": "FeatureCollection",
                   "features": [shapes[z] for z in m["zip_code"]]}
        fig = px.choropleth_map(
            m, geojson=geojson, locations="zip_code", featureidkey="properties.zip_code",
            color=measure, hover_name="zip_code", hover_data=hover,
            color_continuous_scale=scale, opacity=0.8, zoom=zoom, center=center,
            map_style="carto-positron",
        )
        fig.update_traces(marker_line_width=0.4, marker_line_color="white")
    else:
        fig = px.scatter_map(
            m, lat="lat", lon="lon", size="Calls", color=measure, hover_name="zip_code",
            hover_data=hover, size_max=28, zoom=zoom, center=center,
            color_continuous_scale=scale, map_style="carto-positron",
        )
        fig.update_traces(marker=dict(opacity=0.8))
    fig.update_layout(margin=dict(t=0, b=0, l=0, r=0), height=520)
    return fig, left_off


def _zip_heatmap(filtered: pd.DataFrame, top_n: int):
    """Grid of the `top_n` highest-volume zip codes (rows) by measures
    (columns). Each column is shaded on its own min-max scale, so colors compare
    zip codes within a measure; the printed numbers are the real values."""
    m = _zip_metrics(filtered).head(top_n)
    if m.empty:
        return None
    span = (m.max() - m.min()).replace(0, float("nan"))
    shade = ((m - m.min()) / span).fillna(0.5)
    pct_cols = {"% LL calls", "% hang-ups"}
    text = m.copy().astype(object)
    for col in m.columns:
        for z, v in m[col].items():
            if pd.isna(v):
                text.loc[z, col] = "–"
            elif col == "Calls":
                text.loc[z, col] = f"{int(v)}"
            elif col in pct_cols:
                text.loc[z, col] = f"{v:.0f}%"
            else:
                text.loc[z, col] = f"{v:.1f}"
    fig = go.Figure(go.Heatmap(
        z=shade.to_numpy(), x=list(m.columns), y=list(m.index.astype(str)),
        text=text.to_numpy(), texttemplate="%{text}",
        colorscale=[[0, "#F3EAF5"], [1, PURPLE]], showscale=False, xgap=2, ygap=2,
        hoverinfo="skip",
    ))
    fig.update_yaxes(autorange="reversed", type="category", title="")
    fig.update_xaxes(side="top", title="")
    fig.update_layout(margin=dict(t=10, b=10), height=max(260, 28 * len(m) + 70))
    return fig


VIEW_COUNTS = "Number of calls"
VIEW_PCT = "% within group"


def count_bar(summary, x, color, show_pct, *, barmode, order=None,
              color_discrete_map=None, category_orders=None, labels=None):
    """Bar chart of `summary` (columns: x, color, count) as call counts, or as
    the % of calls within each x category so groups of different sizes can be
    compared. In % mode each x label also shows that group's n."""
    s = summary.copy()
    totals = s.groupby(x)["count"].sum()
    if order is None:
        order = list(dict.fromkeys(s[x]))
    order = [o for o in order if o in totals.index]
    if show_pct:
        s["value"] = s["count"] / s[x].map(totals) * 100
        tick = {k: f"{k} (n={totals[k]:,})" for k in totals.index}
        s[x] = s[x].map(tick)
        order = [tick[o] for o in order]
    else:
        s["value"] = s["count"]
    fig = px.bar(
        s, x=x, y="value", color=color, barmode=barmode,
        color_discrete_map=color_discrete_map,
        category_orders={**(category_orders or {}), x: order},
        hover_data={"count": True, "value": ":.1f" if show_pct else False},
        labels={**(labels or {}), "value": "% of calls in group" if show_pct else "Calls",
                "count": "Calls"},
    )
    if show_pct:
        fig.update_yaxes(ticksuffix="%", range=[0, 100])
    fig.update_layout(legend_title="", margin=dict(t=10, b=10))
    return fig


# ---------------------------------------------------------------------------
# Prearrival Instructions & Compliance
#
# Compliance is one of the study's binary outcomes. It is only coded when the
# call-taker gave prearrival instructions (PAI), so every number in this
# section uses "calls with PAI" as the denominator, not all calls.
#
# Columns used:
#   compliance         Compliance / No compliance (SPSS compliance_bin)
#   compliance_detail  5-level coding behind it (SPSS compliance)
#   prearrival_type    None given / Non-CPR / CPR (SPSS pai_threeway)
#   relationship_group Self / Family-household / Professional / Stranger-other-
#                      unknown, grouped from SPSS relation
# compliance_detail and prearrival_type were added to prep_data.py in Nov 2026,
# relationship_group in Dec 2026. If the Google Sheet doesn't have them yet, the
# parts that need them are skipped with a note instead of crashing.
# ---------------------------------------------------------------------------
COMPARE_OPTIONS = {
    "Prearrival type": "prearrival_type",
    "Relationship to patient": "relationship_group",
    "Language group": "lang_group",
    "Call center": "call_center",
}
LANG_GROUP_ORDER = ["Spanish", "High-frequency", "Low-frequency", "Unknown"]
RELATIONSHIP_ORDER = [
    "Self", "Family / household", "Professional / care staff", "Stranger / other / unknown",
]


def _compliance_rates(pai: pd.DataFrame, group_col: str | None) -> pd.DataFrame:
    """% compliant with Wilson 95% CI, by LL use and (optionally) group_col."""
    keys = ["ll"] + ([group_col] if group_col else [])
    rows = []
    for key_vals, grp in pai.groupby(keys, observed=True):
        key_vals = key_vals if isinstance(key_vals, tuple) else (key_vals,)
        n = len(grp)
        k = int(grp["compliance"].eq("Compliance").sum())
        lo, hi = wilson_ci(k, n)
        row = dict(zip(keys, key_vals))
        row.update(n=n, k=k, pct=k / n * 100, lo=lo, hi=hi)
        rows.append(row)
    return pd.DataFrame(rows)


def _compliance_rate_chart(pai: pd.DataFrame, compare_by: str) -> go.Figure:
    group_col = COMPARE_OPTIONS[compare_by]

    if group_col == "prearrival_type":
        # "All prearrivals" first, then each type that actually had PAI.
        overall = _compliance_rates(pai, None).assign(prearrival_type="All prearrivals")
        by_type = _compliance_rates(pai, group_col)
        rates = pd.concat([overall, by_type], ignore_index=True)
        order = ["All prearrivals"] + [t for t in ["CPR", "Non-CPR"] if t in set(by_type[group_col])]
    else:
        rates = _compliance_rates(pai, group_col)
        present = set(rates[group_col]) if len(rates) else set()
        if group_col == "lang_group":
            order = [g for g in LANG_GROUP_ORDER if g in present]
        elif group_col == "relationship_group":
            order = [g for g in RELATIONSHIP_ORDER if g in present]
        else:
            order = sorted(present)

    # One bar per (category, LL use) pair that has data. Built as a single
    # trace with an explicit x position per bar so a category that only has LL
    # calls (e.g. Spanish) gets a centered bar instead of a half-empty slot.
    rates = rates.dropna(subset=["n"])
    cats = [c for c in order if c in set(rates[group_col])]
    xs, tickvals, ticktext = [], [], []
    bars = []
    for i, cat in enumerate(cats):
        present = [ll for ll in ["LL", "No LL"] if ((rates[group_col] == cat) & (rates["ll"] == ll)).any()]
        offsets = [0.0] if len(present) == 1 else [-0.21, 0.21]
        for ll, off in zip(present, offsets):
            r = rates[(rates[group_col] == cat) & (rates["ll"] == ll)].iloc[0]
            bars.append((i + off, ll, r))
        tickvals.append(i)
        ticktext.append(cat)

    fig = go.Figure()
    if bars:
        x = [b[0] for b in bars]
        ll_of = [b[1] for b in bars]
        r = pd.DataFrame([b[2] for b in bars])
        small = (r["n"] < SMALL_N).tolist()
        fig.add_trace(go.Bar(
            x=x, y=r["pct"], width=0.38, showlegend=False,
            marker=dict(
                color=[LL_COLORS[ll] for ll in ll_of],
                opacity=[0.45 if sm else 1.0 for sm in small],
                pattern=dict(shape=["/" if sm else "" for sm in small], fgcolor="white"),
            ),
            error_y=dict(
                type="data", symmetric=False,
                array=r["hi"] - r["pct"], arrayminus=r["pct"] - r["lo"],
                color="#5F5B66", thickness=1.2, width=4,
            ),
            text=[f"{p:.0f}%<br>n={int(n)}" for p, n in zip(r["pct"], r["n"])],
            textposition="inside", insidetextanchor="start",
            textfont=dict(color=["#2C2A30" if sm else "white" for sm in small], size=12),
            customdata=list(zip(
                [ticktext[round(xi)] for xi in x], ll_of,
                r["k"], r["n"], r["lo"], r["hi"],
            )),
            hovertemplate=(
                "<b>%{customdata[0]} · %{customdata[1]}</b><br>"
                "%{y:.0f}% compliant (%{customdata[2]:.0f} of %{customdata[3]:.0f})<br>"
                "95% CI %{customdata[4]:.0f}–%{customdata[5]:.0f}%<extra></extra>"
            ),
        ))
        # Legend entries only (no data).
        for ll in ["LL", "No LL"]:
            if ll in ll_of:
                fig.add_trace(go.Bar(x=[None], y=[None], name=ll, marker_color=LL_COLORS[ll]))

    fig.update_layout(
        barmode="overlay",
        yaxis=dict(title="% of calls with PAI that complied", range=[0, 105], ticksuffix="%"),
        xaxis=dict(title="", tickmode="array", tickvals=tickvals, ticktext=ticktext,
                   range=[-0.6, len(tickvals) - 0.4]),
        legend=dict(title="", orientation="h", y=1.08, x=0),
        margin=dict(t=30, b=10),
    )
    return fig


def _compliance_detail_chart(pai: pd.DataFrame) -> go.Figure:
    counts = (
        pai.dropna(subset=["compliance_detail"])
        .groupby(["ll", "compliance_detail"]).size().rename("count").reset_index()
    )
    counts["pct"] = counts["count"] / counts.groupby("ll")["count"].transform("sum") * 100
    totals = counts.groupby("ll")["count"].sum()
    rows = [ll for ll in ["No LL", "LL"] if ll in totals.index]
    labels = {ll: f"{ll} (n={totals[ll]})" for ll in rows}

    fig = go.Figure()
    for level in COMPLIANCE_DETAIL_ORDER:
        sub = counts[counts["compliance_detail"] == level].set_index("ll").reindex(rows)
        sub = sub.fillna({"count": 0, "pct": 0})
        fig.add_trace(go.Bar(
            name=level, orientation="h",
            y=[labels[r] for r in rows], x=sub["pct"],
            marker=dict(color=COMPLIANCE_DETAIL_COLORS[level], line=dict(color="white", width=1)),
            text=[f"{p:.0f}%" if p >= 6 else "" for p in sub["pct"]],
            textposition="inside", insidetextanchor="middle",
            textfont=dict(color="white" if level in ("No acknowledgement", "Actively following") else "#2C2A30"),
            customdata=sub["count"].to_numpy(),
            hovertemplate=f"<b>{level}</b><br>%{{x:.0f}}% (%{{customdata:.0f}} calls)<extra></extra>",
        ))
    fig.update_layout(
        barmode="stack",
        xaxis=dict(title="% of calls with PAI", range=[0, 100], ticksuffix="%"),
        yaxis=dict(title=""),
        legend=dict(title="", orientation="h", y=-0.35, x=0, traceorder="normal"),
        margin=dict(t=10, b=10), height=260,
    )
    return fig


def render_compliance_section(filtered: pd.DataFrame, key: str):
    st.header("Prearrival Instructions & Compliance")

    has_type = "prearrival_type" in filtered.columns
    has_detail = "compliance_detail" in filtered.columns

    pai = filtered[filtered["compliance"].notna()].copy()
    pai["ll"] = pai["interpreter_used"].map(LL_LABELS)
    pai = pai[pai["ll"].notna()]

    total = len(filtered)
    if not total:
        empty_notice()
        return

    # Stat cards: how many calls got PAI, and the headline rate for each group.
    def rate(ll):
        g = pai[pai["ll"] == ll]
        return (f"{g['compliance'].eq('Compliance').mean() * 100:.0f}%", len(g)) if len(g) else ("–", 0)

    ll_rate, ll_n = rate("LL")
    no_rate, no_n = rate("No LL")
    c1, c2, c3 = st.columns(3)
    for col, value, label in zip(
        [c1, c2, c3],
        [f"{len(pai):,} of {total:,}", ll_rate, no_rate],
        ["Calls with prearrival instructions",
         f"Complied · LL calls (n={ll_n})", f"Complied · No LL calls (n={no_n})"],
    ):
        col.markdown(
            f'<div class="stat-card"><div class="value">{value}</div>'
            f'<div class="label">{label}</div></div>',
            unsafe_allow_html=True,
        )

    st.caption(
        "Compliance is only coded when the call-taker gave prearrival instructions (PAI), "
        "so every rate here uses **calls with PAI** as the denominator. \"Complied\" is the "
        "study's binary compliance measure (`compliance`): mostly calls where the caller "
        "said they would follow the instructions or was seen actively following them."
    )
    st.write("")

    if pai.empty:
        st.info("None of the calls in the current filter received prearrival instructions.")
        return

    st.subheader("Compliance Rate, LL vs. No LL")
    options = [o for o, col in COMPARE_OPTIONS.items() if col in filtered.columns]
    has_relationship = "relationship_group" in filtered.columns
    compare_by = st.radio(
        "Compare by", options=options, horizontal=True, key=f"compliance_compare_{key}",
    )
    st.caption(
        "Bars show % of calls with PAI where the caller complied; whiskers are 95% "
        f"confidence intervals (Wilson). Faded, striped bars have fewer than {SMALL_N} "
        "calls, so treat them with caution. CPR instructions are the hardest to follow "
        "and are worth looking at separately from other PAI. Spanish / High- / "
        "Low-frequency language groups are almost all LL calls; Unknown is almost all "
        "No LL. Call center differences reflect how each center was sampled as much as "
        "real performance (see About these four call centers). Relationship to patient "
        "groups the study's `relation` coding: Self; Family / household (spouse/partner, "
        "adult child, minor child, parent, other household or family member); Professional "
        "/ care staff (CNA or care home staff); and Stranger / other / unknown. The raw "
        "coding has no separate friend category.\n\n"
        "Variables: `compliance`, `interpreter_used`, plus `prearrival_type`, "
        "`relationship_group`, `lang_group`, or `call_center` depending on the comparison."
    )
    st.plotly_chart(
        _compliance_rate_chart(pai, compare_by),
        width="stretch", key=f"compliance_rate_{key}",
    )
    if not has_type:
        st.caption(
            "To compare CPR vs. other prearrivals, add the `prearrival_type` column to the "
            "Google Sheet (re-run `data/prep_data.py` and re-import `calls.csv`)."
        )
    if not has_relationship:
        st.caption(
            "To compare by relationship to patient, add the `relationship_group` column to "
            "the Google Sheet (re-run `data/prep_data.py` and re-import `calls.csv`)."
        )

    st.subheader("What Compliance Looked Like")
    st.caption(
        "The full 5-level coding behind the yes/no measure, among calls with PAI. "
        "Gray = did not comply, purple = complied. \"Unable / good reason not to\" covers "
        "callers who physically couldn't follow the instructions.\n\n"
        "Variables: `compliance_detail`, `interpreter_used`."
    )
    if has_detail and pai["compliance_detail"].notna().any():
        st.plotly_chart(
            _compliance_detail_chart(pai),
            width="stretch", key=f"compliance_detail_{key}",
        )
    else:
        st.caption(
            "Not available yet: add the `compliance_detail` column to the Google Sheet "
            "(re-run `data/prep_data.py` and re-import `calls.csv`)."
        )


# ---------------------------------------------------------------------------
# The full dashboard body. Called once per call-center tab below — every
# chart, filter, and caption is identical across tabs; only which rows get
# passed in as `filtered` changes (all centers, or just the active tab's).
# ---------------------------------------------------------------------------
def render_dashboard(filtered: pd.DataFrame, key: str = "all", label: str = "All Call Centers"):
    total_calls = len(filtered)
    pct_interp = (filtered["interpreter_used"].eq("Yes").mean() * 100) if total_calls else 0
    # interpreter_connect_min = OPI connection time minus access time — the full
    # time a caller/PST spent on hold waiting for an interpreter (system delay).
    avg_system_delay = filtered["interpreter_connect_min"].mean() if total_calls else 0

    st.markdown(f'<p class="showing">Showing <b>{label}</b></p>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    for col, value, card_label in zip(
        [c1, c2, c3],
        [f"{total_calls:,}", f"{pct_interp:.0f}%", f"{avg_system_delay:.1f} min"],
        ["Total Calls", "Interpreter Use", "Avg System Delay"],
    ):
        col.markdown(
            f'<div class="kpi-quiet"><span class="value">{value}</span>'
            f'<span class="label">{card_label}</span></div>',
            unsafe_allow_html=True,
        )

    st.caption(
        "Total Calls = count of `call_id` in the current filter. Interpreter Use = share "
        "of `interpreter_used` equal to \"Yes.\" Avg System Delay = mean of "
        "`interpreter_connect_min` (OPI connection timestamp minus OPI access timestamp — "
        "the minutes a caller/PST spent on hold waiting for an interpreter to pick up)."
    )

    view_mode = st.radio(
        "Bar charts that group calls by category (interpreter use, language groups, "
        "emergency type, hang-ups, jargon, emotion) show:",
        options=[VIEW_COUNTS, VIEW_PCT], horizontal=True, key=f"view_mode_{key}",
        help="% within group divides each bar by the total calls in its x-axis group, "
             "so groups of different sizes can be compared. Hover a bar for the raw "
             "count; the group's n is shown in its axis label.",
    )
    show_pct = view_mode == VIEW_PCT

    st.write("")

    # -----------------------------------------------------------------------
    # Charts, grouped by category (see the team's plot-tracking sheet).
    # Language Access is kept first; order within a category doesn't matter.
    # When adding a new chart, pick (or add) a category section for it below.
    # -----------------------------------------------------------------------

    st.header("Call Center Detail")

    with st.expander("About these four call centers — read before comparing", expanded=True):
        st.markdown(
            """
Study calls come from **four Emergency Communication Centers (ECCs)**: Valley,
NORCOM, and Benton/Franklin in Washington State, and Verdugo in California. All
four follow Criteria-Based Dispatch (CBD) or closely related protocols, but they
were **not sampled the same way**, so raw center-to-center differences below
reflect study design as much as (or more than) real differences between centers:

- **Purposive sampling, not real-world volume.** Each month, calls were drawn
  as 15 Language Line (LL) and 15 non-LL calls per center. Center-level LL-use
  rates and call counts here do not reflect each center's actual LL usage or
  volume.
- **LL calls were oversampled from Benton/Franklin and Verdugo**, and high
  acuity BLS calls were added to the NORCOM sample, to balance unequal group
  sizes and maintain analytic power — this inflates LL share at those sites
  relative to a true random sample.
- **Benton/Franklin joined the study partway through**, added later to supply
  a rural ECC perspective and more LL calls. Its sample is backfilled and
  covers a shorter window than the other three centers, and it is the
  smallest sample of the four.
- **One center had a two-month gap in data collection**, so the study does
  not have full capture of all language-barrier calls from two of the four
  centers.

Treat the breakdowns below as descriptive context for this dataset, not as
evidence about which call center performs better.
            """
        )

    if total_calls:
        st.caption(
            "Each card groups calls by `call_center` and shows: count of `call_id`; "
            "% of `interpreter_used` = \"Yes\"; and the mean, per center, of "
            "`interpreter_connect_min` (system delay), `response_time_min` (dispatch "
            "time), and `onscene_time_min` (onscene time), all in minutes."
        )
        center_summary = (
            filtered.groupby("call_center")
            .agg(
                calls=("call_id", "count"),
                pct_ll=("interpreter_used", lambda s: (s == "Yes").mean() * 100),
                avg_system_delay=("interpreter_connect_min", "mean"),
                avg_response=("response_time_min", "mean"),
                avg_onscene=("onscene_time_min", "mean"),
            )
            .reset_index()
            .sort_values("calls", ascending=False)
        )

        center_cols = st.columns(len(center_summary))
        for col, row in zip(center_cols, center_summary.itertuples()):
            col.markdown(
                f'<div class="stat-card"><div class="value">{row.calls}</div>'
                f'<div class="label">{row.call_center}</div></div>',
                unsafe_allow_html=True,
            )
            col.caption(
                f"{row.pct_ll:.0f}% LL use  \n"
                f"System delay: {row.avg_system_delay:.1f} min  \n"
                f"Dispatch: {row.avg_response:.1f} min  \n"
                f"Onscene: {row.avg_onscene:.1f} min"
            )

        st.write("")

        st.caption(
            "Mean `response_time_min` (dispatch time) and `onscene_time_min` (onscene "
            "time) per `call_center`, in minutes."
        )
        center_time_summary = (
            filtered.groupby("call_center")[["response_time_min", "onscene_time_min"]]
            .mean().reset_index()
            .melt(id_vars="call_center", var_name="metric", value_name="minutes")
        )
        center_time_summary["metric"] = center_time_summary["metric"].map({
            "response_time_min": "Dispatch time",
            "onscene_time_min": "Onscene time",
        })
        fig = px.bar(
            center_time_summary, x="call_center", y="minutes", color="metric", barmode="group",
            color_discrete_map={"Dispatch time": CORAL, "Onscene time": TEAL},
            labels={"call_center": "", "minutes": "Avg Minutes", "metric": ""},
        )
        fig.update_layout(legend_title="", margin=dict(t=10, b=10))
        st.plotly_chart(fig, width="stretch")
    else:
        empty_notice()

    st.header("Language Access")
    chart_col1, chart_col2 = st.columns(2)

    with chart_col1:
        st.subheader("Interpreter Use by Call Center")
        st.caption(
            "Note. Due to random stratified sampling procedures and adjustments made to "
            "sampling strategy to balance unequal group sizes, the proportions displayed "
            "above only apply to this specific sample and should not be taken to represent "
            "true proportions of interpreter use. For example, Language Line calls were "
            "purposefully oversampled from Benton/Franklin and Verdugo. Similarly, high "
            "acuity BLS calls were included in the NORCOM sample to increase the "
            "proportion of Language Line calls from that site.\n\n"
            "Variables: `call_center`, `interpreter_used` (Yes/No). Bars count `call_id` (or show % within group; see the toggle above the charts)."
        )
        if total_calls:
            summary = (
                filtered.groupby(["call_center", "interpreter_used"])
                .size().reset_index(name="count")
            )
            fig = count_bar(
                summary, "call_center", "interpreter_used", show_pct, barmode="group",
                color_discrete_map=CORAL_TEAL,
                labels={"call_center": "", "interpreter_used": "Interpreter"},
            )
            st.plotly_chart(fig, width="stretch", key=f"interp_by_center_{key}")
        else:
            empty_notice()

    with chart_col2:
        st.subheader("Language Groups by Call Center")
        st.caption(
            "Note. 90% of calls with a known caller language were identified through the "
            "process of requesting an interpreter. As a result, the unknown language group "
            "is almost entirely made up of Language Barrier calls that did not access an "
            "interpreter. High-frequency languages include: Russian, Vietnamese, Armenian, "
            "and Mandarin. Low frequency languages include: Amharic, Arabic, Cantonese, "
            "Creole, Dari, Farsi, French, Japanese, Korean, Nepali, Pashto, Persian, "
            "Portuguese, Punjabi, Somali, Thai, Tigrinya, and Ukrainian.\n\n"
            "Variables: `call_center`, `lang_group` (Spanish / High-frequency / "
            "Low-frequency / Unknown). Bars count `call_id` (or show % within group; see the toggle above the charts)."
        )
        if total_calls:
            summary = (
                filtered.groupby(["call_center", "lang_group"])
                .size().reset_index(name="count")
            )
            fig = count_bar(
                summary, "call_center", "lang_group", show_pct, barmode="stack",
                labels={"call_center": "", "lang_group": "Language Group"},
            )
            st.plotly_chart(fig, width="stretch", key=f"lang_by_center_{key}")
        else:
            empty_notice()

    chart_col3, chart_col4 = st.columns(2)

    with chart_col3:
        st.subheader("Emergency Type Within Language Group")
        st.caption(
            "Variables: `lang_group`, `emergency_type` (the call's final incident/type "
            "code — e.g. respiratory distress, cardiac arrest). Bars count `call_id` (or show % within group; see the toggle above the charts); "
            "calls with no recorded `emergency_type` are dropped."
        )
        if total_calls:
            summary = (
                filtered.dropna(subset=["emergency_type"])
                .groupby(["lang_group", "emergency_type"])
                .size().reset_index(name="count")
            )
            fig = count_bar(
                summary, "lang_group", "emergency_type", show_pct, barmode="stack",
                labels={"lang_group": "", "emergency_type": "Emergency Type"},
            )
            st.plotly_chart(fig, width="stretch", key=f"emergency_type_{key}")
        else:
            empty_notice()

    with chart_col4:
        st.subheader("Language Line Hold Duration (System Delays) by Language Frequency Groups")
        st.caption(
            "System delay = OPI connection time minus access time (full time on hold). "
            "Bars show the mean with error bars spanning the IQR. The Unknown group is "
            "dropped — very few of those calls actually connected to an interpreter. "
            "In the published study, system delay ranged from 27s (SD 22) for Spanish "
            "speakers to 133s (SD 113) for Russian speakers — the shortest and longest "
            "among the five most common languages (manuscript Results).\n\n"
            "Variables: `lang_group`, `interpreter_connect_min`."
        )
        if total_calls:
            connect = filtered.dropna(subset=["interpreter_connect_min"])
            connect = connect[connect["lang_group"] != "Unknown"]
            summary = (
                connect.groupby("lang_group")["interpreter_connect_min"]
                .agg(mean="mean", q25=lambda s: s.quantile(0.25), q75=lambda s: s.quantile(0.75))
                .reset_index()
            )
            summary["err_plus"] = summary["q75"] - summary["mean"]
            summary["err_minus"] = summary["mean"] - summary["q25"]
            fig = px.bar(
                summary, x="lang_group", y="mean",
                error_y="err_plus", error_y_minus="err_minus",
                labels={"lang_group": "", "mean": "Avg System Delay (min)"},
                color_discrete_sequence=[PURPLE],
            )
            fig.update_layout(margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch")
        else:
            empty_notice()

    st.subheader("Time to Language Line Initiation by Initiating Party")
    st.caption(
        "How many seconds into the call Language Line was requested (`ll_initiation_sec`), "
        "split by who started it (`ll_initiator`): the caller / responsible party, or the "
        "call taker. Boxes show the median and IQR; dots are individual calls. Only calls "
        "that actually reached Language Line are included. Attempts that were declined "
        "never connected and have no initiation time.\n\n"
        "Variables: `ll_initiator`, `ll_initiation_sec` (the SPSS `opiin` and `opiacc_ts` "
        "fields; see the data dictionary for how the time was derived)."
    )
    if "ll_initiator" in filtered.columns and "ll_initiation_sec" in filtered.columns:
        init = filtered[
            filtered["ll_initiator"].isin(["Caller / RP", "Call taker"])
            & filtered["ll_initiation_sec"].notna()
        ]
        if len(init):
            stats = init.groupby("ll_initiator")["ll_initiation_sec"].agg(
                n="count", med="median",
                q1=lambda x: x.quantile(0.25), q3=lambda x: x.quantile(0.75),
            )
            tick = {g: f"{g} (n={int(r.n)})" for g, r in stats.iterrows()}
            init = init.assign(party=init["ll_initiator"].map(tick))
            fig = px.box(
                init, x="party", y="ll_initiation_sec", color="ll_initiator", points="all",
                category_orders={"party": [tick[g] for g in ["Caller / RP", "Call taker"] if g in tick]},
                color_discrete_map={"Caller / RP": PURPLE, "Call taker": LAVENDER},
                labels={"party": "", "ll_initiation_sec": "Seconds into call"},
            )
            fig.update_layout(showlegend=False, margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch", key=f"ll_initiation_{key}")
            st.caption("  \n".join(
                f"{g}: median {r.med:.0f} s (IQR {r.q1:.0f} to {r.q3:.0f}), n={int(r.n)}"
                for g, r in stats.iterrows()
            ))
        else:
            empty_notice()
    else:
        st.caption(
            "Not available yet: add the `ll_initiator` and `ll_initiation_sec` columns to the "
            "Google Sheet (re-run `data/prep_data.py` and re-import `calls.csv`)."
        )

    st.header("Response Patterns")
    st.caption(
        "`response_time_min` = manuscript Table 2's \"time to first dispatch\"; "
        "`onscene_time_min` = \"time to first arrival on scene.\" Published study-wide "
        "medians [IQR]: dispatch 1.59 min [0.78, 1.93] (non-LL 1.26, LL 2.01); arrival "
        "on scene 7.52 min [5.62, 8.60] (non-LL 7.09, LL 8.13) — useful as a sanity "
        "check against whatever filtered subset you're viewing below."
    )

    st.subheader("Calls per Week")
    st.caption(
        "Variables: `call_date`, `call_id`. Weekly count of `call_id`, grouped by the "
        "week of `call_date`; calls with no recorded `call_date` are excluded."
    )
    dated_filtered = filtered.dropna(subset=["call_date"])
    if len(dated_filtered):
        weekly = (
            dated_filtered.set_index("call_date")
            .resample("W")["call_id"].count()
            .reset_index(name="calls")
        )
        fig = px.line(weekly, x="call_date", y="calls", labels={"call_date": "", "calls": "Calls"})
        fig.update_traces(line_color=PURPLE)
        fig.update_layout(margin=dict(t=10, b=10))
        st.plotly_chart(fig, width="stretch")
    else:
        empty_notice()

    st.subheader("Dispatch and Onscene Time by Zip Code (Top 15 by Volume)")
    st.caption(
        "Variables: `zip_code`, `response_time_min` (dispatch time), `onscene_time_min` "
        "(onscene time). Mean minutes per zip code, limited to the 15 zip codes with the "
        "most calls (`call_id`) in the current filter; n per zip code shown in the axis label."
    )
    if total_calls:
        zip_counts = filtered["zip_code"].value_counts()
        top_zips = zip_counts.nlargest(15).index
        zip_filtered = filtered[filtered["zip_code"].isin(top_zips)]
        zip_summary = (
            zip_filtered.groupby("zip_code")[["response_time_min", "onscene_time_min"]]
            .mean().reset_index()
            .melt(id_vars="zip_code", var_name="metric", value_name="minutes")
        )
        zip_summary["metric"] = zip_summary["metric"].map({
            "response_time_min": "Dispatch time",
            "onscene_time_min": "Onscene time",
        })
        zip_labels = {z: f"{z} (n={zip_counts[z]})" for z in top_zips}
        zip_summary["zip_label"] = zip_summary["zip_code"].map(zip_labels)
        fig = px.bar(
            zip_summary, x="zip_label", y="minutes", color="metric", barmode="group",
            color_discrete_map={"Dispatch time": CORAL, "Onscene time": TEAL},
            labels={"zip_label": "", "minutes": "Avg Minutes", "metric": ""},
        )
        fig.update_xaxes(
            type="category", categoryorder="array",
            categoryarray=[zip_labels[z] for z in top_zips],
        )
        fig.update_layout(legend_title="", margin=dict(t=10, b=10))
        st.plotly_chart(fig, width="stretch")
    else:
        empty_notice()

    st.subheader("Zip Code Heat Map")
    st.caption(
        "One row per zip code (highest-volume first), one column per measure. Each column "
        "is shaded on its own scale (darker = higher within that column), and the numbers "
        "are the actual values. Not a geographic map. Zip codes with few calls give "
        "unstable averages; check the Calls column.\n\n"
        "Variables: `zip_code`; Calls = count of `call_id`; % LL calls = share of "
        "`interpreter_used` = \"Yes\"; System delay = mean `interpreter_connect_min` (LL "
        "calls only); Dispatch = mean `response_time_min`; Onscene = mean "
        "`onscene_time_min`; % hang-ups = share of `hangup` = \"Yes\"."
    )
    n_zips = filtered["zip_code"].nunique()
    if n_zips:
        top_n = st.slider(
            "Zip codes to show", min_value=1, max_value=min(40, n_zips),
            value=min(20, n_zips), key=f"zip_heatmap_n_{key}",
        ) if n_zips > 1 else 1
        st.plotly_chart(
            _zip_heatmap(filtered, top_n), width="stretch",
            key=f"zip_heatmap_{key}",
        )
    else:
        empty_notice()

    st.subheader("Zip Code Map")
    st.caption(
        "Shaded: each zip code's area is colored by the chosen measure (darker = higher). "
        "Bubbles: each zip code is a dot at the center of its area, sized by number of "
        "calls. Zip codes with few calls give unstable averages, so hover to see the call "
        "count (shown on both views). Zip codes with no value for the chosen measure (for "
        "example no LL calls, so no system delay) are left off. Shaded areas are drawn "
        "from Census Bureau boundaries for California and Washington zip codes only; "
        "use Bubbles for a zip code elsewhere. The region menu only changes this map, "
        "not the rest of the page.\n\n"
        "Variables: `zip_code` (matched to Census Bureau zip code boundaries and center "
        "points), plus the same measures as the grid above."
    )
    if filtered["zip_code"].notna().any():
        mc1, mc2, mc3 = st.columns(3)
        map_style = mc1.radio(
            "Map style", [MAP_STYLE_SHADED, MAP_STYLE_BUBBLES], key=f"zip_map_style_{key}",
        )
        map_measure = mc2.selectbox(
            "Color by", MAP_MEASURES, key=f"zip_map_measure_{key}",
        )
        region = mc3.selectbox(
            "Region", region_options(filtered), key=f"zip_map_region_{key}",
        )
        map_fig, left_off = _zip_map(scope_to_region(filtered, region), map_measure, map_style)
        if map_fig is None:
            st.info("No zip codes have a value for this measure in this region.")
        else:
            st.plotly_chart(map_fig, width="stretch", key=f"zip_map_{key}")
            if left_off:
                st.caption(f"{left_off} zip code(s) are not shown (no value for this measure, or no shape for it).")
    else:
        empty_notice()

    render_compliance_section(filtered, key)

    st.header("Caller Behavior")

    st.subheader("Hang-Ups Within Language Group")
    st.caption(
        "Variables: `lang_group`, `hangup` (Yes/No). Bars count `call_id` (or show % within group; see the toggle above the charts). "
        "Hang-ups are rare in this dataset, so some bars will be thin."
    )
    if total_calls:
        summary = (
            filtered.groupby(["lang_group", "hangup"])
            .size().reset_index(name="count")
        )
        summary["hangup"] = summary["hangup"].map({"Yes": "Hang Up", "No": "No Hang Up"})
        fig = count_bar(
            summary, "lang_group", "hangup", show_pct, barmode="group",
            color_discrete_map={"Hang Up": CORAL, "No Hang Up": TEAL},
            labels={"lang_group": "", "hangup": ""},
        )
        st.plotly_chart(fig, width="stretch", key=f"hangups_{key}")
    else:
        empty_notice()

    st.header("Dispatcher Communication")
    chart_col5, chart_col6 = st.columns(2)

    with chart_col5:
        st.subheader("Jargon Use vs. Caller Compliance")
        st.caption(
            "Variables: `jargon_validation` (whether/how the dispatcher validated jargon "
            "the caller used: no validation, validated with jargon, or validated without "
            "jargon), `compliance` (whether the caller followed prearrival instructions). "
            "Bars count `call_id` (or show % within group; see the toggle above the charts). Only calls where prearrival instructions were given "
            "have a compliance value; see Prearrival Instructions & Compliance above."
        )
        if total_calls:
            summary = (
                filtered.dropna(subset=["jargon_validation", "compliance"])
                .groupby(["jargon_validation", "compliance"])
                .size().reset_index(name="count")
            )
            fig = count_bar(
                summary, "jargon_validation", "compliance", show_pct, barmode="group",
                color_discrete_map=COMPLIANCE_COLORS,
                category_orders={"compliance": ["Compliance", "No compliance"]},
                labels={"jargon_validation": "", "compliance": ""},
            )
            st.plotly_chart(fig, width="stretch", key=f"jargon_compliance_{key}")
        else:
            empty_notice()

    with chart_col6:
        st.subheader("Caller Emotion vs. Emotion Validation")
        st.caption(
            "Variables: `caller_emotion` (the caller's baseline emotion level: None, "
            "Some, A lot), `emotion_validated` (Yes/No — whether the call-taker "
            "acknowledged/validated the caller's emotion). Bars count `call_id` (or show % within group; see the toggle above the charts)."
        )
        if total_calls:
            summary = (
                filtered.dropna(subset=["caller_emotion", "emotion_validated"])
                .groupby(["caller_emotion", "emotion_validated"])
                .size().reset_index(name="count")
            )
            fig = count_bar(
                summary, "caller_emotion", "emotion_validated", show_pct, barmode="group",
                order=["None", "Some", "A lot"], color_discrete_map=CORAL_TEAL,
                labels={"caller_emotion": "", "emotion_validated": "Emotion Validated"},
            )
            st.plotly_chart(fig, width="stretch", key=f"emotion_validation_{key}")
        else:
            empty_notice()


# ---------------------------------------------------------------------------
# Call-center tabs. Same dashboard behind every tab — only the slice of
# `base_filtered` passed to render_dashboard() changes.
# ---------------------------------------------------------------------------
tab_labels = ["All Call Centers"] + call_centers_all
# Counts in the labels are study totals (not the filtered counts) on purpose:
# Streamlit remembers the selected tab by its label, so a label that changed with
# the sidebar filters would bounce the selection back to the first tab.
center_counts = df["call_center"].value_counts()
tab_titles = [f"All Call Centers  ·  {len(df):,}"] + [
    f"{c}  ·  {int(center_counts.get(c, 0)):,}" for c in call_centers_all
]
st.markdown('<p class="nav-label">Browse by call center</p>', unsafe_allow_html=True)
# on_change="rerun" makes tabs lazy: only the selected tab's charts are built,
# instead of all five tabs' charts on every run.
tabs = st.tabs(tab_titles, on_change="rerun", key="center_tab")
for label, tab in zip(tab_labels, tabs):
    if not tab.open:
        continue
    with tab:
        if label == "All Call Centers":
            render_dashboard(base_filtered, key="all", label=label)
        else:
            render_dashboard(
                base_filtered[base_filtered["call_center"] == label], key=label, label=label,
            )
