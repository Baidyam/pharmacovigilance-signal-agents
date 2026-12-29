"""Langfuse tracing: every run as one trace, with each agent, model call and tool call inside it.

Off unless ``LANGFUSE_PUBLIC_KEY`` and ``LANGFUSE_SECRET_KEY`` are set
(``LANGFUSE_BASE_URL`` picks the region; ``PV_TRACING=off`` turns it off with
keys present). When it is off, every helper here does nothing, so the agents
call them unconditionally.

A trace looks like this in Langfuse::

    assess dapagliflozin / Fournier's gangrene   (chain; tags: system, entrypoint)
      normalize_drug                               (tool)
      faers                                        (agent)
        faers llm                                  (generation: messages, tokens, cost)
        faers_disproportionality                   (tool: what the model saw)
        answer check                               (guardrail: why code rejected an answer)
      writer / critic ...

The local JSONL trace under ``runs/`` stays the audit record; Langfuse is for
browsing, comparing and scoring runs.
"""

from __future__ import annotations

import atexit
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langchain_core.messages import BaseMessage

from pv_agents import config  # noqa: F401 - config loads .env

log = logging.getLogger(__name__)

_client: Any = None
_failed = False
# Text sent to Langfuse per message is capped: a tool result can be 8,000 characters
MAX_MESSAGE_CHARS = 8000


def enabled() -> bool:
    if os.environ.get("PV_TRACING", "").strip().lower() in ("off", "0", "false", "no"):
        return False
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY", "").strip() and os.environ.get("LANGFUSE_SECRET_KEY", "").strip())


# The MCP SDK opens its own span around every tool call; ours already records it with the result
_SKIPPED_SCOPES = ("mcp-python-sdk",)


def _should_export(span: Any) -> bool:
    from langfuse.span_filter import is_default_export_span

    scope = span.instrumentation_scope.name if span.instrumentation_scope else ""
    return scope not in _SKIPPED_SCOPES and is_default_export_span(span)


def client() -> Any | None:
    """The Langfuse client, created on first use; None when tracing is off."""
    global _client, _failed
    if _client is not None or _failed or not enabled():
        return _client
    try:
        from langfuse import Langfuse

        from pv_agents import __version__

        # Keys and LANGFUSE_BASE_URL (or the older LANGFUSE_HOST) come from the environment
        _client = Langfuse(
            release=__version__,
            environment=os.environ.get("PV_ENVIRONMENT", "development"),
            should_export_span=_should_export,
        )
        atexit.register(flush)
    except Exception:  # noqa: BLE001 - tracing must never stop a run
        log.warning("Langfuse tracing could not start; continuing without it", exc_info=True)
        _failed = True
    return _client


def flush() -> None:
    """Send buffered spans now. Short CLI runs call this before exiting."""
    if _client is not None:
        try:
            _client.flush()
        except Exception:  # noqa: BLE001
            log.debug("Langfuse flush failed", exc_info=True)


class _Noop:
    """Stands in for a Langfuse observation when tracing is off."""

    def update(self, **_: Any) -> _Noop:
        return self


NOOP = _Noop()


@contextmanager
def observation(name: str, as_type: str = "span", **fields: Any) -> Iterator[Any]:
    """A Langfuse observation that is the parent of anything started inside the block.

    ``as_type``: span, agent, tool, chain, generation or guardrail. ``fields`` are
    Langfuse's own (input, output, metadata, model, usage_details, level...).
    An exception inside the block marks the observation as an error and is re-raised.
    """
    lf = client()
    if lf is None:
        yield NOOP
        return
    try:
        cm = lf.start_as_current_observation(name=name, as_type=as_type, **fields)
        obs = cm.__enter__()
    except Exception:  # noqa: BLE001
        log.debug("could not start Langfuse observation %s", name, exc_info=True)
        yield NOOP
        return
    try:
        yield obs
    except BaseException as exc:
        _safe_update(obs, level="ERROR", status_message=f"{type(exc).__name__}: {exc}"[:500])
        cm.__exit__(type(exc), exc, exc.__traceback__)
        raise
    else:
        cm.__exit__(None, None, None)


@contextmanager
def run(name: str, *, tags: list[str], metadata: dict[str, Any], input: Any) -> Iterator[Any]:
    """The root of one assessment's trace. Tags and metadata apply to the whole trace."""
    lf = client()
    if lf is None:
        yield NOOP
        return
    try:
        from langfuse import propagate_attributes

        attributes = propagate_attributes(trace_name=name, tags=tags,
                                          metadata={k: str(v) for k, v in metadata.items()})
        attributes.__enter__()
    except Exception:  # noqa: BLE001
        log.debug("could not set Langfuse trace attributes", exc_info=True)
        attributes = None
    try:
        with observation(name, "chain", input=input, metadata=metadata) as root:
            yield root
    finally:
        if attributes is not None:
            attributes.__exit__(None, None, None)


def update(obs: Any, **fields: Any) -> None:
    _safe_update(obs, **fields)


def _safe_update(obs: Any, **fields: Any) -> None:
    try:
        obs.update(**fields)
    except Exception:  # noqa: BLE001
        log.debug("Langfuse update failed", exc_info=True)


def guardrail(name: str, *, passed: bool, input: Any, output: Any) -> None:
    """Record a code check (citations, schema, classification rules) as a guardrail observation."""
    with observation(name, "guardrail", input=input, output=output,
                     level="DEFAULT" if passed else "WARNING",
                     metadata={"passed": passed}):
        pass


def score(name: str, value: float | str, data_type: str, comment: str | None = None) -> None:
    """Score the current trace (e.g. critic_verdict, out_of_scope), for filtering in Langfuse."""
    lf = client()
    if lf is None:
        return
    try:
        lf.score_current_trace(name=name, value=value, data_type=data_type, comment=comment)
    except Exception:  # noqa: BLE001
        log.debug("Langfuse score %s failed", name, exc_info=True)


def trace_url() -> str | None:
    """Link to the current trace in Langfuse, for the CLI to print."""
    lf = client()
    if lf is None:
        return None
    try:
        return lf.get_trace_url()
    except Exception:  # noqa: BLE001
        return None


def messages(items: list[BaseMessage]) -> list[dict[str, Any]]:
    """Chat messages as plain dicts for Langfuse, with long contents cut."""
    out = []
    for m in items:
        content = m.content if isinstance(m.content, str) else str(m.content)
        if len(content) > MAX_MESSAGE_CHARS:
            content = content[:MAX_MESSAGE_CHARS] + " [cut]"
        entry: dict[str, Any] = {"role": m.type, "content": content}
        calls = getattr(m, "tool_calls", None)
        if calls:
            entry["tool_calls"] = [{"name": c["name"], "args": c["args"]} for c in calls]
        out.append(entry)
    return out
