"""
pandas_pipeline.py — Pandas-first query pipeline for Lawrence PD incident data.

No vector store or embeddings needed. Flow:

  1. Gemini parses the natural language query into structured JSON filters.
  2. Pandas applies those filters to the CSV (in-memory, milliseconds).
  3. Aggregations (top types, counts by year, top streets) are built into
     a compact context string that fits in Gemini's context window.
  4. Gemini synthesizes a plain-English answer grounded in that context.

This approach is better than RAG for structured/tabular police log data:
  - Count and trend questions ("most common X in 2023") work accurately
     because we aggregate over ALL matching records, not just top-8 chunks.
  - Zero ingestion time — loads the CSV once, caches it in memory.
  - No API dependency for embeddings.

CLI usage:
    python -m rag.pandas_pipeline "What were the most common incidents in 2023?"
    python -m rag.pandas_pipeline "How many warrants were issued on Broadway in 2022?"
    python -m rag.pandas_pipeline "Compare serious crimes in 2021 vs 2022"
"""

import argparse
import inspect
import json
import logging
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from vertexai.generative_models import GenerativeModel, GenerationConfig
from dotenv import load_dotenv

from rag.config import (
    CSV_PATH,
    PUBLIC_CSV_URL,
    GEMINI_MODEL,
    GEMINI_FAST_MODEL,
    GEMINI_TEMPERATURE,
    init_vertex,
)

load_dotenv()
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System instructions — static text set once per model instance.
# Separating these from the per-query prompt lets Gemini handle them as
# a cacheable prefix and avoids repeating ~200 tokens every call.
# ---------------------------------------------------------------------------

_FILTER_SYSTEM = """\
Parse a police incident database query and return ONLY valid JSON — no markdown, no explanation.

Fields (use null for any not mentioned):
- years: [int] — 2018–2024
- date_start / date_end: "YYYY-MM-DD"
- categories: match exactly from: "motor vehicle incidents", "public disturbances",
  "preventive policing", "medical and welfare assistance",
  "domestic disputes and protection", "fire and arson incidents", "other",
  "suspicious and unusual activity", "drug and substance use", "property crimes",
  "violent and weapon offenses", "court and admin procedures",
  "law enforcement operations", "financial crimes and fraud"
- incident_types: [str] — short codes like "noise ord", "m/v stop", "alarm/burg"
- location_keyword: str — street name or place keyword
- arrested / has_warrant / is_misdemeanor: true | false | null
- crime_severity: "serious" | "non-serious" | null
- group_by: "year" | "month" | "category" | "type" | "location" | null
- count_unit: "incident" | "record" | null — set to "incident" when the question
  asks how many INCIDENTS/EVENTS/CALLS happened (a single logged event can span
  multiple rows when several people were arrested). Set to "record" or leave null
  when the question is about arrests, people, or charges specifically — each row
  there already represents one person/charge, so no deduplication is wanted.

Return all keys, null for absent:
{"years":null,"date_start":null,"date_end":null,"categories":null,"incident_types":null,\
"location_keyword":null,"arrested":null,"has_warrant":null,"is_misdemeanor":null,\
"crime_severity":null,"group_by":null,"count_unit":null}"""

_SYNTHESIS_SYSTEM = """\
You are a research assistant helping Lawrence, MA residents and policymakers \
understand public police incident data.
Rules:
1. Answer ONLY from the DATA provided — no outside knowledge.
2. Cite specific numbers for every claim.
3. Only if the DATA says "No records matched", reply: "The available records don't contain enough information to answer this."
4. Do not infer trends not directly shown in the data.
5. Plain language — audience is residents, not law enforcement.
6. The TOTAL line counts the records matching the FILTERS line, which are the \
filters chosen for this question. For "how many" questions, give that number exactly \
as written. Never add up the TOP lists — they show only the largest items.
7. Keep it short: one to three sentences, no bullet lists unless the question asks for a list.
8. The category "Fire and Arson Incidents" also holds alarm calls (codes such as \
ALARM/BURG). Whenever you mention that category, call it "fire and alarm calls" and never \
describe its records as fires."""


# ---------------------------------------------------------------------------
# Model singletons — created once, reused across all queries.
# Avoids re-instantiating GenerativeModel on every request.
# ---------------------------------------------------------------------------

_fast_model: Optional[Any] = None
_pro_model: Optional[Any] = None


def _get_models():
    """Lazily initialise and return (fast_model, pro_model) singletons.

    Calls init_vertex() on first use. Subsequent calls return cached instances.
    """
    global _fast_model, _pro_model
    if _fast_model is None:
        init_vertex()

        _fast_model = GenerativeModel(
            model_name=GEMINI_FAST_MODEL,
            system_instruction=_FILTER_SYSTEM,
            generation_config=GenerationConfig(temperature=GEMINI_TEMPERATURE),
        )
        _pro_model = GenerativeModel(
            model_name=GEMINI_MODEL,
            system_instruction=_SYNTHESIS_SYSTEM,
            generation_config=GenerationConfig(
                temperature=GEMINI_TEMPERATURE,
                max_output_tokens=600,
            ),
        )
    return _fast_model, _pro_model


# ---------------------------------------------------------------------------
# Street-level locations — the only form of location shown or sent to Gemini
# ---------------------------------------------------------------------------
# Logged locations can include house numbers and apartment/floor details
# (e.g. for medical calls). Everything downstream uses street_name() instead.
# Its source is pasted verbatim into the "Code that ran" panel, so it must stay
# self-contained (its own import, no module-level helpers).

TOP_TYPES = 8  # top incident types shown/sent (and printed by "Code that ran")
TOP_CATEGORIES = 6  # top categories shown/sent
TOP_STREETS = 6  # top streets shown/sent for most questions
TOP_STREETS_LOCATION = 8  # ... and for "where"/street questions (group_by == "location")


