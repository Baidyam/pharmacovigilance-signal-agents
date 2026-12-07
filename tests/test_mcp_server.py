"""Tests the MCP server through a real MCP client connected in memory.

The tool functions underneath are replaced with fakes, so these tests check the
server layer without the network. The central check: every tool and every
kind of failure returns the same envelope, so ``read_envelope`` below is the
only parsing code a client needs.
"""

import time
from typing import Any

import anyio
import pytest
from mcp.client import Client

from pv_agents import mcp_server
from pv_agents.http import ApiError
from pv_agents.schemas import (
    CoReportedDrug,
    CoReportedDrugs,
    DrugNormalization,
    EventTermResolution,
    FaersCounts,
    LabelDocument,
    Paper,
    PubMedSearch,
    Table2x2,
    TermCount,
    ToolEnvelope,
    TrialAdverseEvents,
    TrialSearch,
    TrialSummary,
)

EXPECTED_TOOLS = {
    "normalize_drug",
    "resolve_adverse_event",
    "faers_disproportionality",
    "faers_co_reported_drugs",
    "compute_disproportionality",
    "check_label_for_event",
    "search_literature",
    "search_clinical_trials",
    "get_trial_adverse_events",
}
ENVELOPE_FIELDS = {"envelope_version", "tool", "status", "summary", "request", "evidence_ids",
                   "warnings", "provenance", "error", "data"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def read_envelope(result) -> ToolEnvelope[Any]:
    """The one reader a client needs for every tool, success or failure."""
    envelope = ToolEnvelope[Any].model_validate(result.structured_content)
    assert result.is_error == (envelope.status == "error")
    return envelope


async def call(name: str, args: dict) -> ToolEnvelope[Any]:
    async with Client(mcp_server.server) as client:
        return read_envelope(await client.call_tool(name, args))


# --- Fakes --------------------------------------------------------------------------

DRUG = DrugNormalization(query="Farxiga", rxcui="1486972", matched_name="Farxiga",
                         ingredients=["dapagliflozin"], ingredient_rxcuis=["1488564"], method="exact")
LABEL = LabelDocument(evidence_id="label-1", set_id="1", effective_time="20260603", brand_names=["FARXIGA"],
                      generic_names=[], substance_names=[], manufacturer="AZ",
                      sections={"warnings_and_cautions": "necrotizing fasciitis of the perineum (fournier's gangrene)"})
PAPER = Paper(pmid="111", title="T", abstract="word " * 1000, journal=None, year=2020,
              publication_types=["Case Reports"], doi=None)
TRIAL = TrialSummary(evidence_id="nct-NCT01730534", nct_id="NCT01730534", title="DECLARE", status="COMPLETED",
                     phases=["PHASE3"], enrollment=17190, has_results=True, start_date=None, completion_date=None,
                     sponsor="AZ", conditions=[], interventions=[])


def fake_counts(ingredient, event, date_from=None, date_to=None, sex=None, exclude_drugs=(), also_terms=()):
    excl = f"-excl-{'-'.join(sorted(exclude_drugs))}" if exclude_drugs else ""
    plus = f"-plus-{'-'.join(also_terms)}" if also_terms else ""
    return FaersCounts(evidence_id="faers-x-y" + plus + (f"-{sex}" if sex else "") + excl, substance=ingredient,
                       event_term=event, also_terms=list(also_terms), date_from=date_from, date_to=date_to,
                       total_reports=100_000, drug_reports=1_000, event_reports=120,
                       table=Table2x2(a=20, b=980, c=100, d=98_900), excluded_drugs=sorted(exclude_drugs), searches={})


def fake_co_reported(ingredient, event, top_n=10, also_terms=()):
    return CoReportedDrugs(evidence_id="faers-coreported-x-y", substance=ingredient, event_term=event,
                           reports_with_both=88, search="",
                           drugs=[CoReportedDrug(name="EMPAGLIFLOZIN", reports=58, share=0.659),
                                  CoReportedDrug(name="LISINOPRIL", reports=40, share=0.4545)][:top_n])


def trial_ae(nct_id, terms):
    from pv_agents.schemas import ArmCount, TrialArm, TrialEventRow

    return TrialAdverseEvents(
        evidence_id=f"nct-{nct_id.upper()}", nct_id=nct_id.upper(), title="DECLARE", has_results=True,
        time_frame=None, other_events_threshold_pct=5.0,
        arms=[TrialArm(group_id="EG000", title="Dapa", serious_affected=1, serious_at_risk=10, deaths=None)],
        terms_searched=terms, total_event_terms=300,
        matches=[TrialEventRow(term="Necrotising fasciitis", organ_system=None, seriousness="serious",
                               arms=[ArmCount(group_id="EG000", arm="Dapa", affected=4, at_risk=8574),
                                     ArmCount(group_id="EG001", arm="Placebo", affected=5, at_risk=8569)])],
    )


@pytest.fixture
def fakes(monkeypatch):
    monkeypatch.setattr(mcp_server, "rxnorm_normalize", lambda name: DRUG)
    monkeypatch.setattr(mcp_server, "resolve_event_term", lambda event: EventTermResolution(
        query=event, term="FOURNIER^S GANGRENE", reports=2491, candidates=[TermCount(term="FOURNIER^S GANGRENE", reports=2491)]))
    monkeypatch.setattr(mcp_server, "get_faers_counts", fake_counts)
    monkeypatch.setattr(mcp_server, "get_co_reported_drugs", fake_co_reported)
    monkeypatch.setattr(mcp_server, "get_label", lambda ingredient, brand=None: LABEL)
    monkeypatch.setattr(mcp_server, "search_pubmed", lambda q, max_results: PubMedSearch(query=q, total_count=18, pmids=["111"]))
    monkeypatch.setattr(mcp_server, "fetch_abstracts", lambda pmids: [PAPER])
    monkeypatch.setattr(mcp_server, "search_trials", lambda *a, **k: TrialSearch(
        intervention="dapagliflozin", condition=None, total_count=136, trials=[TRIAL]))
    monkeypatch.setattr(mcp_server, "trials_adverse_events", trial_ae)


ONE_CALL_PER_TOOL = [
    ("normalize_drug", {"name": "Farxiga"}),
    ("resolve_adverse_event", {"event": "Fournier's gangrene"}),
    ("faers_disproportionality", {"ingredient": "dapagliflozin", "event_term": "FOURNIER^S GANGRENE"}),
    ("faers_co_reported_drugs", {"ingredient": "atorvastatin", "event_term": "FOURNIER^S GANGRENE"}),
    ("compute_disproportionality", {"a": 20, "b": 980, "c": 100, "d": 98_900}),
    ("check_label_for_event", {"ingredient": "dapagliflozin", "event": "Fournier's gangrene"}),
    ("search_literature", {"ingredient": "dapagliflozin", "event": "Fournier's gangrene"}),
    ("search_clinical_trials", {"ingredient": "dapagliflozin"}),
    ("get_trial_adverse_events", {"nct_id": "NCT01730534", "terms": ["necrotizing fasciitis"]}),
]


# --- One envelope for everything ------------------------------------------------------


@pytest.mark.anyio
async def test_every_tool_publishes_the_envelope_schema():
    async with Client(mcp_server.server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == EXPECTED_TOOLS
    for tool in tools.values():
        assert set(tool.output_schema["properties"]) == ENVELOPE_FIELDS, tool.name
        assert tool.annotations.read_only_hint is True and tool.annotations.destructive_hint is False
        assert tool.title and len(tool.description) > 80


@pytest.mark.anyio
async def test_one_reader_handles_every_tool(fakes):
    for name, args in ONE_CALL_PER_TOOL:
        env = await call(name, args)
        assert env.tool == name
        assert env.status == "ok", (name, env.summary)
        assert env.envelope_version == "1.0"
        assert env.summary and env.data is not None and env.error is None
        assert env.provenance.source


@pytest.mark.anyio
async def test_envelope_contents_per_tool(fakes):
    env = await call("faers_disproportionality", {"ingredient": "dapagliflozin", "event_term": "Y", "sex": "male"})
    assert env.evidence_ids == ["faers-x-y-male"]
    assert env.request["sex"] == "male"
    assert env.data["stats"]["prr"] == pytest.approx(19.8)
    assert "ROR 20.2" in env.summary and "screening rule met" in env.summary
    assert env.provenance.source == "openFDA drug event (FAERS)"

    env = await call("faers_disproportionality", {"ingredient": "atorvastatin", "event_term": "Y",
                                                  "exclude_drugs": ["empagliflozin", "dapagliflozin"]})
    assert env.request["exclude_drugs"] == ["empagliflozin", "dapagliflozin"]
    assert "excluding reports with dapagliflozin, empagliflozin" in env.summary

    env = await call("faers_co_reported_drugs", {"ingredient": "atorvastatin", "event_term": "Y"})
    assert env.evidence_ids == ["faers-coreported-x-y"]
    assert "EMPAGLIFLOZIN 66%" in env.summary
    assert env.warnings == ["EMPAGLIFLOZIN is on 66% of these reports; check whether it explains the signal."]

    env = await call("check_label_for_event", {"ingredient": "dapagliflozin", "event": "Fournier's gangrene"})
    assert env.data["status"] == "listed" and env.evidence_ids == ["label-1"]
    assert "warnings_and_cautions" in env.summary

    env = await call("search_literature", {"ingredient": "dapagliflozin", "event": "x", "abstract_chars": 100})
    assert env.evidence_ids == ["pubmed-search-dapagliflozin-x", "pmid-111"] and env.data["papers"][0]["evidence_id"] == "pmid-111"
    assert env.data["papers"][0]["abstract"].endswith("[...]")

    env = await call("get_trial_adverse_events", {"nct_id": "nct01730534", "terms": ["necrotizing fasciitis"]})
    assert "Dapa 4/8574, Placebo 5/8569" in env.summary

    env = await call("compute_disproportionality", {"a": 20, "b": 980, "c": 100, "d": 98_900})
    assert env.provenance.source == "Local computation" and env.provenance.responses == 0


@pytest.mark.anyio
async def test_not_found_is_a_status_not_an_error(fakes, monkeypatch):
    monkeypatch.setattr(mcp_server, "trials_adverse_events", lambda nct_id, terms: None)
    env = await call("get_trial_adverse_events", {"nct_id": "NCT99999999", "terms": ["rash"]})
    assert env.status == "not_found" and env.data is None
    assert "NCT99999999 was not found" in env.summary

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", lambda name: DrugNormalization(
        query=name, rxcui=None, matched_name=None, ingredients=[], ingredient_rxcuis=[], method="not_found"))
    env = await call("normalize_drug", {"name": "notadrug"})
    assert env.status == "not_found" and env.warnings

    monkeypatch.setattr(mcp_server, "resolve_event_term", lambda event: EventTermResolution(
        query=event, term=None, reports=0, candidates=[TermCount(term="DIABETIC KETOACIDOSIS", reports=900)]))
    env = await call("resolve_adverse_event", {"event": "ketoacidosis diabetic"})
    assert env.status == "not_found" and env.data["candidates"][0]["term"] == "DIABETIC KETOACIDOSIS"


