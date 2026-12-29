"""The agents' MCP client: one connection to the pv-signal server, one envelope reader.

Agents never import the tool functions. They reach them the way any other MCP
client would (Claude Desktop, Dataiku), so what is tested here is the same
server those clients use.

By default the server runs in memory in this process. ``Toolbox.stdio()``
starts it as a subprocess instead, exactly as Claude Desktop does.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterable
from contextlib import AsyncExitStack
from typing import Any

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from pv_agents import tracing
from pv_agents.agents.trace import RunTrace
from pv_agents.schemas import ToolEnvelope

# What a model sees of a tool result. Larger data is cut, with a note saying so.
MAX_RESULT_CHARS = 8000


def read_envelope(result: Any) -> ToolEnvelope[Any]:
    """The only code that parses a tool result, for every tool and every failure."""
    return ToolEnvelope[Any].model_validate(result.structured_content)


def for_model(envelope: ToolEnvelope[Any]) -> str:
    """The envelope as compact JSON for a model, without the bookkeeping fields."""
    body = {
        "status": envelope.status,
        "summary": envelope.summary,
        "evidence_ids": envelope.evidence_ids,
        "warnings": envelope.warnings,
        "data_as_of": envelope.provenance.data_as_of,
        "error": envelope.error.model_dump() if envelope.error else None,
        "data": envelope.data,
    }
    text = json.dumps(body, default=str, separators=(",", ":"))
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + '..."} [result cut to fit; the summary and evidence_ids above are complete]'
    return text


class Toolbox:
    """An open MCP session to the pv-signal server, shared by every agent in a run."""

    def __init__(self, target: Any | None = None):
        if target is None:
            from pv_agents.mcp_server import server

            target = server  # in memory: same server code, no subprocess
        self._target = target
        self._stack = AsyncExitStack()
        self._client: Client | None = None
        self.tools: dict[str, dict[str, Any]] = {}

    @classmethod
    def stdio(cls) -> Toolbox:
        """Start the server as a subprocess over stdio, as Claude Desktop does."""
        return cls(StdioServerParameters(command=sys.executable,
                                         args=["-m", "pv_agents.mcp_server", "--log-level", "WARNING"]))

    async def __aenter__(self) -> Toolbox:
        self._client = await self._stack.enter_async_context(Client(self._target))
        for tool in (await self._client.list_tools()).tools:
            self.tools[tool.name] = {
                "type": "function",
                "function": {"name": tool.name, "description": tool.description or "", "parameters": tool.input_schema},
            }
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.aclose()

    def specs(self, names: Iterable[str]) -> list[dict[str, Any]]:
        """Tool definitions, in the format chat models take, for the named tools only."""
        missing = [n for n in names if n not in self.tools]
        if missing:
            raise KeyError(f"MCP server has no tool(s) {missing}")
        return [self.tools[n] for n in names]

    async def call(self, name: str, args: dict[str, Any], *, agent: str, trace: RunTrace) -> ToolEnvelope[Any]:
        """Call one tool and record it in the trace. Failures come back as error envelopes."""
        assert self._client is not None, "use 'async with Toolbox()'"
        started = time.perf_counter()
        with tracing.observation(name, "tool", input=args, metadata={"agent": agent}) as span:
            envelope = read_envelope(await self._client.call_tool(name, args))
            # What the model saw, capped, plus the fields to filter on in Langfuse
            tracing.update(span, output=for_model(envelope),
                           level="ERROR" if envelope.status == "error" else "DEFAULT",
                           metadata={"agent": agent, "status": envelope.status,
                                     "from_cache": envelope.provenance.from_cache})
        trace.tool_call(agent, name, args, envelope, time.perf_counter() - started)
        return envelope
