"""
rag — Lawrence PD Incident Q&A pipeline.

Public API:
    from rag.pandas_pipeline import ask
    result = ask("What were the most common incidents in 2023?")
    # returns {"answer": str, "record_count": int, "pandas_code": str, ...}
"""

from rag.pandas_pipeline import ask, ask_stream

__all__ = ["ask", "ask_stream"]