@pytest.mark.anyio
async def test_warnings_are_collected_in_one_place(fakes, monkeypatch):
    monkeypatch.setattr(mcp_server, "rxnorm_normalize", lambda name: DRUG.model_copy(
        update={"method": "approximate", "ingredients": ["dapagliflozin", "metformin"]}))
    env = await call("normalize_drug", {"name": "dapaglifozen"})
    assert any("Approximate" in w for w in env.warnings)
    assert any("Combination" in w for w in env.warnings)

    env = await call("compute_disproportionality", {"a": 2, "b": 50, "c": 10, "d": 999_938})
    assert any("at least 3" in w for w in env.warnings)


# --- Every kind of failure is the same envelope ------------------------------------------------


@pytest.mark.anyio
async def test_invalid_input_rejected_by_the_sdk_is_an_envelope():
    env = await call("compute_disproportionality", {"a": -1, "b": 1, "c": 1, "d": 1})
    assert env.status == "error" and env.error.code == "invalid_input"
    assert "a:" in env.error.message and not env.error.retryable
    assert env.request == {"a": -1, "b": 1, "c": 1, "d": 1}


@pytest.mark.anyio
async def test_bad_nct_id_is_an_invalid_input_envelope(monkeypatch):
    monkeypatch.setattr(mcp_server, "trials_adverse_events", lambda *a: pytest.fail("should not be called"))
    env = await call("get_trial_adverse_events", {"nct_id": "NCT123", "terms": ["rash"]})
    assert env.error.code == "invalid_input" and "nct_id" in env.error.message


