"""Settings read from environment variables, with an optional local .env file."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))


def _get(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def openfda_api_key() -> str | None:
    return _get("OPENFDA_API_KEY")


def ncbi_api_key() -> str | None:
    return _get("NCBI_API_KEY")


def ncbi_email() -> str | None:
    return _get("NCBI_EMAIL")


def cache_dir() -> Path:
    # Default lives outside the project so a synced folder (OneDrive) never holds the cache
    configured = _get("PV_CACHE_DIR")
    return Path(configured) if configured else Path.home() / ".cache" / "pv-signal-agents"


def cache_ttl_days() -> float:
    return float(_get("PV_CACHE_TTL_DAYS") or 30)
