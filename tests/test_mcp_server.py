"""Tests the MCP server through a real MCP client connected in memory.

The tool functions underneath are replaced with fakes, so these tests check the
server layer (schemas, validation, errors, annotations) without the network.
"""

import time

import anyio
import pytest
from mcp.client import Client

from pv_agents import mcp_server
from pv_agents.http import ApiError
from pv_agents.schemas import (
    DrugNormalization,
    FaersCounts,
    LabelDocument,
    Paper,
    PubMedSearch,
    Table2x2,
    TrialAdverseEvents,
)

EXPECTED_TOOLS = {
    "normalize_drug",
    "resolve_adverse_event",
    "faers_disproportionality",
    "compute_disproportionality",
    "check_label_for_event",
    "search_literature",
    "search_clinical_trials",
    "get_trial_adverse_events",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def call(name, args):
    async with Client(mcp_server.server) as client:
        return await client.call_tool(name, args)


def error_text(result) -> str:
    assert result.is_error
    return result.content[0].text


# --- Discovery ----------------------------------------------------------------


@pytest.mark.anyio
async def test_lists_every_tool_with_description_schema_and_annotations():
    async with Client(mcp_server.server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == EXPECTED_TOOLS
    for tool in tools.values():
        assert len(tool.description) > 80, f"{tool.name} needs a fuller description"
        assert tool.title
        assert tool.output_schema, f"{tool.name} has no output schema"
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
    assert tools["compute_disproportionality"].annotations.open_world_hint is False
    assert tools["faers_disproportionality"].annotations.open_world_hint is True


@pytest.mark.anyio
async def test_input_bounds_are_published_in_the_schema():
    async with Client(mcp_server.server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    lit = tools["search_literature"].input_schema["properties"]
    assert lit["max_results"]["maximum"] == 20
    trial = tools["get_trial_adverse_events"].input_schema
    assert "pattern" in trial["properties"]["nct_id"]
    assert trial["required"] == ["nct_id", "terms"]


@pytest.mark.anyio
async def test_paper_evidence_id_is_in_the_output_schema():
    async with Client(mcp_server.server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    schema = tools["search_literature"].output_schema
    assert "evidence_id" in schema["$defs"]["Paper"]["properties"]


@pytest.mark.anyio
async def test_methodology_resource_and_prompt():
    async with Client(mcp_server.server) as client:
        resources = (await client.list_resources()).resources
        assert [str(r.uri) for r in resources] == ["pv://methodology"]
        text = (await client.read_resource("pv://methodology")).contents[0].text
        assert "Evans" in text and "Not causation" in text
        prompt = await client.get_prompt("assess_signal", {"drug": "Farxiga", "event": "Fournier's gangrene"})
    body = prompt.messages[0].content.text
    assert 'normalize_drug("Farxiga")' in body
    assert "never say the drug causes" in body


# --- Calls ----------------------------------------------------------------------


@pytest.mark.anyio
async def test_normalize_drug_returns_structured_content(monkeypatch):
    fake = DrugNormalization(query="Farxiga", rxcui="1486972", matched_name="Farxiga",
                             ingredients=["dapagliflozin"], ingredient_rxcuis=["1488564"], method="exact")
    monkeypatch.setattr(mcp_server, "rxnorm_normalize", lambda name: fake)
    result = await call("normalize_drug", {"name": "Farxiga"})
    assert not result.is_error
    assert result.structured_content["ingredients"] == ["dapagliflozin"]


@pytest.mark.anyio
async def test_faers_disproportionality_combines_counts_and_stats(monkeypatch):
    def fake_counts(ingredient, event, date_from=None, date_to=None, sex=None):
        assert sex == "male"
        return FaersCounts(evidence_id="faers-x-y-male", substance=ingredient, event_term=event,
                           date_from=date_from, date_to=date_to, total_reports=100_000, drug_reports=1_000,
                           event_reports=120, table=Table2x2(a=20, b=980, c=100, d=98_900), searches={})

    monkeypatch.setattr(mcp_server, "get_faers_counts", fake_counts)
    result = await call("faers_disproportionality", {"ingredient": "x", "event_term": "Y", "sex": "male"})
    out = result.structured_content
    assert out["evidence_id"] == "faers-x-y-male"
    assert out["stats"]["prr"] == pytest.approx(19.8)
    assert out["stats"]["meets_evans_criteria"] is True
    assert any("not causation" in l for l in out["limitations"])


@pytest.mark.anyio
async def test_compute_disproportionality_runs_without_network():
    result = await call("compute_disproportionality", {"a": 20, "b": 980, "c": 100, "d": 98_900})
    assert result.structured_content["prr"] == pytest.approx(19.8)


@pytest.mark.anyio
async def test_check_label_passes_brand_and_synonyms(monkeypatch):
    label = LabelDocument(evidence_id="label-1", set_id="1", effective_time="20260603", brand_names=["FARXIGA"],
                          generic_names=[], substance_names=[], manufacturer="AZ",
                          sections={"warnings_and_cautions": "necrotizing fasciitis of the perineum"})
    seen = {}

    def fake_get_label(ingredient, brand=None):
        seen["brand"] = brand
        return label

    monkeypatch.setattr(mcp_server, "get_label", fake_get_label)
    result = await call("check_label_for_event", {
        "ingredient": "dapagliflozin", "event": "Fournier's gangrene",
        "synonyms": ["necrotising fasciitis"], "brand": "Farxiga",
    })
    assert seen["brand"] == "Farxiga"
    assert result.structured_content["status"] == "listed"
    assert result.structured_content["matches"][0]["term"] == "necrotising fasciitis"


@pytest.mark.anyio
async def test_search_literature_trims_abstracts_and_keeps_evidence_ids(monkeypatch):
    paper = Paper(pmid="111", title="T", abstract="word " * 1000, journal=None, year=2020,
                  publication_types=["Case Reports"], doi=None)
    monkeypatch.setattr(mcp_server, "search_pubmed", lambda q, max_results: PubMedSearch(query=q, total_count=18, pmids=["111"]))
    monkeypatch.setattr(mcp_server, "fetch_abstracts", lambda pmids: [paper])
    result = await call("search_literature", {"ingredient": "dapagliflozin", "event": "x", "abstract_chars": 100})
    out = result.structured_content
    assert out["total_count"] == 18
    assert out["papers"][0]["evidence_id"] == "pmid-111"
    assert len(out["papers"][0]["abstract"]) <= 106 and out["papers"][0]["abstract"].endswith("[...]")


# --- Errors -----------------------------------------------------------------------


@pytest.mark.anyio
async def test_api_failure_becomes_a_clear_message(monkeypatch):
    def boom(name):
        raise ApiError("rxnav.nlm.nih.gov returned HTTP 503")

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", boom)
    text = error_text(await call("normalize_drug", {"name": "x"}))
    assert "RxNorm request failed" in text and "try again" in text


@pytest.mark.anyio
async def test_unexpected_bug_does_not_leak_details(monkeypatch):
    def bug(name):
        raise KeyError("internal secret detail")

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", bug)
    text = error_text(await call("normalize_drug", {"name": "x"}))
    assert "secret" not in text


@pytest.mark.anyio
async def test_out_of_range_input_is_rejected():
    result = await call("compute_disproportionality", {"a": -1, "b": 1, "c": 1, "d": 1})
    assert result.is_error


@pytest.mark.anyio
async def test_bad_nct_id_is_rejected_before_any_request(monkeypatch):
    def never(*a, **k):
        raise AssertionError("should not be called")

    monkeypatch.setattr(mcp_server, "trials_adverse_events", never)
    result = await call("get_trial_adverse_events", {"nct_id": "NCT123", "terms": ["rash"]})
    assert result.is_error


@pytest.mark.anyio
async def test_unknown_trial_gives_guidance(monkeypatch):
    monkeypatch.setattr(mcp_server, "trials_adverse_events", lambda nct_id, terms: None)
    text = error_text(await call("get_trial_adverse_events", {"nct_id": "nct99999999", "terms": ["rash"]}))
    assert "NCT99999999 was not found" in text and "search_clinical_trials" in text


@pytest.mark.anyio
async def test_reversed_dates_are_rejected():
    text = error_text(await call("faers_disproportionality", {
        "ingredient": "x", "event_term": "Y", "date_from": "2024-01-01", "date_to": "2020-01-01",
    }))
    assert "date_from" in text


# --- Concurrency ------------------------------------------------------------------


@pytest.mark.anyio
async def test_slow_tools_do_not_block_each_other(monkeypatch):
    def slow(name):
        time.sleep(0.5)
        return DrugNormalization(query=name, rxcui=None, matched_name=None, ingredients=[],
                                 ingredient_rxcuis=[], method="not_found")

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", slow)
    started = time.perf_counter()
    async with Client(mcp_server.server) as client:
        async with anyio.create_task_group() as tg:
            for name in ("a", "b", "c"):
                tg.start_soon(client.call_tool, "normalize_drug", {"name": name})
    assert time.perf_counter() - started < 1.2  # three 0.5 s calls in parallel, not 1.5 s in a row
