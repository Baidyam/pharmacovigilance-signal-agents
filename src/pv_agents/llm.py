"""Chat models for the agents, reached through OpenRouter.

OpenRouter speaks the OpenAI API, so LangChain's ``ChatOpenAI`` works with a
different base URL. One key then reaches models from many providers, and the
model for each role is a setting, not code.

The key is read from the environment and never logged or printed.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from pv_agents import config


class MissingApiKey(RuntimeError):
    pass


def get_model(role: str, *, temperature: float = 0.0, max_tokens: int = 4096) -> ChatOpenAI:
    """The chat model for an agent role ("specialist", "critic" or "writer")."""
    key = config.openrouter_api_key()
    if not key:
        raise MissingApiKey("OPENROUTER_API_KEY is not set. Add it to .env (see .env.example).")
    return ChatOpenAI(
        model=config.model_for(role),
        api_key=SecretStr(key),
        base_url=config.openrouter_base_url(),
        temperature=temperature,  # 0: the same evidence should give the same answer
        max_tokens=max_tokens,
        timeout=120,
        max_retries=2,
        # Ask OpenRouter to report each call's real cost in the usage block
        extra_body={"usage": {"include": True}},
        default_headers={"X-Title": "pv-signal-agents"},
    )


def model_factory(overrides: dict[str, str] | None = None):
    """A function from agent name to chat model, one shared model per role.

    The writer and critic have their own roles; every other agent is a specialist.
    ``overrides`` maps a role to a model id, for experiments (e.g. a stronger critic).
    """
    overrides = overrides or {}
    cache: dict[str, ChatOpenAI] = {}

    def model_for(agent: str) -> ChatOpenAI:
        role = agent if agent in ("writer", "critic") else "specialist"
        if role not in cache:
            model = get_model(role)
            if role in overrides:
                model = model.model_copy(update={"model_name": overrides[role]})
            cache[role] = model
        return cache[role]

    return model_for


def usage_of(message: AIMessage) -> dict[str, Any]:
    """Tokens and cost of one model reply, as reported by OpenRouter."""
    usage = (message.response_metadata or {}).get("token_usage") or {}
    meta = message.usage_metadata or {}
    return {
        "model": (message.response_metadata or {}).get("model_name"),
        "input_tokens": meta.get("input_tokens", usage.get("prompt_tokens", 0)),
        "output_tokens": meta.get("output_tokens", usage.get("completion_tokens", 0)),
        "cost_usd": float(usage.get("cost") or 0.0),
    }
