"""
pandas_pipeline.py — Pandas-first query pipeline for Lawrence PD incident data.

No vector store or embeddings needed. Flow:

  1. Gemini parses the natural language query into structured JSON filters.
  2. Pandas applies those filters to the CSV (in-memory, milliseconds).
  3. Aggregations (top types, counts by year, sample rows) are built into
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
3. If data is empty: "The available records don't contain enough information to answer this."
4. Do not infer trends not directly shown in the data.
5. Plain language — audience is residents, not law enforcement."""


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

    if filters.get("years"):
        mask &= df["Year"].isin([float(y) for y in filters["years"]])

    if filters.get("date_start"):
        mask &= df["Date"] >= pd.to_datetime(filters["date_start"])

    if filters.get("date_end"):
        mask &= df["Date"] <= pd.to_datetime(filters["date_end"])

    if filters.get("categories"):
        cats = [c.lower().strip() for c in filters["categories"]]
        mask &= df["category"].isin(cats)

    if filters.get("incident_types"):
        types = [t.lower().strip() for t in filters["incident_types"]]
        mask &= df["Type"].isin(types)

    if filters.get("location_keyword"):
        kw = filters["location_keyword"].lower().strip()
        loc_col = "Cleaned Location" if "cleaned location" in df.columns else "Location"
        mask &= df[loc_col].str.contains(kw, na=False)

    if filters.get("arrested") is True:
        mask &= df["Arrested"] == "yes"
    elif filters.get("arrested") is False:
        mask &= df["Arrested"] == "no"

    if filters.get("has_warrant") is True:
        mask &= df["has_warrant"] == True
    elif filters.get("has_warrant") is False:
        mask &= df["has_warrant"] == False

    if filters.get("is_misdemeanor") is True:
        mask &= df["is_misdemeanor"] == True
    elif filters.get("is_misdemeanor") is False:
        mask &= df["is_misdemeanor"] == False

    if filters.get("crime_severity"):
        mask &= df["crime_severity"] == filters["crime_severity"].lower().strip()

    return df[mask].copy()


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
        by_category, severity, arrests, has_warrant, is_misdemeanor,
        monthly, top_locations, sample_records.
    """
    if df.empty:
        return {"empty": True}

    use_incidents = filters.get("count_unit") == "incident" and "incident_id" in df.columns
    count_unit = "incident" if use_incidents else "record"

    ctx: dict = {
        "empty": False,
        "count_unit": count_unit,
        "total": int(df["incident_id"].nunique()) if use_incidents else len(df),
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
        ctx["top_types"] = list(_grouped_count(df, "Type", use_incidents).head(8).items())

    if "category" in df.columns and df["category"].nunique() > 1:
        ctx["by_category"] = list(_grouped_count(df, "category", use_incidents).head(6).items())

    if "crime_severity" in df.columns:
        ctx["severity"] = _grouped_count(df, "crime_severity", use_incidents).to_dict()

    if "Arrested" in df.columns:
        ctx["arrests"] = _grouped_count(df, "Arrested", use_incidents).to_dict()

    if "has_warrant" in df.columns and df["has_warrant"].notna().any():
        ctx["has_warrant"] = _grouped_count(df, "has_warrant", use_incidents).to_dict()

    if "is_misdemeanor" in df.columns and df["is_misdemeanor"].notna().any():
        ctx["is_misdemeanor"] = _grouped_count(df, "is_misdemeanor", use_incidents).to_dict()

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

    loc_col = "Cleaned Location" if "Cleaned Location" in df.columns else None
    if loc_col:
        n = 8 if group_by == "location" else 6
        ctx["top_locations"] = list(_grouped_count(df, loc_col, use_incidents).head(n).items())

    # Sample records: 5 rows, core fields only.
    sample_cols = ["Date", "Type", "Location", "Arrested", "category"]
    sample_cols = [c for c in sample_cols if c in df.columns]
    ctx["sample_records"] = [
        {c: str(row[c]) for c in sample_cols if str(row[c]) not in ("", "nan")}
        for _, row in df[sample_cols].head(5).iterrows()
    ]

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

    if "date_range" in ctx:
        lines.append(f"DATES: {ctx['date_range'][0]} to {ctx['date_range'][1]}")

    if ctx.get("by_year"):
        lines.append("BY YEAR: " + ", ".join(f"{y}={c:,}" for y, c in ctx["by_year"]))

    if ctx.get("top_types"):
        lines.append(
            "TYPES: "
            + ", ".join(f"{str(t).upper()}={c:,}" for t, c in ctx["top_types"])
        )

    if ctx.get("by_category"):
        lines.append(
            "CATEGORIES: "
            + ", ".join(
                f"{str(cat).title()}={cnt:,}" for cat, cnt in ctx["by_category"]
            )
        )

    if "severity" in ctx:
        lines.append(
            "SEVERITY: " + ", ".join(f"{k}={v:,}" for k, v in ctx["severity"].items())
        )

    if "arrests" in ctx:
        lines.append(
            "ARRESTS: " + ", ".join(f"{k}={v:,}" for k, v in ctx["arrests"].items())
        )

    if "has_warrant" in ctx:
        lines.append(
            "WARRANT: " + ", ".join(f"{k}={v:,}" for k, v in ctx["has_warrant"].items())
        )

    if "is_misdemeanor" in ctx:
        lines.append(
            "MISDEMEANOR: "
            + ", ".join(f"{k}={v:,}" for k, v in ctx["is_misdemeanor"].items())
        )

    if ctx.get("monthly"):
        lines.append("MONTHLY: " + ", ".join(f"{p}={c:,}" for p, c in ctx["monthly"]))

    if ctx.get("top_locations"):
        lines.append(
            "LOCATIONS: "
            + ", ".join(f"{loc}={cnt:,}" for loc, cnt in ctx["top_locations"])
        )

    if ctx.get("sample_records"):
        if ctx.get("count_unit") == "incident":
            lines.append("SAMPLE ROWS (individual arrest rows — the incident total above is deduplicated):")
        else:
            lines.append("SAMPLES:")
        for record in ctx["sample_records"]:
            lines.append("  " + " | ".join(f"{k}: {v}" for k, v in record.items()))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Synthesis prompt
# ---------------------------------------------------------------------------

# Per-query portion only — rules and persona live in _SYNTHESIS_SYSTEM.
_SYNTHESIS_PROMPT = """\
DATA ({record_count:,} matching records):
{context}

