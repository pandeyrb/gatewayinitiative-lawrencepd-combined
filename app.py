import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import folium
from folium.plugins import HeatMap, FastMarkerCluster
from streamlit_folium import st_folium
import os
import base64
import json
import html
import csv
import io
import duckdb
from datetime import date
from dotenv import load_dotenv

load_dotenv()

from rag.config import CSV_PATH as RAG_CSV_PATH
from rag.pandas_pipeline import (
    CATEGORY_NOTES,
    _title_case,
    ask_stream,
    category_note,
    describe_filters,
)


# =============================================================
# MODULE-LEVEL CONSTANTS — allocated once, never recreated
# =============================================================

TABLEAU_HTML_CATEGORY = """
<div class='tableauPlaceholder' id='viz1781820161402' style='position: relative'>
  <noscript>
    <a href='#'>
      <img
        alt='Dashboard 1 '
        src='https:&#47;&#47;public.tableau.com&#47;static&#47;images&#47;In&#47;Incidentspercategorytogetherwithpercentageandseriousv_non-serious&#47;Dashboard1&#47;1_rss.png'
        style='border: none'
      />
    </a>
  </noscript>

  <object class='tableauViz' style='display:none;'>
    <param name='host_url'             value='https%3A%2F%2Fpublic.tableau.com%2F' />
    <param name='embed_code_version'   value='3' />
    <param name='site_root'            value='' />
    <param name='name'                 value='Incidentspercategorytogetherwithpercentageandseriousv_non-serious&#47;Dashboard1' />
    <param name='tabs'                 value='no' />
    <param name='toolbar'              value='yes' />
    <param name='static_image'         value='https:&#47;&#47;public.tableau.com&#47;static&#47;images&#47;In&#47;Incidentspercategorytogetherwithpercentageandseriousv_non-serious&#47;Dashboard1&#47;1.png' />
    <param name='animate_transition'   value='yes' />
    <param name='display_static_image' value='yes' />
    <param name='display_spinner'      value='yes' />
    <param name='display_overlay'      value='yes' />
    <param name='display_count'        value='yes' />
    <param name='language'             value='en-US' />
  </object>
</div>

<script type='text/javascript'>
  var divElement = document.getElementById('viz1781820161402');
  var vizElement = divElement.getElementsByTagName('object')[0];

  if (divElement.offsetWidth > 800) {
    vizElement.style.width  = '100%';
    vizElement.style.height = '827px';
  } else if (divElement.offsetWidth > 500) {
    vizElement.style.width  = '100%';
    vizElement.style.height = '827px';
  } else {
    vizElement.style.width  = '100%';
    vizElement.style.height = '1127px';
  }

  var scriptElement = document.createElement('script');
  scriptElement.src = 'https://public.tableau.com/javascripts/api/viz_v1.js';
  vizElement.parentNode.insertBefore(scriptElement, vizElement);
</script>
"""

TABLEAU_HTML_YEAR = """
<div class='tableauPlaceholder' id='viz1781819740999' style='position: relative'>
  <noscript>
    <a href='#'>
      <img
        alt='Dashboard 1 '
        src='https://public.tableau.com/static/images/In/IncidentsPerYear/Dashboard1/1_rss.png'
        style='border: none'
      />
    </a>
  </noscript>

  <object class='tableauViz' style='display:none;'>
    <param name='host_url'             value='https%3A%2F%2Fpublic.tableau.com%2F' />
    <param name='embed_code_version'   value='3' />
    <param name='site_root'            value='' />
    <param name='name'                 value='IncidentsPerYear/Dashboard1' />
    <param name='tabs'                 value='no' />
    <param name='toolbar'              value='yes' />
    <param name='static_image'         value='https://public.tableau.com/static/images/In/IncidentsPerYear/Dashboard1/1.png' />
    <param name='animate_transition'   value='yes' />
    <param name='display_static_image' value='yes' />
    <param name='display_spinner'      value='yes' />
    <param name='display_overlay'      value='yes' />
    <param name='display_count'        value='yes' />
    <param name='language'             value='en-US' />
  </object>
</div>

<script type='text/javascript'>
  var divElement = document.getElementById('viz1781819740999');
  var vizElement = divElement.getElementsByTagName('object')[0];

  if (divElement.offsetWidth > 800) {
    vizElement.style.width  = '100%';
    vizElement.style.height = '827px';
  } else if (divElement.offsetWidth > 500) {
    vizElement.style.width  = '100%';
    vizElement.style.height = '827px';
  } else {
    vizElement.style.width  = '100%';
    vizElement.style.height = '877px';
  }

  var scriptElement = document.createElement('script');
  scriptElement.src = 'https://public.tableau.com/javascripts/api/viz_v1.js';
  vizElement.parentNode.insertBefore(scriptElement, vizElement);
</script>
"""

TABLEAU_HTML_MONTH = """
<div class='tableauPlaceholder' id='viz1781819053747' style='position: relative'>
  <noscript>
    <a href='#'>
      <img
        alt='Dashboard 1 '
        src='https://public.tableau.com/static/images/In/IncidentsPerMonth/Dashboard1/1_rss.png'
        style='border: none'
      />
    </a>
  </noscript>

  <object class='tableauViz' style='display:none;'>
    <param name='host_url'             value='https%3A%2F%2Fpublic.tableau.com%2F' />
    <param name='embed_code_version'   value='3' />
    <param name='site_root'            value='' />
    <param name='name'                 value='IncidentsPerMonth/Dashboard1' />
    <param name='tabs'                 value='no' />
    <param name='toolbar'              value='yes' />
    <param name='static_image'         value='https://public.tableau.com/static/images/In/IncidentsPerMonth/Dashboard1/1.png' />
    <param name='animate_transition'   value='yes' />
    <param name='display_static_image' value='yes' />
    <param name='display_spinner'      value='yes' />
    <param name='display_overlay'      value='yes' />
    <param name='display_count'        value='yes' />
    <param name='language'             value='en-US' />
  </object>
</div>

<script type='text/javascript'>
  var divElement = document.getElementById('viz1781819053747');
  var vizElement = divElement.getElementsByTagName('object')[0];

  if (divElement.offsetWidth > 800) {
    vizElement.style.width  = '100%';
    vizElement.style.height = '827px';
  } else if (divElement.offsetWidth > 500) {
    vizElement.style.width  = '100%';
    vizElement.style.height = '827px';
  } else {
    vizElement.style.width  = '100%';
    vizElement.style.height = '877px';
  }

  var scriptElement = document.createElement('script');
  scriptElement.src = 'https://public.tableau.com/javascripts/api/viz_v1.js';
  vizElement.parentNode.insertBefore(scriptElement, vizElement);
</script>
"""

TABLEAU_VIZ_MAP = {
    "Incidents Per Category": TABLEAU_HTML_CATEGORY,
    "Incidents Per Year": TABLEAU_HTML_YEAR,
    "Incidents Per Month": TABLEAU_HTML_MONTH,
}

MAP_PADDING_CSS = """
    <style>
    .leaflet-bottom.leaflet-right {
    margin-bottom: 10px;
    margin-right: 10px;
    }
    </style>
"""

CUSTOM_CLUSTER_CSS_JS = """
<style>
.marker-cluster-small,
.marker-cluster-medium,
.marker-cluster-large {
    display:flex;
    align-items:center;
    justify-content:center;
    border-radius:50%;
    font-weight:700;
    text-align:center;
    line-height:1;
    border:2px solid rgba(60,60,60,0.7);
    box-shadow:0 0 6px rgba(0,0,0,0.25);
}
/* pale yellow for few incidents */
.marker-cluster-small {
    background-color:#FFF7E1!important;
    color:#222!important;
    width:30px;
    height:30px;
    font-size:13px;
}
/* amber for medium clusters */
.marker-cluster-medium {
    background-color:#FFD166!important;
    color:#222!important;
    width:42px;
    height:42px;
    font-size:15px;
}
/* coral-red for dense clusters */
.marker-cluster-large {
    background-color:#EF476F!important;
    color:#fff!important;
    width:54px;
    height:54px;
    font-size:16px;
}
.marker-cluster div{
    background:none!important;
    border:none!important;
    box-shadow:none!important;
}
</style>

<script>
L.MarkerClusterGroup.prototype.options.iconCreateFunction=function(cluster){
var c=' marker-cluster-',n=cluster.getChildCount();
if(n<50){c+='small';}
else if(n<250){c+='medium';}
else{c+='large';}
return new L.DivIcon({html:'<div><span>'+n+'</span></div>',
    className:'marker-cluster'+c,iconSize:new L.Point(40,40)});
};
</script>
"""

POI_STYLE_MAP = {
    "Restaurant": {"color": "black", "icon": "cutlery"},
    "Liquor Store": {"color": "black", "icon": "shopping-cart"},
    "Bar or Lounge": {"color": "black", "icon": "glass"},
    "Nightclub": {"color": "black", "icon": "music"},
    "Grocery Store w/ Liquor": {"color": "black", "icon": "shopping-cart"},
    "Convenience Store": {"color": "black", "icon": "shopping-cart"},
    "Social Club": {"color": "black", "icon": "star"},
}