def street_name(location):
    """Street-level version of a logged location.

    Drops house numbers (12, 12A, 12-14, 12.5, 12 1/2) and apartment, unit, floor,
    suite and building details. Keeps street names and intersections, with the
    streets sorted so "B St & A St" and "A St & B St" count together.
    """
    import re

    text = re.sub(r"\([^)]*\)", " ", str(location).upper())  # (N), (METHUEN), (12)
    text = re.split(r"\s*/\s+|\s+/\s*", text)[-1]  # "PLACE / address" -> "address"
    streets = set()
    for part in re.split(r"\s*&\s*|\s+AND\s+", text):
        part = part.split(",")[0]  # town or unit after a comma
        part = re.sub(r"#.*", "", part)  # unit numbers written with a hash
        part = re.sub(
            r"\b(APT|APARTMENT|UNIT|STE|SUITE|FL|FLR|FLOOR|RM|ROOM|BLDG|BLG|BUILDING)\b.*",
            "",
            part,
        )
        part = re.sub(r"\b\d+(ST|ND|RD|TH)\s+(FL|FLR|FLOOR)\b.*", "", part)  # "2ND FL"
        words = re.sub(r"\bNULL\b|`", " ", part).strip(" ./,-").split()
        # Drop leading house-number words (12, 12A, 12-14, 12.5, 1/2) but keep "4TH ST"
        while (
            len(words) > 1
            and re.fullmatch(r"-|-?\d[\dA-Z./-]*", words[0])
            and not re.fullmatch(r"\d+(ST|ND|RD|TH)", words[0])
        ):
            words.pop(0)
        street = " ".join(words).strip(" ,.-")
        if re.search(r"[A-Z]", street):  # a bare number is not a street name
            streets.add(street.lower())
    return " & ".join(sorted(streets))


def _street_keyword(keyword: str) -> str:
    """Normalise a location keyword the same way as the data (house number dropped)."""
    return street_name(keyword) or str(keyword).lower().strip()


# ---------------------------------------------------------------------------
# Data loading — cached so the CSV is only read once per process
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _load_data(csv_path: str) -> pd.DataFrame:
    """Load and cache the incident CSV as a pandas DataFrame.

    Parses the Date column to datetime and normalises string columns to
    lowercase for case-insensitive filtering.

    Args:
        csv_path: Absolute path string to the CSV file (str, not Path, because
                  lru_cache requires hashable arguments).

    Returns:
        Cleaned DataFrame with a parsed datetime 'Date' column.
    """
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    df["Year"] = pd.to_numeric(df["Year"], errors="coerce")

    # Lowercase string columns used for filtering
    for col in [
        "Type",
        "category",
        "crime_severity",
        "Arrested",
        "Location",
        "Cleaned Location",
    ]:
        if col in df.columns:
            df[col] = df[col].str.lower().str.strip()

    # Street-level location (mapped over unique values: ~55k strings, not every row)
    df["Street"] = df["Location"].map({v: street_name(v) for v in df["Location"].unique()})

    # Boolean columns
    for col in ["has_warrant", "is_misdemeanor"]:
        if col in df.columns:
            df[col] = df[col].map(
                {"True": True, "False": False, True: True, False: False}
            )

    logger.info("Loaded %d rows from %s", len(df), csv_path)
    return df


# ---------------------------------------------------------------------------
# Query parsing — Gemini extracts structured filters from natural language
# ---------------------------------------------------------------------------

# Per-query portion of the filter prompt — system instruction holds the static schema.
_FILTER_PROMPT = "{question}"


def _parse_query(query: str, model) -> dict:
    """Use Gemini to extract structured filter parameters from a natural language query.

    Args:
        query: The user's natural language question.
        model: Initialised Vertex AI GenerativeModel.

    Returns:
        Dict of filter parameters. All keys present; missing filters are None.
    """
    prompt = _FILTER_PROMPT.format(question=query)
    response = model.generate_content(prompt)
    usage = response.usage_metadata
    logger.debug(
        "Filter call — in: %d tokens, out: %d tokens",
        usage.prompt_token_count,
        usage.candidates_token_count,
    )
    raw = response.text.strip()

    # Strip markdown code fences if Gemini wraps the JSON
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        filters = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "Gemini returned non-JSON filter response: %r — using empty filters", raw
        )
        filters = {}

    # Ensure all expected keys exist
    defaults = {
        "years": None,
        "date_start": None,
        "date_end": None,
        "categories": None,
        "incident_types": None,
        "location_keyword": None,
        "arrested": None,
        "has_warrant": None,
        "is_misdemeanor": None,
        "crime_severity": None,
        "group_by": None,
        "count_unit": None,
    }
    return {**defaults, **filters}


# ---------------------------------------------------------------------------
# Filtering — apply structured filters to the DataFrame
# ---------------------------------------------------------------------------


def _date_text(value) -> str:
    """'2022-06-30' -> 'Jun 30, 2022'."""
    d = pd.to_datetime(value)
    return f"{d:%b} {d.day}, {d.year}"


def _join(items, word: str = "or") -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {word} " + items[-1]


def _years_list(years) -> str:
    """[2018, ..., 2024] -> '2018–2024'; [2019, 2021] -> '2019 and 2021'."""
    ys = sorted({int(y) for y in years})
    if len(ys) > 2 and ys == list(range(ys[0], ys[-1] + 1)):
        return f"{ys[0]}–{ys[-1]}"
    return _join([str(y) for y in ys], "and")


# Categories whose name hides what they hold. Each incident type belongs to one
# category in the data, and most entries in "Fire and Arson Incidents" are alarm
# codes (ALARM/BURG alone is 14,102 of its 20,208 entries). The step list, the
# charts and Gemini (rule 8 of _SYNTHESIS_SYSTEM) all say so.
CATEGORY_NOTES = {
    "fire and arson incidents": "includes alarm calls, such as ALARM/BURG",
}


def category_note(category) -> str:
    """'"Fire and Arson Incidents" includes alarm calls, such as ALARM/BURG.' or ''."""
    key = str(category).lower().strip()
    return f'"{_title_case(key)}" {CATEGORY_NOTES[key]}.' if key in CATEGORY_NOTES else ""


