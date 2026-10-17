"""Configuration, read from the environment."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

# override=True: the shell may already carry unrelated AZURE_* vars, and .env must win.
load_dotenv(override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)

ROOT = Path(__file__).resolve().parent.parent

DOCUMENTS_DIR = ROOT / "documents"
OUTPUT_DIR = ROOT / "output"
CACHE_DIR = ROOT / ".cache"

# The endpoint is the Foundry OpenAI-compatible route, so the plain OpenAI client
# is used with base_url rather than the AzureOpenAI client.
AZURE_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
AZURE_API_KEY = os.getenv("AZURE_OPENAI_API_KEY")
AZURE_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT")

# json_mode works on every model in the catalogue. native is OpenAI models only.
EXTRACTION_STRATEGY = os.getenv("EXTRACTION_STRATEGY", "json_mode")
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "16000"))
MAX_RETRIES = 2

# Below this a classification is not trusted and the model is asked instead.
CLASSIFY_THRESHOLD = 0.70

# Below this a rate is not a match, and the line is left unresolved.
MATCH_THRESHOLD = 0.62

CURRENCY = "USD"


def llm_configured() -> bool:
    """Whether endpoint, key and deployment are all set."""
    return all([AZURE_ENDPOINT, AZURE_API_KEY, AZURE_DEPLOYMENT])
