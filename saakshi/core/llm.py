"""Shared Gemini access through google-genai (Vertex AI on Cloud Run, ADC locally)."""

from __future__ import annotations

import os
from functools import lru_cache

# Vertex sometimes rejects a call that succeeds moments later (429/5xx, and 403 "eligible paid
# billing account" on free-trial billing accounts). Retry with exponential backoff.
RETRY_STATUS = [403, 408, 429, 500, 502, 503, 504]


def retry_options():
    from google.genai import types

    return types.HttpRetryOptions(attempts=int(os.environ.get("GEMINI_RETRY_ATTEMPTS", "6")),
                                  initial_delay=1.0, max_delay=10.0, exp_base=2.0, jitter=0.5,
                                  http_status_codes=RETRY_STATUS)


def llm_configured() -> bool:
    """True when we can call Gemini: Vertex AI (project set) or an API key."""
    if os.environ.get("SAAKSHI_DISABLE_LLM", "").lower() in ("1", "true", "yes"):
        return False
    if not os.environ.get("GEMINI_MODEL"):
        return False
    vertex = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true", "yes")
    return bool(os.environ.get("GOOGLE_CLOUD_PROJECT")) if vertex else bool(
        os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"))


def model_name() -> str:
    name = os.environ.get("GEMINI_MODEL")
    if not name:
        raise RuntimeError("GEMINI_MODEL is not set. Pin a current Gemini model ID in .env.")
    return name


@lru_cache(maxsize=1)
def client():
    from google import genai
    from google.genai import types

    # reads GOOGLE_GENAI_USE_VERTEXAI / GOOGLE_CLOUD_PROJECT / GOOGLE_CLOUD_LOCATION
    return genai.Client(http_options=types.HttpOptions(retry_options=retry_options()))


def agent_model():
    """ADK model object for the demo agents, with the same retry policy."""
    from google.adk.models import Gemini

    name = os.environ.get("AGENT_MODEL") or os.environ.get("GEMINI_MODEL", "")
    return Gemini(model=name, retry_options=retry_options())