Q: {question}

A:"""


# ---------------------------------------------------------------------------
# Code generation — produce the actual pandas code that ran
# ---------------------------------------------------------------------------


def _generate_code(filters: dict, csv_path: str, group_by: Optional[str]) -> str:
    """Return a Python code string showing the exact pandas operations that ran.

    The generated code mirrors _apply_filters() and _build_context() exactly —
    it is derived from the parsed filters, not guessed by an LLM, so it is
    always accurate.

    Args:
        filters: Parsed filter dict from _parse_query.
        csv_path: Path to the CSV file (shown in the code as context).
        group_by: The group_by field from filters (drives which aggregations
                  are shown).

    Returns:
        A Python source string the user can read and run themselves.
    """
    lines = [
        "import pandas as pd",
        "",
        f'df = pd.read_csv("{csv_path}")',
        'df["Date"] = pd.to_datetime(df["Date"], errors="coerce")',
        'df["Year"] = pd.to_numeric(df["Year"], errors="coerce")',
        "",
        "# Lowercase string columns for case-insensitive filtering",
        'for col in ["Type", "category", "crime_severity", "Arrested", "Location"]:',
        "    df[col] = df[col].str.lower().str.strip()",
        "",
    ]

    filter_lines = []

    if filters.get("years"):
        years = [float(y) for y in filters["years"]]
        filter_lines.append(f'df = df[df["Year"].isin({years})]')

    if filters.get("date_start"):
        filter_lines.append(
            f'df = df[df["Date"] >= pd.to_datetime("{filters["date_start"]}")]'
        )
    if filters.get("date_end"):
        filter_lines.append(
            f'df = df[df["Date"] <= pd.to_datetime("{filters["date_end"]}")]'
        )

    if filters.get("categories"):
        cats = [c.lower().strip() for c in filters["categories"]]
        filter_lines.append(f'df = df[df["category"].isin({cats})]')

    if filters.get("incident_types"):
        types = [t.lower().strip() for t in filters["incident_types"]]
        filter_lines.append(f'df = df[df["Type"].isin({types})]')

    if filters.get("location_keyword"):
        kw = filters["location_keyword"].lower().strip()
        filter_lines.append(
            f'df = df[df["Cleaned Location"].str.contains("{kw}", na=False)]'
        )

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
        filter_lines.append(f'df = df[df["crime_severity"] == "{sev}"]')

    if filter_lines:
        lines.append("# Filter")
        lines.extend(filter_lines)
    else:
        lines.append("# No filters — using full dataset")
    lines.append("")

    # Aggregations
    use_incidents = filters.get("count_unit") == "incident"

    lines.append("# Aggregations")
    if use_incidents:
        lines.append('print(f"Total matching incidents: {df[\\"incident_id\\"].nunique():,}")')
    else:
        lines.append('print(f"Total matching records: {len(df):,}")')
    lines.append("")

    if group_by == "month":
        if use_incidents:
            lines.append('monthly = df.set_index("Date").resample("ME")["incident_id"].nunique()')
        else:
            lines.append('monthly = df.set_index("Date").resample("ME").size()')
        lines.append("print(monthly)")
    elif group_by == "location":
        if use_incidents:
            lines.append(
                'print(df.groupby("Cleaned Location")["incident_id"].nunique()'
                '.sort_values(ascending=False).head(10))'
            )
        else:
            lines.append('print(df["Cleaned Location"].value_counts().head(10))')
    else:
        lines.append("# Top incident types")
        if use_incidents:
            lines.append(
                'print(df.groupby("Type")["incident_id"].nunique()'
                '.sort_values(ascending=False).head(12))'
            )
        else:
            lines.append('print(df["Type"].value_counts().head(12))')
        lines.append("")
        lines.append("# By category")
        if use_incidents:
            lines.append(
                'print(df.groupby("category")["incident_id"].nunique()'
                '.sort_values(ascending=False).head(8))'
            )
        else:
            lines.append('print(df["category"].value_counts().head(8))')
        lines.append("")
        lines.append("# By year (if multi-year result)")
        if use_incidents:
            lines.append('print(df.groupby("Year")["incident_id"].nunique().sort_index())')
        else:
            lines.append('print(df.groupby("Year").size().sort_index())')
        lines.append("")
        lines.append("# Top locations")
        if use_incidents:
            lines.append(
                'print(df.groupby("Cleaned Location")["incident_id"].nunique()'
                '.sort_values(ascending=False).head(8))'
            )
        else:
            lines.append('print(df["Cleaned Location"].value_counts().head(8))')

    return "\n".join(lines)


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
    logger.info("Parsed filters: %s", filters)

    filter_warnings = _validate_filters(filters)

    df_filtered = _apply_filters(df, filters)
    ctx = _build_context(df_filtered, filters, query)
    context_str = _context_to_string(ctx)

    prompt = _SYNTHESIS_PROMPT.format(
        record_count=len(df_filtered),
        context=context_str,
        question=query,
    )
    pandas_code = _generate_code(filters, str(csv_path), filters.get("group_by"))

    metadata = {
        "record_count": len(df_filtered),
        "data_summary": ctx,
        "pandas_code": pandas_code,
        "filter_warnings": filter_warnings,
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