def _filter_steps(df: pd.DataFrame, filters: dict, location_column: str = "Street") -> list:
    """Each filter as (plain-English label, boolean mask over df), in the order
    _apply_filters and the generated code apply them. The UI's "How it was
    counted" steps come from here, so they cannot drift from the real filters.

    location_column="Location" searches whole addresses, as a spreadsheet's
    Contains filter does (used for the Excel steps).
    """
    f = filters or {}
    steps = []

    if f.get("years"):
        steps.append(
            (f"Only {_years_list(f['years'])}", df["Year"].isin([float(y) for y in f["years"]]))
        )

    start, end = f.get("date_start"), f.get("date_end")
    if start or end:
        mask = pd.Series(True, index=df.index)
        if start:
            mask &= df["Date"] >= pd.to_datetime(start)
        if end:
            mask &= df["Date"] <= pd.to_datetime(end)
        if start and end:
            label = f"Only dates from {_date_text(start)} to {_date_text(end)}"
        elif start:
            label = f"Only dates from {_date_text(start)} on"
        else:
            label = f"Only dates up to {_date_text(end)}"
        steps.append((label, mask))

    if f.get("categories"):
        cats = [c.lower().strip() for c in f["categories"]]
        noun = "category" if len(cats) == 1 else "categories"
        names = _join([f'"{_title_case(c)}"' for c in cats])
        label = f"Only the {noun} {names}"
        if len(cats) == 1 and cats[0] in CATEGORY_NOTES:
            label += f" ({CATEGORY_NOTES[cats[0]]})"
        elif any(c in CATEGORY_NOTES for c in cats):
            label += " (" + " ".join(category_note(c) for c in cats if c in CATEGORY_NOTES)[:-1] + ")"
        steps.append((label, df["category"].isin(cats)))

    if f.get("incident_types"):
        types = [t.lower().strip() for t in f["incident_types"]]
        noun = "incident type" if len(types) == 1 else "incident types"
        codes = _join([t.upper() for t in types])
        steps.append((f"Only the {noun} {codes}", df["Type"].isin(types)))

    if f.get("location_keyword"):
        kw = _street_keyword(f["location_keyword"])
        what = "street names" if location_column == "Street" else "addresses"
        steps.append(
            (
                f'Only {what} containing "{_title_case(kw)}"',
                df[location_column].str.contains(kw, regex=False),
            )
        )

    if f.get("arrested") is True:
        steps.append(("Only entries where someone was arrested", df["Arrested"] == "yes"))
    elif f.get("arrested") is False:
        steps.append(("Only entries with no arrest", df["Arrested"] == "no"))

    if f.get("has_warrant") is True:
        steps.append(("Only entries with a warrant", df["has_warrant"] == True))
    elif f.get("has_warrant") is False:
        steps.append(("Only entries recorded as no warrant", df["has_warrant"] == False))

    if f.get("is_misdemeanor") is True:
        steps.append(("Only entries with a misdemeanor charge", df["is_misdemeanor"] == True))
    elif f.get("is_misdemeanor") is False:
        steps.append(
            ("Only entries recorded as not a misdemeanor", df["is_misdemeanor"] == False)
        )

    if f.get("crime_severity"):
        sev = f["crime_severity"].lower().strip()
        steps.append((f'Only crimes classified "{sev.title()}"', df["crime_severity"] == sev))

    return steps


def _apply_filters(df: pd.DataFrame, filters: dict) -> pd.DataFrame:
    """Apply structured filters to the incident DataFrame.

    All filters are AND-combined. String comparisons are case-insensitive
    (both the DataFrame and filter values are lowercased).

    Args:
        df: The full incident DataFrame (output of _load_data).
        filters: Filter dict as returned by _parse_query.

    Returns:
        Filtered DataFrame. May be empty if no records match.
    """
    mask = pd.Series(True, index=df.index)
    for _, step_mask in _filter_steps(df, filters):
        mask &= step_mask
    return df[mask].copy()


_SPLIT_LABELS = {
    "year": "year",
    "month": "month",
    "location": "street",
    "category": "category",
    "type": "incident type",
}


def count_steps(df: pd.DataFrame, filters: dict, count_unit: str) -> dict:
    """The count, one filter at a time, for the "How it was counted" list.

    Returns {"steps": [{"label", "count", "unit", "is_filter"}], "split_by": str|None}.
    The last step's count is the total the UI shows and the code prints first.
    """
    years = df["Year"].dropna()
    span = f", {int(years.min())}–{int(years.max())}" if not years.empty else ""
    steps = [
        {"label": f"All police log entries{span}", "count": len(df), "unit": "entries",
         "is_filter": False}
    ]
    mask = pd.Series(True, index=df.index)
    for label, step_mask in _filter_steps(df, filters):
        mask &= step_mask
        steps.append(
            {"label": label, "count": int(mask.sum()), "unit": "entries", "is_filter": True}
        )
    if count_unit == "incident":
        steps.append(
            {
                "label": "Each incident counted once",
                "count": int(df.loc[mask, "incident_id"].nunique()),
                "unit": "incidents",
                "is_filter": False,
            }
        )
    return {"steps": steps, "split_by": _SPLIT_LABELS.get((filters or {}).get("group_by"))}


