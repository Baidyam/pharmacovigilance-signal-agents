"""Start the MCP server as a subprocess over stdio, like Claude Desktop does,
and call every tool on real data.

Every tool answers with the same envelope, so one function, ``show``, reads
all of them, including the deliberate failures at the end.

    python scripts/mcp_smoke.py
"""

from __future__ import annotations

import sys

import anyio
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

SERVER = StdioServerParameters(command=sys.executable, args=["-m", "pv_agents.mcp_server", "--log-level", "WARNING"])


def show(envelope: dict) -> dict:
    """The only code needed to read any tool's result."""
    p = envelope["provenance"]
    origin = "cache" if p["from_cache"] else f"{p['network_calls']} API call(s)"
    as_of = f", data as of {p['data_as_of']}" if p["data_as_of"] else ""
    print(f"\n[{envelope['status'].upper():9}] {envelope['tool']}")
    print(f"  {envelope['summary']}")
    print(f"  source: {p['source']} ({origin}{as_of})")
    if envelope["evidence_ids"]:
        print(f"  cite:   {', '.join(envelope['evidence_ids'][:5])}")
    for warning in envelope["warnings"]:
        print(f"  warn:   {warning}")
    if envelope["error"]:
        e = envelope["error"]
        print(f"  error:  {e['code']} (retryable: {e['retryable']}): {e['message']}")
    return envelope["data"] or {}


async def main() -> int:
    async with Client(SERVER) as client:
        info = client.server_info
        tools = (await client.list_tools()).tools
        print(f"Connected to {info.name} {info.version} over stdio; {len(tools)} tools")

        async def call(name: str, args: dict) -> dict:
            return show((await client.call_tool(name, args)).structured_content)

        drug = await call("normalize_drug", {"name": "Farxiga"})
        ingredient = drug["ingredients"][0]
        event = await call("resolve_adverse_event", {"event": "Fournier's gangrene"})
        faers = await call("faers_disproportionality", {"ingredient": ingredient, "event_term": event["term"]})
        await call("compute_disproportionality", faers["counts"]["table"])
        await call("check_label_for_event", {"ingredient": ingredient, "event": "Fournier's gangrene", "brand": "Farxiga"})
        await call("search_literature", {"ingredient": ingredient, "event": "Fournier's gangrene", "max_results": 3})
        await call("search_clinical_trials", {"ingredient": ingredient, "max_results": 3})
        await call("get_trial_adverse_events", {"nct_id": "NCT01730534", "terms": ["Fournier's gangrene", "necrotizing fasciitis"]})

        print("\n--- The same reader handles every kind of failure ---")
        await call("get_trial_adverse_events", {"nct_id": "NCT99999999", "terms": ["rash"]})   # not found
        await call("get_trial_adverse_events", {"nct_id": "NCT123", "terms": ["rash"]})        # bad input
        await call("compute_disproportionality", {"a": -1, "b": 1, "c": 1, "d": 1})            # bad input
        await call("no_such_tool", {})                                                         # unknown tool
    return 0


if __name__ == "__main__":
    sys.exit(anyio.run(main))
