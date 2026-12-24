"""
config.py — Configuration for the Lawrence PD pandas pipeline.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(
    Path(__file__).parent.parent / ".env", override=True
)  # must be before any os.getenv() calls

import vertexai
from google.oauth2 import service_account

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

BASE_DIR: Path = Path(__file__).parent.parent

# Primary dataset — checkpoint16 (2018–2024, warrant/misdemeanor flags,
# charges/identifying columns dropped, incident_id/row_id added)
CSV_PATH: Path = BASE_DIR / "checkpoint16_no_charges.csv"

# Public copy of the same file — the "Code that ran" panel reads this so anyone
# can run the code without access to the server.
PUBLIC_CSV_URL: str = (
    "https://raw.githubusercontent.com/pandeyrb/gatewayinitiative-lawrencepd-combined"
    "/main/checkpoint16_no_charges.csv"
)

# ---------------------------------------------------------------------------
# Vertex AI / Gemini models
# ---------------------------------------------------------------------------

GOOGLE_CLOUD_PROJECT: str = os.getenv(
    "GOOGLE_CLOUD_PROJECT", "lawrence-police-daily-logs"
)
VERTEX_LOCATION: str = "us-central1"

# Answer synthesis — strong instruction following for grounded civic answers
GEMINI_MODEL: str = "gemini-2.5-flash"

# Query parsing — JSON filter extraction, speed over power
GEMINI_FAST_MODEL: str = (
    "gemini-2.5-flash"  # update when flash-lite is available on Vertex
)

GEMINI_TEMPERATURE: float = 0.0

# ---------------------------------------------------------------------------
# Vertex AI initialisation
# ---------------------------------------------------------------------------


def init_vertex() -> None:
    """Initialise the Vertex AI SDK.

    Checks for credentials in this order:
      1. Streamlit secrets (production on Streamlit Cloud)
      2. GOOGLE_APPLICATION_CREDENTIALS env var (local dev via JSON key file)

    Raises:
        EnvironmentError: if neither credential source is found.
    """
    # print("DEBUG key_path:", os.getenv("GOOGLE_APPLICATION_CREDENTIALS"))
    # print("DEBUG project:", os.getenv("GOOGLE_CLOUD_PROJECT"))

    credentials = None

    # --- Streamlit Cloud path ---
    try:
        import streamlit as st

        if "gcp_service_account" in st.secrets:
            credentials = service_account.Credentials.from_service_account_info(
                st.secrets["gcp_service_account"],
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
    except Exception:
        pass  # Not running in Streamlit — fall through to local path

    # --- Local dev path ---
    # if credentials is None:
    #     key_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    #     print("DEBUG key_path value:", key_path)
    #     print("DEBUG file exists:", Path(key_path).exists() if key_path else False)
    #     if key_path and Path(key_path).exists():
    #         credentials = service_account.Credentials.from_service_account_file(
    #             key_path,
    #             scopes=["https://www.googleapis.com/auth/cloud-platform"],
    #         )

    # if credentials is None:
    #     raise EnvironmentError(
    #         "No Vertex AI credentials found. "
    #         "Set GOOGLE_APPLICATION_CREDENTIALS in your .env file (local) "
    #         "or add gcp_service_account to Streamlit secrets (production)."
    #     )
    if credentials is None:
        import json

        gcp_json = os.getenv("GCP_SERVICE_ACCOUNT_JSON")
        print("DEBUG GCP_JSON present:", bool(gcp_json))
        print("DEBUG GCP_JSON start:", gcp_json[:50] if gcp_json else "NONE")
        try:
            if gcp_json:
                json.loads(gcp_json)
                print("DEBUG JSON parse: OK")
        except Exception as e:
            print("DEBUG JSON parse error:", e)
        if gcp_json:
            credentials = service_account.Credentials.from_service_account_info(
                json.loads(gcp_json),
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )

    if credentials is None:
        key_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
        if key_path and Path(key_path).exists():
            credentials = service_account.Credentials.from_service_account_file(
                key_path,
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )

    if credentials is None:
        raise EnvironmentError(
            "No Vertex AI credentials found. "
            "Set GOOGLE_APPLICATION_CREDENTIALS in your .env file (local) "
            "or add gcp_service_account to Streamlit secrets (production)."
        )

    vertexai.init(
        project=GOOGLE_CLOUD_PROJECT,
        location=VERTEX_LOCATION,
        credentials=credentials,
    )

    vertexai.init(
        project=GOOGLE_CLOUD_PROJECT,
        location=VERTEX_LOCATION,
        credentials=credentials,
    )
