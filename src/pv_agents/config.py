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


# --- Language models (OpenRouter) -------------------------------------------

DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
# The evaluation judge is from a different model family on purpose, so it does
# not grade text written by its own kind. It is not affected by MODEL_DEFAULT.
DEFAULT_JUDGE_MODEL = "openai/gpt-5.4-mini"
MODEL_ROLES = ("specialist", "critic", "writer", "judge")


def openrouter_api_key() -> str | None:
    return _get("OPENROUTER_API_KEY")


def openrouter_base_url() -> str:
    return _get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1"


def model_for(role: str) -> str:
    """Model id for an agent role: MODEL_<ROLE>, else MODEL_DEFAULT, else Haiku."""
    if role not in MODEL_ROLES:
        raise ValueError(f"unknown model role {role!r}; expected one of {MODEL_ROLES}")
    if role == "judge":
        return _get("MODEL_JUDGE") or DEFAULT_JUDGE_MODEL
    return _get(f"MODEL_{role.upper()}") or _get("MODEL_DEFAULT") or DEFAULT_MODEL


def max_cost_usd() -> float:
    """Spending cap for one assessment run, in US dollars."""
    return float(_get("PV_MAX_COST_USD") or 0.10)