SCHOOL_ICON_URL = "https://cdn-icons-png.flaticon.com/512/3135/3135810.png"
WORSHIP_ICON_URL = "https://cdn-icons-png.flaticon.com/512/4258/4258470.png"
NONPROFIT_ICON_URL = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "icons", "nonprofit.png"
)
LAWRENCE_PD_ICON_URL = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "icons", "lawrence_pd.png"
)
LAWRENCE_PD_LOCATION = [42.7081609, -71.1651798]  # 90 Lowell St, Lawrence, MA 01840

POI_TYPES_LIST = [
    "Bar or Lounge",
    "Convenience Store",
    "Grocery Store w/ Liquor",
    "Liquor Store",
    "Nightclub",
    "Restaurant",
    "Social Club",
    "Schools",
    "Places of Worship",
    "Non-Profits",
]

LEGEND_STYLE = """
    position: fixed;
    bottom: 40px;
    left: 40px;
    z-index: 9999;
    background: white;
    padding: 12px 14px;
    border: 1px solid #ccc;
    border-radius: 8px;
    font-size: 13px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.12);
    line-height: 1.6;
"""

POVERTY_LEGEND_HTML = f"""
<div style="{LEGEND_STYLE}">
    <strong style="color: black;">Poverty Estimate (%)</strong><br>
    <span style="color: black;">
        <i style="background:#f7fbff;width:20px;height:10px;display:inline-block;"></i> 0 - 8%<br>
        <i style="background:#deebf7;width:20px;height:10px;display:inline-block;"></i> 8 - 16%<br>
        <i style="background:#c6dbef;width:20px;height:10px;display:inline-block;"></i> 16 - 20%<br>
        <i style="background:#9ecae1;width:20px;height:10px;display:inline-block;"></i> 20 - 28%<br>
        <i style="background:#6baed6;width:20px;height:10px;display:inline-block;"></i> 28 - 37%<br>
        <i style="background:#3182bd;width:20px;height:10px;display:inline-block;"></i> 37%+
    </span>
</div>
"""

UNEMPLOYMENT_LEGEND_HTML = f"""
<div style="{LEGEND_STYLE}">
    <strong style="color: black;">Unemployment Rate (%)</strong><br>
    <span style="color: black;">
        <i style="background:#f7fbff;width:20px;height:10px;display:inline-block;"></i> 2.3%<br>
        <i style="background:#deebf7;width:20px;height:10px;display:inline-block;"></i> 2.4 - 5.2%<br>
        <i style="background:#9ecae1;width:20px;height:10px;display:inline-block;"></i> 5.3 - 8.3%<br>
        <i style="background:#6baed6;width:20px;height:10px;display:inline-block;"></i> 8.4 - 10.4%<br>
        <i style="background:#3182bd;width:20px;height:10px;display:inline-block;"></i> 10.5 - 12.8%<br>
    </span>
</div>
"""

HOUSEHOLD_INCOME_LEGEND_HTML = f"""
<div style="{LEGEND_STYLE}">
    <strong style="color: black;">Median Household Income (USD)</strong><br>
    <span style="color: black;">
        <i style="background:#deebf7;width:20px;height:10px;display:inline-block;"></i> $23k - $33k<br>
        <i style="background:#9ecae1;width:20px;height:10px;display:inline-block;"></i> $33k - $41k<br>
        <i style="background:#6baed6;width:20px;height:10px;display:inline-block;"></i> $41k - $61k<br>
        <i style="background:#3182bd;width:20px;height:10px;display:inline-block;"></i> $61k - $76k<br>
        <i style="background:#08519c;width:20px;height:10px;display:inline-block;"></i> $76k - $88k<br>
    </span>
</div>
"""

MEDIAN_AGE_LEGEND_HTML = f"""
<div style="{LEGEND_STYLE}">
    <strong style="color: black;">Median Age (years)</strong><br>
    <span style="color: black;">
        <i style="background:#f7fbff;width:20px;height:10px;display:inline-block;"></i> 28 - 32<br>
        <i style="background:#deebf7;width:20px;height:10px;display:inline-block;"></i> 32 - 36<br>
        <i style="background:#9ecae1;width:20px;height:10px;display:inline-block;"></i> 36 - 41<br>
        <i style="background:#6baed6;width:20px;height:10px;display:inline-block;"></i> 41 - 45<br>
        <i style="background:#3182bd;width:20px;height:10px;display:inline-block;"></i> 45 - 50<br>
        <i style="background:#08519c;width:20px;height:10px;display:inline-block;"></i> 50 - 54<br>
    </span>
</div>
"""


# =============================================================
# CACHED DATA LOADING FUNCTIONS
# =============================================================

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


@st.cache_data
def load_lawrence_boundary():
    file_path = os.path.join(SCRIPT_DIR, "boundaries", "lawrence_boundary.geojson")
    with open(file_path, "r") as f:
        return json.load(f)


@st.cache_data
def load_data():
    file_path = os.path.join(SCRIPT_DIR, "checkpoint16_no_charges.csv")
    df = pd.read_csv(file_path)
    data = df[["latitude", "longitude", "category", "crime_severity", "Date"]].dropna()
    # Ensure lat/lon are numeric (once, at load time — eliminates per-row lambda checks later)
    data["latitude"] = pd.to_numeric(data["latitude"], errors="coerce")
    data["longitude"] = pd.to_numeric(data["longitude"], errors="coerce")
    data = data.dropna(subset=["latitude", "longitude"])
    data["Date"] = pd.to_datetime(data["Date"])
    data["year"] = data["Date"].dt.year
    return data


@st.cache_data
def load_charge_data():
    csv_path = os.path.join(SCRIPT_DIR, "unique_charges_standardized.csv")
    return pd.read_csv(csv_path)


@st.cache_data
def load_liquor_data():
    csv_path = os.path.join(SCRIPT_DIR, "liquor_retail_geocoded.csv")
    return pd.read_csv(csv_path).dropna(subset=["latitude", "longitude"])


@st.cache_data
def load_school_data():
    csv_path = os.path.join(SCRIPT_DIR, "school_geocoded.csv")
    return pd.read_csv(csv_path).dropna(subset=["latitude", "longitude"])


@st.cache_data
def load_worship_data():
    csv_path = os.path.join(SCRIPT_DIR, "places_of_worship_geocoded.csv")
    return pd.read_csv(csv_path).dropna(subset=["latitude", "longitude"])


@st.cache_data
def load_nonprofit_data():
    csv_path = os.path.join(SCRIPT_DIR, "nonprofits_geocoded.csv")
    return pd.read_csv(csv_path).dropna(subset=["latitude", "longitude"])


# The legend is raw HTML, so the browser can't load the icon from a server path
@st.cache_data
def load_nonprofit_icon_data_uri():
    with open(NONPROFIT_ICON_URL, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")


# Pre-load all GeoJSON boundary files (small files, ~64 KB each)
@st.cache_data
def load_boundary(filename):
    filepath = os.path.join(SCRIPT_DIR, "boundaries", filename)
    with open(filepath, "r") as f:
        return json.load(f)


# =============================================================
# DUCKDB CONNECTION
# =============================================================


@st.cache_resource
def get_db_connection():
    """Return a read-only DuckDB connection, or None if .duckdb file missing."""
    db_path = os.path.join(SCRIPT_DIR, "incidents.duckdb")
    if not os.path.exists(db_path):
        return None
    return duckdb.connect(db_path, read_only=True)


def _use_duckdb():
    """Check whether DuckDB is available for this session."""
    return get_db_connection() is not None


# =============================================================
# CACHED COMPUTATION FUNCTIONS — DuckDB with pandas fallback
# =============================================================


def _build_where_clause(selected_years, selected_incidents, serious_crime_filter):
    """Build a SQL WHERE clause from the sidebar filter values."""
    clauses = ["latitude IS NOT NULL", "longitude IS NOT NULL"]

    if selected_years:
        year_list = ",".join(str(int(y)) for y in selected_years)
        clauses.append(f"year IN ({year_list})")

    if "All" not in selected_incidents and selected_incidents:
        cats = ",".join(
            f"'{c.replace(chr(39), chr(39) + chr(39))}'" for c in selected_incidents
        )
        clauses.append(f"category IN ({cats})")

    if serious_crime_filter == "Serious Only":
        clauses.append("crime_severity = 'Serious'")
    elif serious_crime_filter == "Non-Serious Only":
        clauses.append("crime_severity = 'Not-Serious'")

    return " AND ".join(clauses)


# --- Incident types ---


@st.cache_data
def get_incident_types_duckdb():
    """Get distinct categories via SQL."""
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT DISTINCT category FROM incidents WHERE category IS NOT NULL ORDER BY category"
    ).fetchall()
    return ["All"] + [r[0] for r in rows]


@st.cache_data
def get_incident_types_pandas(_data_categories):
    """Fallback: compute sorted incident types from pandas column."""
    return ["All"] + sorted(_data_categories)


# --- Unique years ---


@st.cache_data
def get_unique_years_duckdb():
    conn = get_db_connection()
    rows = conn.execute("SELECT DISTINCT year FROM incidents ORDER BY year").fetchall()
    return [int(r[0]) for r in rows]


# --- Filter data ---


