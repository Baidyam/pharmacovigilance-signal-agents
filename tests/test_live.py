"""Smoke tests against the real public APIs. Run with:  pytest -m live

These check that the APIs still answer in the shape the tools expect. They
assert loose facts that should stay true, not exact counts, which change weekly.
"""

import pytest

from pv_agents.cache import ResponseCache
from pv_agents.http import HttpClient
from pv_agents.tools.faers import get_faers_counts, resolve_event_term
from pv_agents.tools.label import find_event_in_label, get_label
from pv_agents.tools.pubmed import build_query, fetch_abstracts, search_pubmed
from pv_agents.tools.rxnorm import normalize_drug
from pv_agents.tools.stats import compute_disproportionality
from pv_agents.tools.trials import get_trial_adverse_events, search_trials

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    # A fresh cache, so these tests really reach the network
    return HttpClient(cache=ResponseCache(tmp_path_factory.mktemp("live") / "cache.sqlite"))


def test_rxnorm_brand_to_ingredient(client):
    assert normalize_drug("Farxiga", client=client).ingredients == ["dapagliflozin"]


def test_faers_term_and_known_signal(client):
    event = resolve_event_term("Fournier's gangrene", client=client)
    assert event.term == "FOURNIER^S GANGRENE"
    counts = get_faers_counts("dapagliflozin", event.term, client=client)
    assert counts.table.a > 50
    assert compute_disproportionality(counts.table).meets_evans_criteria


def test_label_lists_fournier(client):
    evidence = find_event_in_label(get_label("dapagliflozin", client=client), "Fournier's gangrene")
    assert evidence.status == "listed"


def test_trials_search_and_per_arm_events(client):
    found = search_trials("dapagliflozin", max_results=3, client=client)
    assert found.total_count > 50
    ae = get_trial_adverse_events("NCT01730534", terms=["necrotizing fasciitis"], client=client)
    assert ae.has_results and len(ae.arms) == 2
    assert ae.matches and all(a.at_risk > 8000 for a in ae.matches[0].arms)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_mcp_server_over_stdio():
    """Start the real server as a subprocess, as Claude Desktop does, and call it."""
    import sys

    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters

    params = StdioServerParameters(command=sys.executable, args=["-m", "pv_agents.mcp_server", "--log-level", "WARNING"])
    async with Client(params) as mcp_client:
        assert len((await mcp_client.list_tools()).tools) == 8
        result = await mcp_client.call_tool("normalize_drug", {"name": "Farxiga"})
        envelope = result.structured_content
        assert envelope["status"] == "ok"
        assert envelope["data"]["ingredients"] == ["dapagliflozin"]
        assert envelope["provenance"]["source"] == "RxNorm (NLM RxNav)"


def test_pubmed_finds_papers(client):
    search = search_pubmed(build_query("dapagliflozin", "Fournier's gangrene"), max_results=3, client=client)
    assert search.total_count > 5
    papers = fetch_abstracts(search.pmids, client=client)
    assert len(papers) == len(search.pmids)
    assert all(p.title for p in papers)
