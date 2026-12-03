"""Start the MCP server as a subprocess over stdio, like Claude Desktop does,
and call every tool on real data.

    python scripts/mcp_smoke.py
"""

from __future__ import annotations

import sys
import time

import anyio
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

SERVER = StdioServerParameters(command=sys.executable, args=["-m", "pv_agents.mcp_server", "--log-level", "WARNING"])


async def run(client: Client, name: str, args: dict) -> dict:
    started = time.perf_counter()
    result = await client.call_tool(name, args)
    elapsed = time.perf_counter() - started
    if result.is_error:
        print(f"  {name:<27} ERROR {result.content[0].text}")
        return {}
    print(f"  {name:<27} ok    {elapsed:5.2f}s")
    return result.structured_content


async def main() -> int:
    async with Client(SERVER) as client:
        info = client.server_info
        print(f"Connected to {info.name} {info.version} over stdio")
        tools = (await client.list_tools()).tools
        print(f"{len(tools)} tools: {', '.join(t.name for t in tools)}\n")

        drug = await run(client, "normalize_drug", {"name": "Farxiga"})
        ingredient = drug["ingredients"][0]
        event = await run(client, "resolve_adverse_event", {"event": "Fournier's gangrene"})
        faers = await run(client, "faers_disproportionality", {"ingredient": ingredient, "event_term": event["term"]})
        stats = await run(client, "compute_disproportionality", faers["counts"]["table"])
        label = await run(client, "check_label_for_event", {
            "ingredient": ingredient, "event": "Fournier's gangrene", "brand": "Farxiga",
            "synonyms": ["necrotizing fasciitis"],
        })
        papers = await run(client, "search_literature", {"ingredient": ingredient, "event": "Fournier's gangrene", "max_results": 3})
        trials = await run(client, "search_clinical_trials", {"ingredient": ingredient, "max_results": 3})
        trial_ae = await run(client, "get_trial_adverse_events", {
            "nct_id": "NCT01730534", "terms": ["Fournier's gangrene", "necrotizing fasciitis"],
        })
        bad = await client.call_tool("get_trial_adverse_events", {"nct_id": "NCT99999999", "terms": ["rash"]})

        s = faers["stats"]
        print(f"\n{ingredient} + {event['term']}  [{faers['evidence_id']}]")
        print(f"  a={faers['counts']['table']['a']:,}  ROR {s['ror']:.1f} ({s['ror_ci95'][0]:.1f} to {s['ror_ci95'][1]:.1f})"
              f"  Evans met: {s['meets_evans_criteria']}  (recomputed ROR {stats['ror']:.1f})")
        print(f"  label: {label['status']} in {[m['section'] for m in label['matches']]}  [{label['evidence_id']}]")
        print(f"  PubMed: {papers['total_count']} papers, top: {[p['evidence_id'] for p in papers['papers']]}")
        print(f"  trials with results: {trials['total_count']}, largest: "
              f"{[(t['nct_id'], t['enrollment']) for t in trials['trials']]}")
        for row in trial_ae["matches"]:
            arms = ", ".join(f"{a['arm']} {a['affected']}/{a['at_risk']}" for a in row["arms"])
            print(f"  {trial_ae['nct_id']} {row['term']} ({row['seriousness']}): {arms}")
        print(f"  unknown trial -> error: {bad.content[0].text!r}")

        resource = await client.read_resource("pv://methodology")
        prompt = await client.get_prompt("assess_signal", {"drug": "Farxiga", "event": "Fournier's gangrene"})
        print(f"\nresource pv://methodology: {len(resource.contents[0].text):,} chars")
        print(f"prompt assess_signal: {len(prompt.messages[0].content.text):,} chars")
    return 0


if __name__ == "__main__":
    sys.exit(anyio.run(main))