@st.cache_data
def filter_data_duckdb(selected_years, selected_incidents, serious_crime_filter):
    """Run an indexed SQL query and return a pandas DataFrame."""
    conn = get_db_connection()
    where = _build_where_clause(
        selected_years, selected_incidents, serious_crime_filter
    )
    query = f"""
        SELECT latitude, longitude, category, crime_severity, Date, year
        FROM incidents
        WHERE {where}
    """
    df = conn.execute(query).df()
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def filter_data_pandas(data, selected_years, selected_incidents, serious_crime_filter):
    """Fallback: filter with pandas boolean indexing."""
    if "All" in selected_incidents:
        filtered = data[data["year"].isin(selected_years)]
    else:
        filtered = data[
            (data["category"].isin(selected_incidents))
            & (data["year"].isin(selected_years))
        ]
    if serious_crime_filter == "Serious Only":
        filtered = filtered[filtered["crime_severity"] == "Serious"]
    elif serious_crime_filter == "Non-Serious Only":
        filtered = filtered[filtered["crime_severity"] == "Not-Serious"]
    return filtered


# --- KPI summary helpers ---
# The KPI row only shows numbers actually derived from the filtered results —
# filter selections themselves are rendered separately as a plain-language caption.


def _format_filter_caption(selected_years, selected_incidents, serious_crime_filter):
    """Plain-language summary of the current filter state, e.g.
    'Showing 2022-2024 - all categories - all severities'."""
    years_sorted = sorted(int(y) for y in selected_years)
    if not years_sorted:
        year_part = "no years selected"
    elif len(years_sorted) == 1:
        year_part = str(years_sorted[0])
    elif years_sorted == list(range(years_sorted[0], years_sorted[-1] + 1)):
        year_part = f"{years_sorted[0]}-{years_sorted[-1]}"
    else:
        year_part = ", ".join(str(y) for y in years_sorted)

    if "All" in selected_incidents:
        cat_part = "all categories"
    elif len(selected_incidents) <= 2:
        cat_part = " & ".join(selected_incidents).lower()
    else:
        cat_part = f"{len(selected_incidents)} categories selected"

    severity_map = {
        "All": "all severities",
        "Serious Only": "serious only",
        "Non-Serious Only": "non-serious only",
    }
    severity_part = severity_map.get(serious_crime_filter, serious_crime_filter.lower())

    return f"Showing {year_part} · {cat_part} · {severity_part}"


def _calendar_days_in_years(selected_years):
    """Full calendar day-count for the selected years, capping the current
    year at today (since it isn't over yet)."""
    today = date.today()
    total_days = 0
    for y in (int(y) for y in selected_years):
        if y < today.year:
            total_days += (date(y + 1, 1, 1) - date(y, 1, 1)).days
        elif y == today.year:
            total_days += (today - date(y, 1, 1)).days + 1
    return total_days


def _compute_kpi_stats(
    filtered_data, selected_years, selected_incidents, serious_crime_filter
):
    """Derive KPI tile values from the already-filtered incident data.

    Only includes numbers that are genuine outputs of the query — not a
    restatement of a filter the user just picked. The 'conditional' stat
    picks the first non-circular option from: most common category (only
    meaningful when all categories are included), busiest year (only when
    multiple years are selected), serious-incident share (only when the
    severity filter isn't already narrowed).
    """
    n_incidents = len(filtered_data)
    stats = {"n_incidents": n_incidents, "daily_avg": None, "conditional": None}

    if n_incidents == 0 or not selected_years:
        return stats

    total_days = _calendar_days_in_years(selected_years)
    if total_days > 0:
        avg = n_incidents / total_days
        stats["daily_avg"] = f"{avg:.1f}" if avg < 10 else f"{avg:.0f}"

    if "All" in selected_incidents:
        top_category = filtered_data["category"].value_counts().idxmax()
        stats["conditional"] = ("Most Common", top_category)
    elif len(selected_years) >= 2:
        busiest_year = int(filtered_data["year"].value_counts().idxmax())
        stats["conditional"] = ("Busiest Year", str(busiest_year))
    elif serious_crime_filter == "All":
        pct = (filtered_data["crime_severity"] == "Serious").mean() * 100
        stats["conditional"] = ("Serious Incidents", f"{pct:.0f}%")

    return stats


# --- Choropleth helper (unchanged, always from GeoJSON) ---


@st.cache_data
def build_choropleth_df(geojson_data, value_key="Estimate"):
    """Cache GeoJSON → DataFrame conversion for choropleth layers."""
    return pd.DataFrame(
        [
            {
                "tract": feature["properties"].get("tract"),
                value_key: feature["properties"].get(value_key),
            }
            for feature in geojson_data.get("features", [])
            if feature.get("properties")
            and feature["properties"].get("tract")
            and feature["properties"].get(value_key) is not None
        ]
    )


# --- "Ask the Data" tab helpers ---

# One series per chart, so one colour: the app's blue (theme primaryColor).
# Values and labels use the text colours, never the bar colour.
_CHART_COLOR = "#0079c1"
_CHART_FILL = "rgba(0,121,193,0.10)"  # area wash under the monthly line
_CHART_SURFACE = "#f7f9fb"  # theme backgroundColor: ring around the line's end dot
_TEXT = "#1a1a2e"  # theme textColor
_TEXT_MUTED = "#5f6b7a"
_GRID = "rgba(26,26,46,0.08)"  # hairline, recessive
_PLOTLY_CONFIG = {"displayModeBar": False}
_BAR_PX = 22  # bar thickness: thin marks, the rest of each row is air

_STREETS_NOTE = (
    "Counts show where police logged activity, including patrols, building checks "
    "and traffic stops. They are not a measure of crime on that street."
)
_TYPES_NOTE = (
    "Labels are the department's own incident codes, with the category the "
    "dataset gives each one."
)


def _ask_layout(height: int, **margin) -> dict:
    """Shared Plotly layout: transparent background, no chrome, theme text colour."""
    return dict(
        height=height,
        margin={**dict(l=0, r=10, t=8, b=0), **margin},
        xaxis_title=None,
        yaxis_title=None,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        showlegend=False,
        font=dict(color=_TEXT, size=12),
        hoverlabel=dict(bgcolor="white", font_size=12),
    )


def _share(n: int, total: int) -> str:
    if not total:
        return ""
    if 0 < n / total < 0.005:
        return "<1%"
    return f"{n / total:.0%}"


def _ask_hbar(labels: list, counts: list, unit: str, total: int, two_line: bool = False):
    """Ranked horizontal bars, largest at the top, the count at each bar's tip."""
    row = 46 if two_line else 36
    labels, counts = labels[::-1], counts[::-1]  # Plotly draws bottom-up
    fig = go.Figure(
        go.Bar(
            x=counts,
            y=labels,
            orientation="h",
            marker=dict(color=_CHART_COLOR, cornerradius=4),
            text=[f"{c:,}" for c in counts],
            textposition="outside",
            textfont=dict(color=_TEXT, size=12),
            cliponaxis=False,
            customdata=[_share(c, total) for c in counts],
            hovertemplate=(
                f"<b>%{{y}}</b><br>%{{x:,}} {unit} (%{{customdata}} of all matching)"
                "<extra></extra>"
            ),
        )
    )
    fig.update_xaxes(visible=False, range=[0, max(counts) * 1.15])
    fig.update_yaxes(showgrid=False, ticks="", automargin=True)
    fig.update_layout(**_ask_layout(len(labels) * row + 8), bargap=1 - _BAR_PX / row)
    st.plotly_chart(fig, use_container_width=True, config=_PLOTLY_CONFIG)


def _ask_columns(labels: list, counts: list, unit: str, approx_width_px: int):
    """Columns for years, each labelled on its cap (so no y-axis is needed)."""
    band = approx_width_px / max(len(labels), 1)
    bargap = min(0.85, max(0.3, 1 - 24 / band))
    fig = go.Figure(
        go.Bar(
            x=[str(x) for x in labels],
            y=counts,
            marker=dict(color=_CHART_COLOR, cornerradius=4),
            text=[f"{c:,}" for c in counts],
            textposition="outside",
            textfont=dict(color=_TEXT, size=12),
            cliponaxis=False,
            hovertemplate=f"<b>%{{x}}</b><br>%{{y:,}} {unit}<extra></extra>",
        )
    )
    fig.update_xaxes(showgrid=False, ticks="", type="category")
    fig.update_yaxes(visible=False, range=[0, max(counts) * 1.18])
    fig.update_layout(**_ask_layout(260, t=16), bargap=bargap)
    st.plotly_chart(fig, use_container_width=True, config=_PLOTLY_CONFIG)