def spreadsheet_steps(df: pd.DataFrame, filters: dict, count_unit: str) -> list:
    """Numbered instructions for checking the count in Excel, with the numbers
    Excel should show. Markdown strings."""
    f = filters or {}
    steps = [
        f"Right-click [this link]({PUBLIC_CSV_URL}), choose **Save Link As**, and open "
        f"the file in Excel. It has {len(df):,} rows (65 MB).",
        "Click any cell in row 1, then choose **Data → Filter**.",
    ]
    if f.get("years"):
        steps.append(f"In the **Year** column's filter, tick only {_years_list(f['years'])}.")
    start, end = f.get("date_start"), f.get("date_end")
    if start and end:
        steps.append(
            f"In the **Date** column, choose **Date Filters → Between** and enter "
            f"{_date_text(start)} and {_date_text(end)}."
        )
    elif start:
        steps.append(
            f"In the **Date** column, choose **Date Filters → After or Equal To** and "
            f"enter {_date_text(start)}."
        )
    elif end:
        steps.append(
            f"In the **Date** column, choose **Date Filters → Before or Equal To** and "
            f"enter {_date_text(end)}."
        )
    if f.get("categories"):
        names = _join([f'"{_title_case(c.lower().strip())}"' for c in f["categories"]], "and")
        steps.append(f"In the **category** column, tick only {names}.")
    if f.get("incident_types"):
        codes = _join([t.upper().strip() for t in f["incident_types"]], "and")
        steps.append(f"In the **Type** column, tick only {codes}.")
    if f.get("location_keyword"):
        kw = _street_keyword(f["location_keyword"])
        steps.append(
            f"In the **Location** column, choose **Text Filters → Contains** and type "
            f"**{kw.upper()}**."
        )
    for key, column in (
        ("arrested", "Arrested"),
        ("has_warrant", "has_warrant"),
        ("is_misdemeanor", "is_misdemeanor"),
    ):
        if f.get(key) is True or f.get(key) is False:
            if key == "arrested":
                value = "Yes" if f[key] else "No"
            else:
                value = "TRUE" if f[key] else "FALSE"
            steps.append(f"In the **{column}** column, tick only **{value}**.")
    if f.get("crime_severity"):
        steps.append(
            f"In the **crime_severity** column, tick only "
            f"**{f['crime_severity'].lower().strip().title()}**."
        )

    # What Excel should show. Excel's Contains filter searches whole addresses,
    # so with a street filter its numbers can differ a little from the app's.
    mask = pd.Series(True, index=df.index)
    for _, step_mask in _filter_steps(df, f, location_column="Location"):
        mask &= step_mask
    entries = int(mask.sum())
    incidents = int(df.loc[mask, "incident_id"].nunique())
    steps.append(
        f"The status bar at the bottom left should read **{entries:,} of {len(df):,} "
        "records found**. Each record is one log entry."
    )
    if count_unit == "incident":
        steps.append(
            "To count incidents, click the **incident_id** column's letter, copy, paste "
            "into a new sheet, and choose **Data → Remove Duplicates**. Excel should say "
            f"**{incidents:,} unique values** remain."
        )
    if f.get("location_keyword"):
        app_mask = pd.Series(True, index=df.index)
        for _, step_mask in _filter_steps(df, f):
            app_mask &= step_mask
        app_n = (
            int(df.loc[app_mask, "incident_id"].nunique())
            if count_unit == "incident"
            else int(app_mask.sum())
        )
        excel_n = incidents if count_unit == "incident" else entries
        if app_n != excel_n:
            unit = "incidents" if count_unit == "incident" else "entries"
            steps.append(
                f"Excel searches whole addresses, so it finds {excel_n:,} {unit} where "
                f"the app, which matches street names only, finds {app_n:,}."
            )
    return steps


# ---------------------------------------------------------------------------
# Known category values — used for filter validation
# ---------------------------------------------------------------------------

_KNOWN_CATEGORIES: frozenset = frozenset(
    {
        "motor vehicle incidents",
        "public disturbances",
        "preventive policing",
        "medical and welfare assistance",
        "domestic disputes and protection",
        "fire and arson incidents",
        "other",
        "suspicious and unusual activity",
        "drug and substance use",
        "property crimes",
        "violent and weapon offenses",
        "court and admin procedures",
        "law enforcement operations",
        "financial crimes and fraud",
    }
)


def _validate_filters(filters: dict) -> list:
    """Return a list of user-facing warning strings for filter values that won't match the data.

    Currently checks:
    - Category strings that don't exactly match any known category value.

    Args:
        filters: Parsed filter dict from _parse_query.

    Returns:
        List of warning strings (empty if everything looks fine).
    """
    warnings = []
    if filters.get("categories"):
        bad = [
            c
            for c in filters["categories"]
            if c.lower().strip() not in _KNOWN_CATEGORIES
        ]
        if bad:
            warnings.append(
                f"The category filter {bad} didn't match any known category — "
                f"0 records will be returned for that filter. "
                f"Valid categories: {sorted(_KNOWN_CATEGORIES)}."
            )
    return warnings


# ---------------------------------------------------------------------------
# Context building — aggregate filtered rows into a structured dict
# ---------------------------------------------------------------------------


def _grouped_count(df: pd.DataFrame, col: str, use_incidents: bool) -> pd.Series:
    """Descending count of `col`, deduplicated to unique incidents when requested.

    A single logged incident can span multiple rows (one per person arrested),
    so a plain value_counts() over-counts incidents whenever `count_unit` is
    "incident". Grouping by `col` and counting distinct `incident_id` collapses
    those rows back to one count per incident.
    """
    if use_incidents and "incident_id" in df.columns:
        return df.groupby(col, observed=True)["incident_id"].nunique().sort_values(ascending=False)
    return df[col].value_counts()


# Arrest / warrant / misdemeanor / severity — as plain sentences.
# In this dataset the warrant and misdemeanor flags are recorded only on arrest
# rows (non-arrest rows leave them blank), so both are counted among arrests.
# The counts are taken *before* the AI's arrest/warrant/misdemeanor/severity
# filters (which are applied last), so a warrant question reads
# "X of N incidents involved an arrest; W of those X involved a warrant"
# rather than the circular "all W of W".

_FLAG_FILTERS = ("arrested", "has_warrant", "is_misdemeanor", "crime_severity")


def _flag_counts(df: pd.DataFrame, use_incidents: bool) -> dict:
    """Counts behind the arrest/warrant/misdemeanor/severity sentences, in the
    same unit as the total (unique incidents, or log entries)."""

    def count(rows: pd.DataFrame) -> int:
        return int(rows["incident_id"].nunique()) if use_incidents else len(rows)

    arrests = df[df["Arrested"] == "yes"]
    n_arrests = count(arrests)
    return {
        "total": count(df),
        "arrests": n_arrests,
        "warrant": count(arrests[arrests["has_warrant"] == True]),
        "warrant_unrecorded": n_arrests - count(arrests[arrests["has_warrant"].notna()]),
        "misdemeanor": count(arrests[arrests["is_misdemeanor"] == True]),
        "misdemeanor_unrecorded": n_arrests
        - count(arrests[arrests["is_misdemeanor"].notna()]),
        "serious": count(df[df["crime_severity"] == "serious"]),
    }