@pytest.mark.anyio
async def test_reversed_dates_are_an_invalid_input_envelope():
    env = await call("faers_disproportionality", {
        "ingredient": "x", "event_term": "Y", "date_from": "2024-01-01", "date_to": "2020-01-01"})
    assert env.error.code == "invalid_input" and "date_from" in env.error.message


@pytest.mark.anyio
async def test_api_failure_is_a_retryable_upstream_envelope(monkeypatch):
    def boom(name):
        raise ApiError("rxnav.nlm.nih.gov returned HTTP 503")

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", boom)
    env = await call("normalize_drug", {"name": "x"})
    assert env.error.code == "upstream_error" and env.error.retryable
    assert "RxNorm" in env.error.message and env.provenance.source == "RxNorm (NLM RxNav)"


@pytest.mark.anyio
async def test_bug_is_an_internal_error_envelope_without_details(monkeypatch):
    def bug(name):
        raise KeyError("internal secret detail")

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", bug)
    env = await call("normalize_drug", {"name": "x"})
    assert env.error.code == "internal_error"
    assert "secret" not in env.model_dump_json()


@pytest.mark.anyio
async def test_unknown_tool_is_an_envelope():
    env = await call("no_such_tool", {})
    assert env.error.code == "unknown_tool" and env.tool == "no_such_tool"