def _ask_line(periods: list, counts: list, unit: str):
    """Monthly line with a light wash, the latest value labelled at its end."""
    x = pd.to_datetime(pd.Series(periods)).tolist()
    fig = go.Figure(
        go.Scatter(
            x=x,
            y=counts,
            mode="lines",
            line=dict(color=_CHART_COLOR, width=2),
            fill="tozeroy",
            fillcolor=_CHART_FILL,
            hovertemplate=f"<b>%{{x|%b %Y}}</b><br>%{{y:,}} {unit}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=[x[-1]],
            y=[counts[-1]],
            mode="markers+text",
            marker=dict(size=8, color=_CHART_COLOR, line=dict(color=_CHART_SURFACE, width=2)),
            text=[f"{counts[-1]:,}"],
            textposition="middle right",
            textfont=dict(color=_TEXT, size=12),
            cliponaxis=False,
            hoverinfo="skip",
        )
    )
    fig.update_xaxes(showgrid=False, ticks="", tickformat="%b %Y")
    fig.update_yaxes(
        showgrid=True, gridcolor=_GRID, gridwidth=1, zeroline=False,
        tickformat=",", rangemode="tozero",
    )
    fig.update_layout(**_ask_layout(260, r=60), hovermode="x")
    st.plotly_chart(fig, use_container_width=True, config=_PLOTLY_CONFIG)


def _ask_charts(metadata: dict) -> list:
    """The breakdowns worth drawing for this answer. A chart with one bar is
    left out: the count in the box already says it."""
    ctx = metadata.get("data_summary") or {}
    if not ctx or ctx.get("empty"):
        return []
    unit = "incidents" if ctx.get("count_unit") == "incident" else "log entries"
    filters = {**(metadata.get("filters") or {}), "group_by": None}
    scope = describe_filters(filters)
    if scope.startswith("None"):
        scope = "All records, 2018–2024"
    subtitle = f"{scope} · counted as {unit}"
    type_categories = ctx.get("type_categories", {})

    charts = []

    def add(key, title, kind, rows, labels, csv_labels=None, note=None):
        if len(rows) >= 2:
            charts.append(dict(
                key=key, title=title, kind=kind, subtitle=subtitle, note=note,
                labels=labels, counts=[int(n) for _, n in rows],
                csv_labels=[str(lab) for lab in (csv_labels or labels)],
            ))

    years = ctx.get("by_year", [])
    add("year", f"{unit.capitalize()} by year", "columns", years, [y for y, _ in years])
    months = ctx.get("monthly", [])
    add("month", f"{unit.capitalize()} by month", "line", months, [m for m, _ in months])

    # Incident types: the department's code, with the category the data gives it
    # (on a second line, or once in the note when they all share one category)
    types = ctx.get("top_types", [])
    codes = [str(t).upper() for t, _ in types]
    raw_cats = [str(type_categories.get(t, "")).lower() for t, _ in types]
    type_cats = [_title_case(c) for c in raw_cats]
    # Categories whose name hides what they hold (e.g. alarms filed under fire)
    type_notes = " ".join(category_note(c) for c in dict.fromkeys(raw_cats) if c in CATEGORY_NOTES)
    if len(set(type_cats)) > 1:
        add(
            "type", "Top incident types", "hbar_types", types,
            [
                f"{code}<br><span style='font-size:11px;color:{_TEXT_MUTED}'>"
                f"{html.escape(cat)}</span>"
                for code, cat in zip(codes, type_cats)
            ],
            csv_labels=codes, note=f"{_TYPES_NOTE} {type_notes}".strip(),
        )
    else:
        single = (
            "Labels are the department's own incident codes. All of them are in "
            f'the category "{type_cats[0]}".' if type_cats and type_cats[0] else ""
        )
        add(
            "type", "Top incident types", "hbar", types, codes,
            note=f"{single} {type_notes}".strip() or None,
        )

    cats = ctx.get("by_category", [])
    cat_notes = " ".join(category_note(c) for c, _ in cats if str(c).lower() in CATEGORY_NOTES)
    add(
        "category", "Top categories", "hbar", cats, [_title_case(c) for c, _ in cats],
        note=cat_notes or None,
    )
    streets = ctx.get("top_locations", [])
    add(
        "location", "Top streets", "hbar", streets,
        [str(s).title() for s, _ in streets], note=_STREETS_NOTE,
    )
    return charts


def _draw_ask_chart(chart: dict, metadata: dict, approx_width_px: int) -> None:
    ctx = metadata.get("data_summary") or {}
    unit = "incidents" if ctx.get("count_unit") == "incident" else "log entries"
    st.markdown(
        f'<div style="font-weight:600">{html.escape(chart["title"])}</div>'
        f'<div style="font-size:0.85rem;color:{_TEXT_MUTED}">'
        f'{html.escape(chart["subtitle"])}</div>',
        unsafe_allow_html=True,
    )
    if chart["kind"] == "columns":
        _ask_columns(chart["labels"], chart["counts"], unit, approx_width_px)
    elif chart["kind"] == "line":
        _ask_line(chart["labels"], chart["counts"], unit)
    else:
        _ask_hbar(
            chart["labels"], chart["counts"], unit, int(ctx.get("total", 0)),
            two_line=chart["kind"] == "hbar_types",
        )
    if chart.get("note"):
        st.caption(chart["note"])


def _ask_counts_csv(query: str, metadata: dict, charts: list) -> str:
    """Counts only (no records, no addresses): the steps and every breakdown."""
    ctx = metadata.get("data_summary") or {}
    unit = "incidents" if ctx.get("count_unit") == "incident" else "log entries"
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(["table", "label", "count", "unit"])
    out.writerow(["question", query, "", ""])
    for step in (metadata.get("count_steps") or {}).get("steps", []):
        out.writerow(["how it was counted", step["label"], step["count"], step["unit"]])
    for chart in charts:
        for label, n in zip(chart["csv_labels"], chart["counts"]):
            out.writerow([chart["title"], label, n, unit])
    return buf.getvalue()


def _render_ask_charts(query: str, metadata: dict) -> None:
    """The chart that answers the question first (from the AI's group_by), then
    the other breakdowns, collapsed, then a download of all the counts."""
    charts = _ask_charts(metadata)
    if not charts:
        if (metadata.get("data_summary") or {}).get("empty"):
            st.info("No records matched the filters for this question.")
        return
    group_by = (metadata.get("filters") or {}).get("group_by")
    lead = next((c for c in charts if c["key"] == group_by), None)
    rest = [c for c in charts if c is not lead]
    if lead:
        left, _ = st.columns([2, 1])
        with left:
            _draw_ask_chart(lead, metadata, approx_width_px=820)
    if rest:
        with st.expander("More breakdowns" if lead else "Breakdowns", expanded=False):
            cols = st.columns(2, gap="large")
            for i, chart in enumerate(rest):
                with cols[i % 2]:
                    _draw_ask_chart(chart, metadata, approx_width_px=600)
    st.download_button(
        "Download these counts (CSV)",
        data=_ask_counts_csv(query, metadata, charts),
        file_name="ask-the-data-counts.csv",
        mime="text/csv",
        on_click="ignore",
        type="tertiary",
        icon=":material/download:",
    )


def _steps_html(count_steps: dict) -> str:
    """'How it was counted': the count after each filter, the filters the AI
    chose marked, ending on the total the box shows."""
    steps = count_steps.get("steps", [])
    if not steps:
        return ""
    n_filters = sum(1 for s in steps if s.get("is_filter"))
    if n_filters == 0:
        who = "The AI chose no filters."
    elif n_filters == 1:
        who = "Step 2 is the filter the AI chose."
    else:
        who = f"Steps 2–{n_filters + 1} are the filters the AI chose."
    cells = []
    for i, step in enumerate(steps, 1):
        bold = "font-weight:600;" if i == len(steps) else ""
        cells += [
            f'<div style="color:{_TEXT_MUTED}">{i}.</div>',
            f'<div style="{bold}">{html.escape(step["label"])}</div>',
            f'<div style="text-align:right;font-variant-numeric:tabular-nums;{bold}">'
            f'{step["count"]:,} {html.escape(step["unit"])}</div>',
        ]
    split = count_steps.get("split_by")
    return (
        '<div style="margin-top:0.6rem"><strong>How it was counted</strong> '
        f'<span style="font-size:0.85rem;color:{_TEXT_MUTED}">· {who} '
        "Not what you meant? Rephrase the question.</span></div>"
        '<div style="display:grid;grid-template-columns:auto auto auto;'
        'justify-content:start;column-gap:1.25rem;row-gap:0.05rem;margin-top:0.2rem">'
        + "".join(cells)
        + "</div>"
        + (
            f'<div style="font-size:0.9rem;color:{_TEXT_MUTED}">Then split by {split}.</div>'
            if split
            else ""
        )
    )