FLAG_TOPICS = ("arrest", "warrant", "misdemeanor", "severity")


def _flag_topics(query: str, filters: dict) -> list:
    """Which of arrest / warrant / misdemeanor / severity the question is about."""
    q = query.lower()
    topics = []
    if filters.get("arrested") is not None or re.search(r"\barrest", q):
        topics.append("arrest")
    if filters.get("has_warrant") is not None or "warrant" in q:
        topics.append("warrant")
    if filters.get("is_misdemeanor") is not None or "misdemeanor" in q:
        topics.append("misdemeanor")
    if filters.get("crime_severity") or re.search(r"\bserious|\bseverity", q):
        topics.append("severity")
    return topics


def flag_sentences(flags: dict, count_unit: str, topics=FLAG_TOPICS) -> list:
    """e.g. "4 of 3,629 incidents involved an arrest; 2 of those 4 involved a warrant." """
    noun = "incidents" if count_unit == "incident" else "log entries"
    n, a = flags["total"], flags["arrests"]
    out = []

    def share(part: int, whole: int, of_those: bool = False) -> str:
        if part == whole and whole > 0:
            return f"all of those {whole:,}" if of_those else f"All {whole:,}"
        return f"{part:,} of those {whole:,}" if of_those else f"{part:,} of {whole:,}"

    if {"arrest", "warrant", "misdemeanor"} & set(topics):
        verb = "involved an arrest" if count_unit == "incident" else "recorded an arrest"
        sentence = f"{share(a, n)} {noun} {verb}"
        if a:
            for key, what in (("warrant", "a warrant"), ("misdemeanor", "a misdemeanor charge")):
                if key in topics:
                    clause = f"{share(flags[key], a, of_those=True)} involved {what}"
                    if flags[f"{key}_unrecorded"]:
                        clause += f" (not recorded for {flags[f'{key}_unrecorded']:,})"
                    sentence += "; " + clause
        out.append(sentence + ".")
    if "severity" in topics:
        out.append(f"{share(flags['serious'], n)} {noun} were classified as serious.")
    return out


def _build_context(df: pd.DataFrame, filters: dict, query: str) -> dict:
    """Build a structured context dict from filtered data.

    Returns a plain dict so app.py can read values directly without
    fragile string parsing.

    Args:
        df: Filtered DataFrame (output of _apply_filters).
        filters: The parsed filter dict.
        query: The original user query.

    Returns:
        Dict with keys: empty, total, count_unit, date_range, by_year, top_types,
        by_category, monthly, top_locations. _setup() adds "flags".
    """
    if df.empty:
        return {"empty": True}

    use_incidents = filters.get("count_unit") == "incident" and "incident_id" in df.columns
    count_unit = "incident" if use_incidents else "record"

    ctx: dict = {
        "empty": False,
        "count_unit": count_unit,
        "total": int(df["incident_id"].nunique()) if use_incidents else len(df),
        "log_entries": len(df),
    }

    if df["Date"].notna().any():
        ctx["date_range"] = (
            str(df["Date"].min().date()),
            str(df["Date"].max().date()),
        )

    if df["Year"].nunique() > 1:
        if use_incidents:
            by_year = (
                df.groupby("Year", observed=True)["incident_id"]
                .nunique()
                .sort_index()
                .reset_index(name="count")
            )
        else:
            by_year = (
                df.groupby("Year", observed=True)
                .size()
                .sort_index()
                .reset_index(name="count")
            )
        ctx["by_year"] = [
            (int(r["Year"]), int(r["count"])) for _, r in by_year.iterrows()
        ]

    if "Type" in df.columns:
        top_types = _grouped_count(df, "Type", use_incidents).head(TOP_TYPES)
        ctx["top_types"] = list(top_types.items())
        # Every incident type code belongs to exactly one category in the data;
        # the charts show it next to the code, so no code meanings are guessed.
        ctx["type_categories"] = (
            df[df["Type"].isin(top_types.index)].groupby("Type")["category"].first().to_dict()
        )

    if "category" in df.columns and df["category"].nunique() > 1:
        ctx["by_category"] = list(
            _grouped_count(df, "category", use_incidents).head(TOP_CATEGORIES).items()
        )


    group_by = filters.get("group_by")
    if group_by == "month" and df["Date"].notna().any():
        if use_incidents:
            monthly = (
                df.set_index("Date").resample("ME")["incident_id"]
                .nunique()
                .reset_index(name="count")
            )
        else:
            monthly = df.set_index("Date").resample("ME").size().reset_index(name="count")
        monthly["period"] = monthly["Date"].dt.to_period("M").astype(str)
        ctx["monthly"] = [(r["period"], int(r["count"])) for _, r in monthly.iterrows()]

    # Street level only — rows with no street name left after normalising are skipped
    n = TOP_STREETS_LOCATION if group_by == "location" else TOP_STREETS
    streets = df[df["Street"] != ""]
    if not streets.empty:
        ctx["top_locations"] = list(_grouped_count(streets, "Street", use_incidents).head(n).items())

    return ctx


