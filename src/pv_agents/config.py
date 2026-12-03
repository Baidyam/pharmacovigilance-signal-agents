"""Settings read from environment variables, with an optional local .env file."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_env() -> None:
    """Load .env from PV_ENV_FILE, else the working directory, else the project root.

    An MCP client such as Claude Desktop starts the server from its own folder,
    so the working directory alone would miss the project's .env.
    """
    explicit = os.environ.get("PV_ENV_FILE")
    if explicit:
        load_dotenv(explicit)
        return
    found = find_dotenv(usecwd=True)
    load_dotenv(found or PROJECT_ROOT / ".env")


_load_env()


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