def _render_ask_evidence(metadata: dict) -> None:
    """One compact box under the answer: the count (the same number the code
    prints first), how it was counted step by step, and ways to check it."""
    rows = int(metadata.get("record_count", 0))
    incidents = int(metadata.get("incident_count", rows))
    if metadata.get("count_unit") == "incident":
        count = f"{incidents:,} incident{'' if incidents == 1 else 's'}"
        detail = (
            f"{rows:,} log entries: one incident can have several, one per person arrested"
            if rows != incidents
            else ""
        )
    else:
        count = f"{rows:,} log entr{'y' if rows == 1 else 'ies'}"
        detail = f"across {incidents:,} incidents" if rows != incidents else ""

    parts = [
        '<div style="font-size:1.1rem"><strong>'
        f"{count}</strong> · counted by code, not by the AI</div>"
    ]
    if detail:
        parts.append(f'<div style="font-size:0.85rem;color:{_TEXT_MUTED}">{detail}</div>')
    for sentence in metadata.get("flag_sentences", []):
        parts.append(f'<div style="margin-top:0.3rem">{html.escape(sentence)}</div>')
    parts.append(_steps_html(metadata.get("count_steps") or {}))

    with st.container(border=True):
        st.markdown("".join(parts), unsafe_allow_html=True)
        with st.expander("Check it yourself", expanded=False):
            excel_tab, python_tab = st.tabs(["In Excel", "In Python"])
            with excel_tab:
                st.markdown(
                    "\n".join(
                        f"{i}. {s}"
                        for i, s in enumerate(metadata.get("spreadsheet_steps", []), 1)
                    )
                )
            with python_tab:
                st.caption(
                    "The exact pandas code behind the count. It reads the public copy "
                    "of the data and runs as-is with Python 3.9+ and pandas."
                )
                st.code(metadata.get("pandas_code", ""), language="python")


def _render_ask_result(query: str, metadata: dict, answer=None, answer_stream=None):
    """Draw one answer: the question, the answer (streamed when fresh), the
    evidence box and the charts. Used for both fresh and cached answers."""
    for w in metadata.get("filter_warnings", []):
        st.warning(w)
    st.markdown(f"**Q: {query}**")
    if answer_stream is not None:
        answer = st.write_stream(answer_stream)
    else:
        st.markdown(answer)

    _render_ask_evidence(metadata)
    _render_ask_charts(query, metadata)
    return answer


ASK_SUGGESTED = [
    "What were the most common incidents in 2023?",
    "Which streets had the most incidents in 2022?",
    "How did serious crimes change from 2018 to 2024?",
    "How many domestic disputes led to arrests by year?",
    "How many separate incidents involved a warrant in 2023?",
    "Did incident counts change after 2020?",
    "Where do most drug violations happen?",
    "How many medical and welfare calls were there per year?",
    "What were the top 3 incident types in 2024?",
]


def _ask_use_suggestion(question: str) -> None:
    """Suggestion callback: put the question in the input and ask it. (A callback,
    because the input widget is already drawn by the time the buttons are.)"""
    st.session_state["ask_query_input"] = question
    st.session_state["ask_run_suggestion"] = True


def _render_ask_suggestions(label: str) -> None:
    st.markdown(
        f'<div style="font-size:0.9rem;color:{_TEXT_MUTED};margin-top:0.5rem">{label}</div>',
        unsafe_allow_html=True,
    )
    with st.container(horizontal=True, gap="small", key="ask_chips"):
        for i, q in enumerate(ASK_SUGGESTED):
            st.button(q, key=f"ask_sug_{i}", on_click=_ask_use_suggestion, args=(q,))


# =============================================================
# APP LAYOUT
# =============================================================

st.set_page_config(page_title="Lawrence Police Incidents Dashboard", layout="wide")

# ----- Global custom CSS -----
st.markdown(
    """
<style>
/* ---- Typography & spacing ---- */
h1 { font-size: 2rem !important; font-weight: 700 !important; letter-spacing: -0.02em; }
h2 { font-size: 1.45rem !important; font-weight: 600 !important; }
h3 { font-size: 1.15rem !important; font-weight: 600 !important; }

/* Tighten default Streamlit padding */
.block-container { padding-top: 2rem !important; padding-bottom: 1rem !important; }

/* ---- Tab-style navigation ----
   st.segmented_control() is used instead of st.tabs() (see the Python
   comment above its call site for why), restyled here to read as
   underlined tabs rather than a floating button group. */
div[data-testid="stButtonGroup"] {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 0 !important;
}
div[data-baseweb="button-group"] {
    background: transparent !important;
    border: none !important;
    border-radius: 0 !important;
    box-shadow: none !important;
    border-bottom: 1px solid #e0e4e8 !important;
    gap: 0.5rem !important;
}
button[data-testid^="stBaseButton-segmented_control"] {
    background: transparent !important;
    border: none !important;
    border-bottom: 2px solid transparent !important;
    border-radius: 0 !important;
    box-shadow: none !important;
    padding: 0.6rem 1.2rem !important;
    color: #555 !important;
    transition: color 0.15s ease, border-color 0.15s ease;
}
button[data-testid^="stBaseButton-segmented_control"] p {
    margin: 0 !important;
    font-size: 1rem !important;
    font-weight: 600 !important;
}
button[data-testid^="stBaseButton-segmented_control"]:hover {
    background: transparent !important;
    color: #0079c1 !important;
}
button[data-testid="stBaseButton-segmented_controlActive"] {
    color: #0079c1 !important;
    border-bottom: 2px solid #0079c1 !important;
}

/* ---- Metric / KPI card ---- */
.kpi-row {
    display: flex; gap: 1rem; margin-bottom: 1.2rem; flex-wrap: wrap;
}
.kpi-card {
    flex: 1 1 160px;
    background: white;
    border: 1px solid #e0e4e8;
    border-radius: 10px;
    padding: 1rem 1.25rem;
    box-shadow: 0 1px 4px rgba(0,0,0,0.06);
    min-width: 140px;
}
.kpi-card .kpi-value {
    font-size: 1.6rem; font-weight: 700; color: #0079c1; line-height: 1.2;
}
.kpi-card .kpi-label {
    font-size: 0.78rem; color: #666; text-transform: uppercase; letter-spacing: 0.04em;
    margin-top: 0.15rem;
}

/* ---- Lightweight inline stat line (boxless alternative to .kpi-row) ---- */
.kpi-inline-row {
    display: flex; gap: 1.5rem; flex-wrap: wrap;
    margin-bottom: 1rem;
    padding-bottom: 0.75rem;
    border-bottom: 1px solid #e0e4e8;
}
.kpi-inline-item {
    font-size: 0.92rem; color: #444;
    white-space: nowrap;
}
.kpi-inline-item .kpi-inline-value {
    font-weight: 700; color: #0079c1; margin-right: 0.35rem;
}

/* ---- Sidebar multiselect tags — don't truncate long category names ----
   The Year(s) field already grows to fit multiple tags stacked as
   separate rows, but that's a different mechanism (more 28px-tall pills
   wrapping) than one long label needing to wrap internally. To let a
   single tag show 2+ lines, the pill itself needs height:auto instead of
   its default fixed 28px — otherwise wrapped text just overflows past a
   box that doesn't resize to match. */
section[data-testid="stSidebar"] span[data-baseweb="tag"] {
    height: auto !important;
    min-height: 28px !important;
    padding-top: 4px !important;
    padding-bottom: 4px !important;
}
section[data-testid="stSidebar"] span[data-baseweb="tag"] span[title] {
    max-width: 210px !important;
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
}

/* ---- Info card used on About tab ---- */
.info-card {
    border-top: 2px solid #d8dce1;
    padding: 0.85rem 0 0 0;
}
.info-card h4 {
    margin: 0 0 0.4rem 0;
    font-size: 0.85rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: #333;
}
.info-card p, .info-card li {
    font-size: 0.92rem; line-height: 1.55; color: #444;
}

/* ---- Footer ---- */
.app-footer {
    margin-top: 3rem;
    padding: 1.25rem 0;
    border-top: 1px solid #e0e4e8;
    text-align: center;
    font-size: 0.8rem;
    color: #888;
}
.app-footer a { color: #0079c1; text-decoration: none; }
.app-footer a:hover { text-decoration: underline; }

/* ---- Sidebar polish ---- */
section[data-testid="stSidebar"] {
    background-color: #f8fafb !important;
}
section[data-testid="stSidebar"] .stMarkdown h2 {
    font-size: 1.05rem !important; font-weight: 700 !important;
    border-bottom: 2px solid #0079c1; padding-bottom: 0.4rem; margin-bottom: 0.8rem;
}

/* ---- Expander styling ---- */
details summary {
    font-weight: 600 !important; font-size: 0.9rem !important;
}
</style>
""",
    unsafe_allow_html=True,
)

st.title("Lawrence Police Incidents Dashboard")
st.caption(
    "Exploring public safety patterns in Lawrence, MA  |  Data: 2018 -- 2024  |  "
    "The records shown here are police dispatch events: calls for service from the "
    "public plus officer-initiated activity such as patrols, surveillance checks, "
    "and traffic stops."
)

# Tab-style navigation. st.tabs() has no way to report which tab is
# selected back to Python — every st.tabs() block runs on every rerun
# regardless of which tab is visually active, which was leaking sidebar
# widgets from inactive tabs into view. st.segmented_control() returns the
# actual selection, so only the matching branch below runs at all.
#
# The widget is bound to session_state via `key` rather than re-passing a
# session_state-derived `default` every rerun — doing the latter fights
# Streamlit's own widget-state tracking and made the control stick on the
# previously selected tab instead of switching.
if "nav_tab" not in st.session_state:
    st.session_state["nav_tab"] = "Explore the Map"
if "last_active_tab" not in st.session_state:
    st.session_state["last_active_tab"] = "Explore the Map"

selection = st.segmented_control(
    "Navigation",
    ["Explore the Map", "Ask the Data", "Data Trends", "About"],
    key="nav_tab",
    label_visibility="collapsed",
)
if selection is None:
    # Single-select segmented_control deselects on a second click of the
    # active pill — fall back to the last known tab instead of a blank page.
    active_tab = st.session_state["last_active_tab"]