def _context_to_string(ctx: dict) -> str:
    """Serialize the context dict to a compact string for the synthesis prompt.

    Uses single-line sections (e.g. "BY YEAR: 2021=450, 2022=523") instead of
    multi-line indented blocks to reduce token count while keeping the data
    fully readable by the model.
    """
    if ctx.get("empty"):
        return "No records matched the query filters."

    total_label = "INCIDENTS" if ctx.get("count_unit") == "incident" else "RECORDS"
    lines = [f"TOTAL {total_label}: {ctx['total']:,}"]
    if ctx.get("count_unit") == "incident" and ctx.get("log_entries", ctx["total"]) != ctx["total"]:
        lines[0] += f" (from {ctx['log_entries']:,} log entries; one incident can list several people)"

    if "date_range" in ctx:
        lines.append(f"DATES: {ctx['date_range'][0]} to {ctx['date_range'][1]}")

    if ctx.get("by_year"):
        lines.append("BY YEAR: " + ", ".join(f"{y}={c:,}" for y, c in ctx["by_year"]))

    if ctx.get("top_types"):
        lines.append(
            f"TOP {len(ctx['top_types'])} TYPES (partial list): "
            + ", ".join(f"{str(t).upper()}={c:,}" for t, c in ctx["top_types"])
        )

    if ctx.get("by_category"):
        lines.append(
            f"TOP {len(ctx['by_category'])} CATEGORIES (partial list): "
            + ", ".join(
                f"{str(cat).title()}={cnt:,}" for cat, cnt in ctx["by_category"]
            )
        )

    if ctx.get("flags"):
        lines.append(
            "ARRESTS, WARRANTS, SEVERITY: "
            + " ".join(flag_sentences(ctx["flags"], ctx.get("count_unit", "record")))
        )

    if ctx.get("monthly"):
        lines.append("MONTHLY: " + ", ".join(f"{p}={c:,}" for p, c in ctx["monthly"]))

    if ctx.get("top_locations"):
        lines.append(
            "TOP STREETS (street level, house numbers removed): "
            + ", ".join(f"{loc.title()}={cnt:,}" for loc, cnt in ctx["top_locations"])
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Plain-English filter description
# ---------------------------------------------------------------------------


def _title_case(text: str) -> str:
    """'medical and welfare assistance' -> 'Medical and Welfare Assistance'."""
    return " ".join(
        w if w in ("and", "of") else w[:1].upper() + w[1:] for w in str(text).split()
    )


def _years_text(years) -> str:
    ys = sorted({int(y) for y in years})
    if len(ys) == 1:
        return f"Year: {ys[0]}"
    if ys == list(range(ys[0], ys[-1] + 1)):
        return f"Years: {ys[0]}–{ys[-1]}"
    return "Years: " + ", ".join(str(y) for y in ys)


def describe_filters(filters: dict) -> str:
    """The filters the AI chose, in plain English, e.g.
    'Year: 2024 · Category: Medical and Welfare Assistance'. Shown under each
    answer and sent to Gemini, so both describe the total the same way."""
    f = filters or {}
    parts = []
    if f.get("years"):
        parts.append(_years_text(f["years"]))
    if f.get("date_start") and f.get("date_end"):
        parts.append(f"Dates: {f['date_start']} to {f['date_end']}")
    elif f.get("date_start"):
        parts.append(f"From: {f['date_start']}")
    elif f.get("date_end"):
        parts.append(f"Until: {f['date_end']}")
    if f.get("categories"):
        label = "Category" if len(f["categories"]) == 1 else "Categories"
        parts.append(
            f"{label}: " + ", ".join(_title_case(str(c).lower()) for c in f["categories"])
        )
    if f.get("incident_types"):
        parts.append(
            "Incident type: " + ", ".join(str(t).upper() for t in f["incident_types"])
        )
    if f.get("location_keyword"):
        parts.append(f"Street: {_title_case(f['location_keyword'])}")
    for key, label in [
        ("arrested", "Arrest"),
        ("has_warrant", "Warrant"),
        ("is_misdemeanor", "Misdemeanor"),
    ]:
        if f.get(key) is True or f.get(key) is False:
            parts.append(f"{label}: {'yes' if f[key] else 'no'}")
    if f.get("crime_severity"):
        parts.append(f"Severity: {str(f['crime_severity']).lower()}")
    if f.get("group_by"):
        group = {"location": "street", "type": "incident type"}.get(
            f["group_by"], f["group_by"]
        )
        parts.append(f"Grouped by: {group}")
    return " · ".join(parts) if parts else "None (all records, 2018–2024)"


# ---------------------------------------------------------------------------
# Synthesis prompt
# ---------------------------------------------------------------------------

# Per-query portion only — rules and persona live in _SYNTHESIS_SYSTEM.
_SYNTHESIS_PROMPT = """\
DATA (every number below was counted by code):
FILTERS: {filters}
{context}

Q: {question}

A:"""


# ---------------------------------------------------------------------------
# Code generation — produce the actual pandas code that ran
# ---------------------------------------------------------------------------


def _generate_code(
    filters: dict, csv_path: str, group_by: Optional[str], topics=()
) -> str:
    """Return a Python code string showing the exact pandas operations that ran.

    The generated code mirrors _load_data(), _apply_filters() and _build_context()
    exactly — it is derived from the parsed filters, not guessed by an LLM. It must
    run unchanged on Python 3.9+: keep f-string expressions free of backslashes and
    of the quote character that encloses the f-string.

    Args:
        filters: Parsed filter dict from _parse_query.
        csv_path: Path to the CSV that was queried. When it is the default dataset,
                  the code reads the public copy (PUBLIC_CSV_URL) instead.
        group_by: The group_by field from filters.
        topics: Arrest/warrant/misdemeanor/severity topics whose sentences the UI
                shows (see _flag_topics); the code prints the same counts.

    Returns:
        A Python source string the user can read and run themselves.
    """
    is_default = Path(csv_path).resolve() == Path(CSV_PATH).resolve()
    source = PUBLIC_CSV_URL if is_default else str(csv_path)

    lines = [
        "import pandas as pd",
        "",
        "# Public copy of the dataset this tool uses (about 65 MB)" if is_default else "# Dataset",
        f"df = pd.read_csv({source!r}, dtype=str, keep_default_na=False)",
        'df["Date"] = pd.to_datetime(df["Date"], errors="coerce")',
        'df["Year"] = pd.to_numeric(df["Year"], errors="coerce")',
        "",
        "# Lowercase text columns for case-insensitive filtering",
        'for col in ["Type", "category", "crime_severity", "Arrested", "Location"]:',
        "    df[col] = df[col].str.lower().str.strip()",
        'for col in ["has_warrant", "is_misdemeanor"]:',
        '    df[col] = df[col].map({"True": True, "False": False})',
        "",
    ]

    # street_name() goes just before "# Top streets", so the filters and totals
    # come right after loading, unless the street filter needs it first. After the
    # filters, df is a slice: .assign avoids pandas' SettingWithCopyWarning.
    street_filter = bool(filters.get("location_keyword"))
    street_block = [
        "# Street level only: house numbers and apartment/unit/floor details removed",
        *inspect.getsource(street_name).splitlines(),
        "",
        'df["Street"] = df["Location"].map(street_name)'
        if street_filter
        else 'df = df.assign(Street=df["Location"].map(street_name))',
        "",
    ]
    if street_filter:
        lines.extend(street_block)

    filter_lines = []

    if filters.get("years"):
        years = [float(y) for y in filters["years"]]
        filter_lines.append(f'df = df[df["Year"].isin({years!r})]')

    if filters.get("date_start"):
        filter_lines.append(
            f'df = df[df["Date"] >= pd.to_datetime({str(filters["date_start"])!r})]'
        )
    if filters.get("date_end"):
        filter_lines.append(
            f'df = df[df["Date"] <= pd.to_datetime({str(filters["date_end"])!r})]'
        )

    if filters.get("categories"):
        cats = [c.lower().strip() for c in filters["categories"]]
        filter_lines.append(f'df = df[df["category"].isin({cats!r})]')

    if filters.get("incident_types"):
        types = [t.lower().strip() for t in filters["incident_types"]]
        filter_lines.append(f'df = df[df["Type"].isin({types!r})]')

    if filters.get("location_keyword"):
        kw = _street_keyword(filters["location_keyword"])
        filter_lines.append(f'df = df[df["Street"].str.contains({kw!r}, regex=False)]')

    n_before_flag_filters = len(filter_lines)
    if filters.get("arrested") is True:
        filter_lines.append('df = df[df["Arrested"] == "yes"]')
    elif filters.get("arrested") is False:
        filter_lines.append('df = df[df["Arrested"] == "no"]')

    if filters.get("has_warrant") is True:
        filter_lines.append('df = df[df["has_warrant"] == True]')
    elif filters.get("has_warrant") is False:
        filter_lines.append('df = df[df["has_warrant"] == False]')

    if filters.get("is_misdemeanor") is True:
        filter_lines.append('df = df[df["is_misdemeanor"] == True]')
    elif filters.get("is_misdemeanor") is False:
        filter_lines.append('df = df[df["is_misdemeanor"] == False]')

    if filters.get("crime_severity"):
        sev = filters["crime_severity"].lower().strip()
        filter_lines.append(f'df = df[df["crime_severity"] == {sev!r}]')

    flag_frame = "df"
    if topics and len(filter_lines) > n_before_flag_filters:
        flag_frame = "base"
        filter_lines.insert(
            n_before_flag_filters,
            "base = df  # rows before the arrest/warrant/misdemeanor/severity filters",
        )

    if filter_lines:
        lines.append("# Filter")
        lines.extend(filter_lines)
    else:
        lines.append("# No filters — using full dataset")
    lines.append("")

    use_incidents = filters.get("count_unit") == "incident"

    # The first total printed is the count shown in the UI.
    incidents_line = "print(f\"Matching incidents: {df['incident_id'].nunique():,}\")"
    entries_line = 'print(f"Matching log entries: {len(df):,}")'
    lines.append("# Totals (one incident can have several log entries, one per person arrested)")
    lines.extend([incidents_line, entries_line] if use_incidents else [entries_line, incidents_line])
    lines.append("")

    def ranked(col: str, n: int) -> str:
        if use_incidents:
            return (
                f'print(df.groupby("{col}")["incident_id"].nunique()'
                f".sort_values(ascending=False).head({n}))"
            )
        return f'print(df["{col}"].value_counts().head({n}))'

    lines.append("# Top incident types")
    lines.append(ranked("Type", TOP_TYPES))
    lines.append("")
    lines.append("# By category")
    lines.append(ranked("category", TOP_CATEGORIES))
    lines.append("")
    lines.append("# By year")
    if use_incidents:
        lines.append('print(df.groupby("Year")["incident_id"].nunique().sort_index())')
    else:
        lines.append('print(df.groupby("Year").size().sort_index())')
    lines.append("")
    if group_by == "month":
        lines.append("# By month")
        if use_incidents:
            lines.append('print(df.set_index("Date").resample("ME")["incident_id"].nunique())')
        else:
            lines.append('print(df.set_index("Date").resample("ME").size())')
        lines.append("")
    if not street_filter:
        lines.extend(street_block)
    lines.append("# Top streets")
    n_streets = TOP_STREETS_LOCATION if group_by == "location" else TOP_STREETS
    lines.extend(_street_count_lines(use_incidents, n_streets))

    if topics:
        lines.append("")
        lines.extend(_flag_count_lines(use_incidents, topics, flag_frame))

    return "\n".join(lines)


def _flag_count_lines(use_incidents: bool, topics, frame: str = "df") -> list:
    """Generated-code lines that print the counts behind flag_sentences(),
    taken from `frame` (the rows before the flag filters, when there are any)."""
    unit = "incidents" if use_incidents else "log entries"

    def count(rows: str) -> str:
        return f"{rows}['incident_id'].nunique()" if use_incidents else f"len({rows})"

    lines = []
    if frame != "df":
        lines += [
            "# The sentences count from the rows before the arrest/warrant/severity filters",
            f'print(f"{unit.capitalize()} before those filters: {{{count(frame)}:,}}")',
        ]
    if {"arrest", "warrant", "misdemeanor"} & set(topics):
        lines += [
            "# Arrests (warrant and misdemeanor flags are recorded only for arrests)",
            f'arrests = {frame}[{frame}["Arrested"] == "yes"]',
            f'print(f"{unit.capitalize()} with an arrest: {{{count("arrests")}:,}}")',
        ]
        for key, col, what in (
            ("warrant", "has_warrant", "a warrant"),
            ("misdemeanor", "is_misdemeanor", "a misdemeanor charge"),
        ):
            if key in topics:
                with_flag = count(f"arrests[arrests['{col}'] == True]")
                unrecorded = f"{count('arrests')} - {count(f'arrests[arrests[{col!r}].notna()]')}"
                lines += [
                    f'print(f"  of those, with {what}: {{{with_flag}:,}}")',
                    f'print(f"  of those, {key} not recorded: {{{unrecorded}:,}}")',
                ]
    if "severity" in topics:
        serious_rows = f"{frame}[{frame}['crime_severity'] == 'serious']"
        lines += [
            "# Severity",
            f'print(f"{unit.capitalize()} classified as serious: '
            f"{{{count(serious_rows)}:,}}\")",
        ]
    return lines


def _street_count_lines(use_incidents: bool, n: int) -> list:
    """Generated-code lines that rank streets exactly as _build_context does."""
    streets = 'df[df["Street"] != ""]'
    if use_incidents:
        return [
            f'print({streets}.groupby("Street")["incident_id"].nunique()'
            f".sort_values(ascending=False).head({n}))"
        ]
    return [f'print({streets}["Street"].value_counts().head({n}))']


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def _setup(
    query: str,
    csv_path: Optional[Path],
    verbose_filters: bool,
):
    """Shared setup for ask() and ask_stream(): load data, parse filters, build context.

    Returns:
        (pro_model, prompt, metadata)
    """
    if csv_path is None:
        csv_path = CSV_PATH

    fast_model, pro_model = _get_models()

    df = _load_data(str(csv_path))
    filters = _parse_query(query, fast_model)
    if filters.get("location_keyword"):
        # Street level only, also in what the UI shows as the AI's chosen filter
        filters["location_keyword"] = _street_keyword(filters["location_keyword"])
    logger.info("Parsed filters: %s", filters)

    filter_warnings = _validate_filters(filters)

    df_filtered = _apply_filters(df, filters)
    ctx = _build_context(df_filtered, filters, query)
    if not ctx.get("empty"):
        flag_base = (
            _apply_filters(df, {**filters, **dict.fromkeys(_FLAG_FILTERS)})
            if any(filters.get(k) is not None for k in _FLAG_FILTERS)
            else df_filtered
        )
        ctx["flags"] = _flag_counts(flag_base, ctx["count_unit"] == "incident")
    context_str = _context_to_string(ctx)

    prompt = _SYNTHESIS_PROMPT.format(
        filters=describe_filters(filters),
        context=context_str,
        question=query,
    )
    topics = [] if ctx.get("empty") else _flag_topics(query, filters)
    pandas_code = _generate_code(filters, str(csv_path), filters.get("group_by"), topics)

    use_incidents = filters.get("count_unit") == "incident" and "incident_id" in df.columns
    count_unit = "incident" if use_incidents else "record"
    metadata = {
        "record_count": len(df_filtered),  # log entries (rows)
        "incident_count": (
            int(df_filtered["incident_id"].nunique())
            if "incident_id" in df_filtered.columns
            else len(df_filtered)
        ),
        "count_unit": count_unit,
        # "How it was counted": the count after each filter, and Excel steps that
        # reproduce it
        "count_steps": count_steps(df, filters, count_unit),
        "spreadsheet_steps": spreadsheet_steps(df, filters, count_unit),
        "data_summary": ctx,
        "pandas_code": pandas_code,
        "filter_warnings": filter_warnings,
        # Plain-sentence arrest/warrant/misdemeanor/severity counts — only when
        # the question is about one of those
        "flag_sentences": (
            flag_sentences(ctx["flags"], ctx["count_unit"], topics) if topics else []
        ),
    }
    if verbose_filters:
        metadata["filters"] = filters

    return pro_model, prompt, metadata


def ask(
    query: str,
    csv_path: Optional[Path] = None,
    *,
    verbose_filters: bool = False,
) -> dict:
    """Run a natural language query against the Lawrence PD incident CSV.

    Returns:
        {
            "answer": str,            # Gemini-synthesized answer
            "record_count": int,      # number of records that matched filters
            "filters": dict,          # parsed filters (if verbose_filters=True)
            "data_summary": dict,     # the aggregated context sent to Gemini
            "pandas_code": str,       # exact pandas code that ran
        }
    """
    pro_model, prompt, metadata = _setup(query, csv_path, verbose_filters)

    response = pro_model.generate_content(prompt)
    answer = (
        response.text.strip()
        if response.text
        else ("The available records don't contain enough information to answer this.")
    )

    return {"answer": answer, **metadata}


def ask_stream(
    query: str,
    csv_path: Optional[Path] = None,
    *,
    verbose_filters: bool = False,
):
    """Like ask(), but streams the Gemini synthesis step token by token.

    All sync work (CSV load, filter parsing, pandas filtering, context building)
    completes before the stream starts, so the spinner can be dismissed and the
    answer can start appearing immediately.

    Returns:
        tuple[dict, Generator[str, None, None]]
        - metadata: record_count, data_summary, pandas_code (and filters if verbose)
        - stream: generator that yields text chunks from Gemini
    """
    pro_model, prompt, metadata = _setup(query, csv_path, verbose_filters)

    def _stream():
        response = pro_model.generate_content(prompt, stream=True)
        for chunk in response:
            if chunk.text:
                yield chunk.text

    return metadata, _stream()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m rag.pandas_pipeline",
        description="Query Lawrence PD incident data with natural language.",
    )
    parser.add_argument("query", help="Natural language question")
    parser.add_argument("--csv", default=None, help="Path to incident CSV file")
    parser.add_argument(
        "--filters",
        action="store_true",
        help="Print the parsed filters alongside the answer",
    )
    parser.add_argument(
        "--json",
        dest="output_json",
        action="store_true",
        help="Output full result as JSON",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv) if args.csv else None
    result = ask(args.query, csv_path, verbose_filters=True)

    if args.output_json:
        print(json.dumps(result, indent=2))
        return

    print(f"\n=== ANSWER ({result['record_count']:,} records matched) ===")
    print(result["answer"])

    if args.filters:
        print("\n=== PARSED FILTERS ===")
        print(json.dumps(result.get("filters", {}), indent=2))

    print("\n=== DATA SUMMARY ===")
    print(result["data_summary"])


if __name__ == "__main__":
    main()
