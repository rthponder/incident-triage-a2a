import os

from google.adk.models.google_llm import Gemini
from google.genai import types


def get_model() -> Gemini:
    model_name = os.environ.get("MODEL_NAME", "gemini-3.5-flash-lite")
    return Gemini(
        model=model_name,
        retry_options=types.HttpRetryOptions(
            attempts=5,
            initial_delay=5,
            exp_base=2,
            http_status_codes=[429, 500, 503, 504],
        ),
    )