else:
    active_tab = selection
    st.session_state["last_active_tab"] = selection

# =============================================================
# TAB 1 — ABOUT THE PROJECT
# =============================================================
if active_tab == "About":
    # Hero section — plain text, not boxed: this is flowing prose, not a
    # set of parallel/scannable items, so it doesn't need card chrome. The
    # three feature items below use a plain top-divider style rather than
    # boxed cards, since card chrome (shadow, rounded corners, accent bar)
    # read to users as clickable buttons even though they aren't.
    st.subheader("About This Dashboard")
    st.markdown(
        """
The Lawrence Police Dashboard transforms publicly available daily police log data
from the Lawrence Police Department into interactive visualizations. It highlights
**when, where, and what kinds** of incidents occur, equipping residents,
community organizations, and policymakers to understand public safety patterns and
make informed decisions.

By integrating socioeconomic and demographic context layers, we provide a deeper
understanding of the influences on public safety, helping the community work
together toward safer neighborhoods.
"""
    )

    # Three-column feature highlights
    col_a, col_b, col_c = st.columns(3)
    with col_a:
        st.markdown(
            """
<div class="info-card">
<h4>Temporal Trends</h4>
<p>Incident counts by year and month reveal seasonal patterns, long-term trends,
and the impact of policy changes.</p>
</div>""",
            unsafe_allow_html=True,
        )
    with col_b:
        st.markdown(
            """
<div class="info-card">
<h4>Explore the Map</h4>
<p>Interactive maps with heatmaps and points of interest
show <em>where</em> incidents concentrate.</p>
</div>""",
            unsafe_allow_html=True,
        )
    with col_c:
        st.markdown(
            """
<div class="info-card">
<h4>Context Layers</h4>
<p>Overlay poverty, unemployment, income, and median age data at the
census-tract level for equity-informed analysis.</p>
</div>""",
            unsafe_allow_html=True,
        )

    # Data Sources
    st.markdown("---")
    st.subheader("Data Sources")
    st.markdown("""
| Source | Description |
|--------|-------------|
| [Lawrence PD Daily Logs](https://www.lawpd.com/DocumentCenter/Index/237) | Incident-level entries with timestamps and locations (2018 -- 2024) |
| [U.S. Census ACS](https://data.census.gov) | Neighborhood socioeconomic indicators at census-tract scale |
| [MA ABCC Licenses](https://www.mass.gov/info-details/abcc-active-licenses) | Points of interest -- bars, liquor stores, restaurants, etc. |
""")

    # Collapsible: Incident Categories
    with st.expander("Incident Categories (14 groups)", expanded=False):
        st.markdown("""
| Category | Examples |
|----------|----------|
| Motor Vehicle Incidents | Traffic stops, crashes, towing, road hazards, lockouts |
| Preventive Policing | Extra patrols, building checks, park-and-walks |
| Public Disturbances | Noise, trespassing, neighbor disputes, fireworks |
| Fire and Arson | Fire calls, alarms, arson |
| Domestic Disputes | Domestic incidents, restraining orders, keep-the-peace |
| Suspicious Activity | Suspicious person/vehicle, gang intel, harassing calls |
| Law Enforcement Ops | Investigations, warrants, transports, mutual aid |
| Medical/Welfare | Welfare checks, ambulance assists, missing persons |
| Property Crimes | Burglary, theft, vandalism, stolen/recovered property |
| Financial Crimes | Counterfeit, identity theft, fraud, forgery |
| Violent/Weapons Offenses | Assaults, threats, shots fired, robberies, homicide |
| Drug and Substance Use | Drug investigations, overdoses, seizures |
| Court/Admin Procedures | Court service, warrants, Sections 12/35, training |
| Other | Wires down, animals, 911 hang-ups, civil items |
""")

    # Collapsible: What are "Serious Crimes"?
    with st.expander("What are Serious Crimes?", expanded=False):
        st.markdown("""
Serious crimes highlight higher-harm and higher-risk events:

- **Violent offenses** -- assaults with weapons, robberies, shootings, home invasions
- **Sex offenses** and child/elder harm
- **Major property crimes** -- burglary, significant theft, arson
- **Kidnapping** and domestic incidents with protective-order violations
- **Drug emergencies** and enforcement actions
- **Critical incidents** -- vehicle pursuits, fatalities
""")

    # How to use Data Trends
    with st.expander("How to Use the Data Trends Tab", expanded=False):
        st.markdown("""
1. Open **Data Trends**, then pick a view from the sidebar.
2. Use the Tableau filters (Category, Crime Severity) on the right side of the viz.
3. Hover for exact values, click legend items to highlight, use the toolbar to download.

**Available views:**

| View | What It Shows |
|------|--------------|
| Incidents Per Category | Bar chart + pie charts by category and severity |
| Incidents Per Year | Line chart of annual totals (spot multi-year trends) |
| Incidents Per Month | Line chart across all years (spot seasonality) |
""")

    # Data context notice
    st.info(
        "**Data context:** Entries reflect calls for service and officer reports, "
        "not court outcomes or convictions.",
        icon=None,
    )

    # Footer
    st.markdown(
        """
<div class="app-footer">
    Lawrence Police Incidents Dashboard &nbsp;&middot;&nbsp;
    Data: <a href="https://www.lawpd.com/DocumentCenter/Index/237">Lawrence PD Daily Logs</a> &nbsp;&middot;&nbsp;
    Built with <a href="https://streamlit.io">Streamlit</a>
</div>
""",
        unsafe_allow_html=True,
    )


# =============================================================
# TAB 2 — DATA TRENDS
# =============================================================
elif active_tab == "Data Trends":
    # No sidebar for this tab (PREVIEW: Option A) — the Tableau embeds carry
    # their own filters, so there's nothing else here for a sidebar to hold.
    viz_choice = st.selectbox(
        "Choose a view",
        [
            "Incidents Per Category",
            "Incidents Per Year",
            "Incidents Per Month",
            "Charge Analysis",
        ],
        index=0,
        help="Tableau views have built-in filters. Charge Analysis uses pre-aggregated charge data.",
    )

    if viz_choice and viz_choice != "Charge Analysis":
        st.subheader(viz_choice)
        components.html(TABLEAU_VIZ_MAP[viz_choice], height=850, scrolling=True)

    elif viz_choice == "Charge Analysis":
        charge_df = load_charge_data()

        # ── Top-K Charge Frequency ──────────────────────────────────────────
        st.subheader("Charge Frequency")
        top_k = st.slider(
            "Number of top charges to show", min_value=5, max_value=25, value=10, step=1
        )

        color_map = {"Misdemeanor": "#4C72B0", "Felony": "#DD8452", "Either": "#55A868"}

        top_charges = charge_df.nlargest(top_k, "total_count").sort_values(
            "total_count", ascending=True
        )
        fig_bar = px.bar(
            top_charges,
            x="total_count",
            y="base_charge",
            orientation="h",
            color="charge_class",
            color_discrete_map=color_map,
            labels={
                "total_count": "Count",
                "base_charge": "Charge",
                "charge_class": "Class",
            },
            title=f"Top {top_k} Most Frequent Charges",
        )
        fig_bar.update_layout(
            height=max(400, top_k * 28),
            yaxis=dict(tickfont=dict(size=11)),
            legend_title_text="Charge Class",
        )
        st.plotly_chart(fig_bar, use_container_width=True)

        # ── Misdemeanor Distribution ────────────────────────────────────────
        st.subheader("Misdemeanor Distribution")
        col1, col2 = st.columns([1, 2])

        with col1:
            class_counts = charge_df.groupby("charge_class", as_index=False)[
                "total_count"
            ].sum()
            fig_donut = px.pie(
                class_counts,
                values="total_count",
                names="charge_class",
                hole=0.5,
                color="charge_class",
                color_discrete_map=color_map,
                title="Charge Class Split",
            )
            fig_donut.update_traces(textposition="inside", textinfo="percent+label")
            fig_donut.update_layout(showlegend=False)
            st.plotly_chart(fig_donut, use_container_width=True)

        with col2:
            mis_df = (
                charge_df[charge_df["charge_class"] == "Misdemeanor"]
                .nlargest(top_k, "total_count")
                .sort_values("total_count", ascending=True)
            )
            fig_mis = px.bar(
                mis_df,
                x="total_count",
                y="base_charge",
                orientation="h",
                color_discrete_sequence=["#4C72B0"],
                labels={"total_count": "Count", "base_charge": "Charge"},
                title=f"Top {top_k} Misdemeanor Charges",
            )
            fig_mis.update_layout(
                height=max(400, top_k * 28),
                yaxis=dict(tickfont=dict(size=11)),
                showlegend=False,
            )
            st.plotly_chart(fig_mis, use_container_width=True)

    # Footer
    st.markdown(
        """
<div class="app-footer">
    Lawrence Police Incidents Dashboard &nbsp;&middot;&nbsp;
    Data: <a href="https://www.lawpd.com/DocumentCenter/Index/237">Lawrence PD Daily Logs</a> &nbsp;&middot;&nbsp;
    Built with <a href="https://streamlit.io">Streamlit</a>
</div>
""",
        unsafe_allow_html=True,
    )