# --- Provenance ------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_provenance_reports_cache_and_data_date(make_client, monkeypatch):
    """Uses the real tool code and HTTP client, with a fake openFDA behind it."""
    import httpx

    from pv_agents.tools import faers

    body = {"meta": {"last_updated": "2026-11-27", "results": {"total": 10}}, "results": [{}]}
    client = make_client(lambda r: httpx.Response(200, json=body))
    monkeypatch.setattr(faers, "default_client", lambda: client)
    monkeypatch.setattr(mcp_server, "get_faers_counts", faers.get_faers_counts)

    first = await call("faers_disproportionality", {"ingredient": "x", "event_term": "Y"})
    second = await call("faers_disproportionality", {"ingredient": "x", "event_term": "Y"})
    assert first.provenance.network_calls == 4 and not first.provenance.from_cache
    assert second.provenance.network_calls == 0 and second.provenance.from_cache
    assert second.provenance.responses == 4
    assert second.provenance.retrieved_at == first.provenance.retrieved_at
    assert first.provenance.data_as_of == "2026-11-27"


# --- Discovery, resource, prompt, concurrency ---------------------------------------------------


@pytest.mark.anyio
async def test_input_bounds_are_published_in_the_schema():
    async with Client(mcp_server.server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert tools["search_literature"].input_schema["properties"]["max_results"]["maximum"] == 20
    trial = tools["get_trial_adverse_events"].input_schema
    assert "pattern" in trial["properties"]["nct_id"] and trial["required"] == ["nct_id", "terms"]


@pytest.mark.anyio
async def test_methodology_resource_and_prompt():
    async with Client(mcp_server.server) as client:
        resources = (await client.list_resources()).resources
        assert [str(r.uri) for r in resources] == ["pv://methodology"]
        text = (await client.read_resource("pv://methodology")).contents[0].text
        assert "Evans" in text and "Not causation" in text
        prompt = await client.get_prompt("assess_signal", {"drug": "Farxiga", "event": "Fournier's gangrene"})
    body = prompt.messages[0].content.text
    assert 'normalize_drug("Farxiga")' in body and "same envelope" in body


@pytest.mark.anyio
async def test_slow_tools_do_not_block_each_other(monkeypatch):
    def slow(name):
        time.sleep(0.5)
        return DRUG

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", slow)
    started = time.perf_counter()
    async with Client(mcp_server.server) as client:
        async with anyio.create_task_group() as tg:
            for name in ("a", "b", "c"):
                tg.start_soon(client.call_tool, "normalize_drug", {"name": name})
    assert time.perf_counter() - started < 1.2  # three 0.5 s calls in parallel, not 1.5 s in a row