# =============================================================
# TAB 3 — ASK THE DATA
# =============================================================
elif active_tab == "Ask the Data":
    if "ask_query_input" not in st.session_state:
        st.session_state["ask_query_input"] = ""
    if "ask_last_result" not in st.session_state:
        st.session_state["ask_last_result"] = None

    st.subheader("Ask the Data")
    st.markdown(
        "Ask a question in plain English. The AI picks the filters, code counts the "
        "matching records, and the AI writes the answer from those counts. Each answer "
        "shows the count and every step used to get it."
    )
    # st.caption(
    #     "Answers are generated by Google Gemini, grounded in real Lawrence Police "
    #     "Department public records from 2018–2024. Responses may be incomplete or "
    #     "approximate — this tool is not a substitute for official records."
    # )
    st.markdown(
        """
<style>
.st-key-ask_chips button { border-radius: 999px; min-height: 0; padding: 0.2rem 0.85rem; }
.st-key-ask_chips button p { font-size: 0.9rem; }
</style>
""",
        unsafe_allow_html=True,
    )

    with st.form("ask_form", clear_on_submit=False, border=False):
        q_col, btn_col = st.columns([6, 1], vertical_alignment="bottom")
        query = q_col.text_input(
            "Your question",
            placeholder="e.g. What were the most common incidents in 2023?",
            label_visibility="collapsed",
            key="ask_query_input",
        )
        ask_btn = btn_col.form_submit_button(
            "Ask →", type="primary", use_container_width=True
        )

    # A suggestion button fills the input and asks straight away
    run_suggestion = st.session_state.pop("ask_run_suggestion", False)
    asking = bool((ask_btn or run_suggestion) and query.strip())

    if asking:
        with st.spinner("Searching records..."):
            try:
                metadata, answer_stream = ask_stream(
                    query.strip(),
                    csv_path=RAG_CSV_PATH,
                    verbose_filters=True,
                )
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                st.stop()

        answer = _render_ask_result(
            query.strip(), metadata, answer_stream=answer_stream
        )
        st.session_state["ask_last_result"] = {
            "query": query.strip(),
            "answer": answer,
            "metadata": metadata,
        }
    else:
        if ask_btn:
            st.warning("Please enter a question.")
        cached = st.session_state.get("ask_last_result")
        if cached:
            _render_ask_result(
                cached["query"], cached["metadata"], answer=cached["answer"]
            )

    # Suggestions sit under the box until the first answer, then below the answer
    if asking or st.session_state.get("ask_last_result"):
        _render_ask_suggestions("Try another question:")
    else:
        _render_ask_suggestions("Try one of these:")

# =============================================================
# TAB 4 — SPATIAL INSIGHTS
# =============================================================
elif active_tab == "Explore the Map":
    # Detect whether DuckDB is available
    use_db = _use_duckdb()

    # Load shared data (cached)
    with st.spinner("Loading incident data..."):
        lawrence_geojson = load_lawrence_boundary()
        liquor_df = load_liquor_data()
        school_df = load_school_data()
        pow_df = load_worship_data()
        nonprofit_df = load_nonprofit_data()
        data = None if use_db else load_data()

    # Compute incident types and years
    if use_db:
        incident_types = get_incident_types_duckdb()
        all_years = get_unique_years_duckdb()
    else:
        incident_types = get_incident_types_pandas(
            tuple(data["category"].dropna().unique())
        )
        all_years = sorted(data["year"].unique().tolist())

    # Choropleth data is loaded lazily below, after the overlay selector is rendered

    # -----------------------------
    # SIDEBAR CONTROLS
    # -----------------------------
    if active_tab == "Explore the Map":
        with st.sidebar:
            st.markdown("## Map Controls")

            with st.expander("Filters", expanded=True):
                selected_year = st.multiselect(
                    "Year(s)",
                    all_years,
                    default=[2022, 2023, 2024],
                    help="Select one or more years to include.",
                )
                selected_incidents = st.multiselect(
                    "Incident Categories",
                    incident_types,
                    default="Violent and Weapon Offenses",
                    help="Choose 'All' or pick specific categories.",
                )
                serious_crime_filter = st.selectbox(
                    "Crime Severity",
                    ["All", "Serious Only", "Non-Serious Only"],
                    help="Filter by serious or non-serious classification.",
                )

            st.markdown("**Map Style**")
            heatmap_enabled = st.toggle(
                "Show Heatmap",
                value=False,
                help="Replace cluster markers with a continuous heatmap.",
            )

            with st.expander("Points of Interest", expanded=False):
                selected_poi_types = st.multiselect(
                    "Choose points of interest",
                    POI_TYPES_LIST,
                    default=[],
                    help="Show nearby bars, schools, places of worship, etc.",
                )

            with st.expander("Neighborhood Data", expanded=False):
                secondary_choice = st.selectbox(
                    "Choose a layer",
                    [
                        "None",
                        "Poverty Data",
                        "Median Household Income",
                        "Unemployment Data",
                        "Median Age",
                    ],
                    index=0,
                    help="Overlay census-tract level context data on the map.",
                )
                poverty_layer_enabled = secondary_choice == "Poverty Data"
                unemployment_layer_enabled = secondary_choice == "Unemployment Data"
                median_household_income_layer_enabled = (
                    secondary_choice == "Median Household Income"
                )
                median_age_layer_enabled = secondary_choice == "Median Age"

            # Load choropleth data only when an overlay is actually selected
            if poverty_layer_enabled:
                poverty_geojson = load_boundary("poverty_boundary.geojson")
                poverty_choro_df = build_choropleth_df(poverty_geojson, "Estimate")
            elif unemployment_layer_enabled:
                unemployment_geojson = load_boundary("unemployment_boundary.geojson")
                unemployment_choro_df = build_choropleth_df(
                    unemployment_geojson, "Estimate"
                )
            elif median_household_income_layer_enabled:
                household_income_geojson = load_boundary(
                    "household_income_boundary.geojson"
                )
                household_income_choro_df = build_choropleth_df(
                    household_income_geojson, "Estimate"
                )
            elif median_age_layer_enabled:
                median_age_geojson = load_boundary("median_age_boundary.geojson")
                median_age_choro_df = build_choropleth_df(
                    median_age_geojson, "MedianAge"
                )

        # -----------------------------
        # FILTER DATA
        # -----------------------------
        if use_db:
            filtered_data = filter_data_duckdb(
                tuple(selected_year),
                tuple(selected_incidents),
                serious_crime_filter,
            )
        else:
            filtered_data = filter_data_pandas(
                data,
                tuple(selected_year),
                tuple(selected_incidents),
                serious_crime_filter,
            )

        # --- KPI summary row ---
        # Filter selections are shown once, in plain language, as a caption —
        # the tiles below only carry numbers derived from the results.
        st.caption(
            _format_filter_caption(
                selected_year, selected_incidents, serious_crime_filter
            )
        )

        kpi_stats = _compute_kpi_stats(
            filtered_data, selected_year, selected_incidents, serious_crime_filter
        )

        kpi_tiles = [("Total Incidents", f"{kpi_stats['n_incidents']:,}")]
        if kpi_stats["daily_avg"] is not None:
            kpi_tiles.append(("Daily Average", f"≈{kpi_stats['daily_avg']}/day"))
        if kpi_stats["conditional"] is not None:
            kpi_tiles.append(kpi_stats["conditional"])

        kpi_tiles_html = "".join(
            f"""
    <div class="kpi-card">
        <div class="kpi-value">{value}</div>
        <div class="kpi-label">{label}</div>
    </div>"""
            for label, value in kpi_tiles
        )

        st.markdown(
            f'<div class="kpi-row">{kpi_tiles_html}</div>',
            unsafe_allow_html=True,
        )

        # -----------------------------
        # MAP
        # -----------------------------
        if not filtered_data.empty:
            with st.spinner("Building map..."):
                m = folium.Map(
                    location=[42.70, -71.155],
                    zoom_start=14,
                    control_scale=True,
                    tiles=None,
                )

                folium.TileLayer(
                    tiles="OpenStreetMap",
                    name="OpenStreetMap (Standard)",
                    control=True,
                    show=False,
                ).add_to(m)

                folium.TileLayer(
                    tiles="https://services.arcgisonline.com/arcgis/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                    attr="Esri, HERE, Garmin, © OpenStreetMap contributors, and the GIS community",
                    name="Light Gray (Minimal)",
                    control=True,
                    show=False,
                    max_native_zoom=16,
                    max_zoom=20,
                ).add_to(m)

                folium.TileLayer(
                    tiles="https://services.arcgisonline.com/arcgis/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
                    attr="Esri, HERE, Garmin, FAO, NOAA, USGS, © OpenStreetMap contributors, and the GIS community",
                    name="Topographic",
                    control=True,
                    show=True,
                ).add_to(m)

                folium.TileLayer(
                    tiles="https://services.arcgisonline.com/arcgis/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
                    attr="Esri, HERE, Garmin, FAO, NOAA, USGS, © OpenStreetMap contributors, and the GIS community",
                    name="Esri Street Map",
                    control=True,
                    show=False,
                ).add_to(m)

                m.get_root().html.add_child(folium.Element(MAP_PADDING_CSS))

                folium.GeoJson(
                    lawrence_geojson,
                    name="Lawrence Border",
                    style_function=lambda x: {
                        "color": "#333",
                        "weight": 2.5,
                        "fillOpacity": 0,
                        "dashArray": "6 3",
                    },
                ).add_to(m)

                # Lawrence Police Department HQ — always shown. Incidents are
                # geocoded to where they're reported/booked, so a chunk of the
                # densest-looking cluster on the map is really "reported at
                # the station" rather than "occurred here" — this marker
                # flags that context regardless of which filters are active.
                folium.Marker(
                    LAWRENCE_PD_LOCATION,
                    tooltip="Lawrence Police Department (90 Lowell St)",
                    popup=folium.Popup(
                        "<b>Lawrence Police Department</b><br>90 Lowell St, "
                        "Lawrence, MA 01840<br><br>Some incidents are geocoded "
                        "to the station address (where they were reported or "
                        "booked) rather than where they occurred, which can "
                        "inflate the incident count shown here.",
                        min_width=260,
                        max_width=320,
                    ),
                    icon=folium.CustomIcon(LAWRENCE_PD_ICON_URL, icon_size=(42, 42)),
                    zIndexOffset=1000,
                ).add_to(m)

                # Socioeconomic layers
                if poverty_layer_enabled:
                    folium.Choropleth(
                        geo_data=poverty_geojson,
                        name="Poverty Index",
                        data=poverty_choro_df,
                        columns=["tract", "Estimate"],
                        key_on="feature.properties.tract",
                        fill_color="Blues",
                        fill_opacity=0.5,
                        line_opacity=0.3,
                        legend_name="Percent Below Poverty Line (%)",
                    ).add_to(m)
                    m.get_root().html.add_child(folium.Element(POVERTY_LEGEND_HTML))

                if unemployment_layer_enabled:
                    folium.Choropleth(
                        geo_data=unemployment_geojson,
                        name="Unemployment Data",
                        data=unemployment_choro_df,
                        columns=["tract", "Estimate"],
                        key_on="feature.properties.tract",
                        fill_color="PuBu",
                        fill_opacity=0.7,
                        line_opacity=0.2,
                        legend_name="Unemployment Rate (%)",
                    ).add_to(m)
                    m.get_root().html.add_child(
                        folium.Element(UNEMPLOYMENT_LEGEND_HTML)
                    )

                if median_household_income_layer_enabled:
                    folium.Choropleth(
                        geo_data=household_income_geojson,
                        name="Median Household Income",
                        data=household_income_choro_df,
                        columns=["tract", "Estimate"],
                        key_on="feature.properties.tract",
                        fill_color="PuBu",
                        fill_opacity=0.7,
                        line_opacity=0.2,
                        legend_name="Median Household Income (%)",
                    ).add_to(m)
                    m.get_root().html.add_child(
                        folium.Element(HOUSEHOLD_INCOME_LEGEND_HTML)
                    )

                if median_age_layer_enabled:
                    folium.Choropleth(
                        geo_data=median_age_geojson,
                        name="Median Age",
                        data=median_age_choro_df,
                        columns=["tract", "MedianAge"],
                        key_on="feature.properties.tract",
                        fill_color="PuBu",
                        fill_opacity=0.7,
                        line_opacity=0.2,
                        legend_name="Median Age (years)",
                    ).add_to(m)
                    m.get_root().html.add_child(folium.Element(MEDIAN_AGE_LEGEND_HTML))

                # Points of Interest
                if selected_poi_types:
                    poi_group = folium.FeatureGroup(name="Points of Interest")
                    for poi_type in selected_poi_types:
                        if poi_type == "Schools":
                            for row in school_df.itertuples(index=False):
                                folium.Marker(
                                    [row.latitude, row.longitude],
                                    tooltip=row.NAME,
                                    icon=folium.CustomIcon(
                                        SCHOOL_ICON_URL, icon_size=(20, 20)
                                    ),
                                ).add_to(poi_group)
                        elif poi_type == "Places of Worship":
                            for row in pow_df.itertuples(index=False):
                                folium.Marker(
                                    [row.latitude, row.longitude],
                                    tooltip=row.NAME,
                                    icon=folium.CustomIcon(
                                        WORSHIP_ICON_URL, icon_size=(28, 28)
                                    ),
                                ).add_to(poi_group)
                        elif poi_type == "Non-Profits":
                            for row in nonprofit_df.itertuples(index=False):
                                folium.Marker(
                                    [row.latitude, row.longitude],
                                    popup=f"{row.Name}<br>{row.Address}",
                                    tooltip=row.Name,
                                    icon=folium.CustomIcon(
                                        NONPROFIT_ICON_URL, icon_size=(24, 24)
                                    ),
                                ).add_to(poi_group)
                        else:
                            dfp = liquor_df[liquor_df["TYPE"] == poi_type]
                            style = POI_STYLE_MAP.get(
                                poi_type, {"color": "gray", "icon": "info-sign"}
                            )
                            for row in dfp.itertuples(index=False):
                                folium.Marker(
                                    [row.latitude, row.longitude],
                                    popup=f"{row.NAME} ({poi_type})",
                                    tooltip=row.NAME,
                                    icon=folium.Icon(
                                        color=style["color"], icon=style["icon"]
                                    ),
                                ).add_to(poi_group)
                    poi_group.add_to(m)

                    # POI Legend
                    legend_lines = ["<b>POI Legend</b><br>"]
                    for poi_type in selected_poi_types:
                        if poi_type == "Schools":
                            legend_lines.append(
                                f'<img src="{SCHOOL_ICON_URL}" width="14"> Schools<br>'
                            )
                        elif poi_type == "Places of Worship":
                            legend_lines.append(
                                f'<img src="{WORSHIP_ICON_URL}" width="16"> Places of Worship<br>'
                            )
                        elif poi_type == "Non-Profits":
                            legend_lines.append(
                                f'<img src="{load_nonprofit_icon_data_uri()}" width="16"> Non-Profits<br>'
                            )
                        else:
                            style = POI_STYLE_MAP.get(poi_type, {})
                            color = style.get("color", "gray")
                            icon = style.get("icon", "info-sign")
                            legend_lines.append(
                                f'<i class="glyphicon glyphicon-{icon}" style="color:{color}"></i> {poi_type}<br>'
                            )

                    poi_legend_html = f"""
                    <div style="
                        position: fixed; bottom: 220px; left: 40px; width: 260px;
                        background: white; border: 1px solid #ccc; border-radius: 8px;
                        z-index: 9999; font-size: 13px; padding: 12px 14px;
                        box-shadow: 0 2px 8px rgba(0,0,0,0.12);
                    ">
                    <span style="color:#222;">{"".join(legend_lines)}</span>
                    </div>
                    """
                    m.get_root().html.add_child(folium.Element(poi_legend_html))

                # Incidents: heatmap or clusters
                if heatmap_enabled:
                    heat_list = filtered_data[["latitude", "longitude"]].values.tolist()
                    if heat_list:
                        HeatMap(heat_list).add_to(m)
                else:
                    m.get_root().html.add_child(folium.Element(CUSTOM_CLUSTER_CSS_JS))
                    cluster_group = folium.FeatureGroup(name="Incident Clusters")

                    # Build marker data with vectorized pandas ops and cluster
                    # entirely client-side via FastMarkerCluster — building one
                    # folium.CircleMarker Python object per row (the previous
                    # approach) takes minutes once filtered_data reaches the
                    # 100K+ row range (e.g. "All" categories across all years).
                    popups = (
                        filtered_data["Date"].astype(str)
                        + "<br>"
                        + filtered_data["category"].astype(str)
                    )
                    marker_data = (
                        filtered_data[["latitude", "longitude"]]
                        .assign(popup=popups)
                        .values.tolist()
                    )
                    marker_callback = """
                    function (row) {
                        var marker = L.circleMarker(new L.LatLng(row[0], row[1]), {
                            radius: 6,
                            color: '#808080',
                            weight: 1,
                            fill: true,
                            fillColor: '#F2E8CF',
                            fillOpacity: 0.8
                        });
                        marker.bindPopup(row[2]);
                        return marker;
                    }
                    """
                    FastMarkerCluster(marker_data, callback=marker_callback).add_to(
                        cluster_group
                    )
                    cluster_group.add_to(m)

                folium.LayerControl().add_to(m)

            # Render map
            st_data = st_folium(m, width="100%", height=700, key="main_map")

        else:
            st.warning(
                "No data to display for the selected filters. Try adjusting the year or category selection."
            )

        # Footer
        st.markdown(
            """
<div class="app-footer">
    Lawrence Police Incidents Dashboard &nbsp;&middot;&nbsp;
    Data: <a href="https://www.lawpd.com/DocumentCenter/Index/237">Lawrence PD Daily Logs</a> &nbsp;&middot;&nbsp;
    Built with <a href="https://streamlit.io">Streamlit</a>
</div>
""",
            unsafe_allow_html=True,
        )

    else:
        st.sidebar.empty()
