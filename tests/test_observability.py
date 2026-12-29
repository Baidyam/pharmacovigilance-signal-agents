"""Metrics (OpenTelemetry -> Prometheus) and Langfuse tracing, checked offline.

Metrics go to an in-memory reader; Langfuse spans go to an in-memory exporter.
The runs are the scripted ones from test_agents, so nothing touches the network.
"""

from itertools import count

import httpx
import pytest
from langchain_core.messages import AIMessage
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_agents import Scripted, context, reply, scripted_team
from test_mcp_server import fakes  # noqa: F401 - pytest fixture

from pv_agents import telemetry, tracing
from pv_agents.agents.base import Case
from pv_agents.agents.graph import assess
from pv_agents.agents.toolbox import Toolbox
from pv_agents.http import ApiError

CASE = Case(drug="Farxiga", event="Fournier's gangrene")
_keys = count()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def reader():
    """Record metrics in memory for one test."""
    reader = InMemoryMetricReader()
    telemetry.use_provider(MeterProvider(metric_readers=[reader]))
    yield reader
    telemetry.use_provider(None)


def points(reader: InMemoryMetricReader, name: str) -> list[tuple[dict, float]]:
    """(labels, value) for every data point of a metric; histograms give their count."""
    data = reader.get_metrics_data()
    out = []
    for rm in data.resource_metrics if data else []:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                if m.name == name:
                    for p in m.data.data_points:
                        out.append((dict(p.attributes), getattr(p, "value", None) if hasattr(p, "value") else p.count))
    return out


def total(reader: InMemoryMetricReader, name: str, **labels: str) -> float:
    return sum(v for attrs, v in points(reader, name) if all(attrs.get(k) == x for k, x in labels.items()))


# --- Metrics: runs ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_a_full_run_records_outcome_cost_and_every_layer(fakes, reader):
    async with Toolbox() as toolbox:
        await assess(CASE, context(toolbox, scripted_team()))

    assert total(reader, "pv_runs", outcome="answered", system="multi_agent_critic") == 1
    assert total(reader, "pv_run_duration", outcome="answered") == 1  # one histogram observation
    assert total(reader, "pv_assessments", classification="known_signal") == 1
    assert total(reader, "pv_critic_final_verdicts", verdict="approve") == 1
    # Every model call and every MCP tool call is counted, by agent and by tool
    assert total(reader, "pv_llm_calls", agent="faers") == 3
    assert total(reader, "pv_llm_tokens", direction="input") > 0
    assert total(reader, "pv_tool_calls", tool="faers_disproportionality", status="ok") == 1
    assert total(reader, "pv_tool_calls", tool="normalize_drug") == 1


@pytest.mark.anyio
async def test_unknown_drug_counts_as_out_of_scope(fakes, reader, monkeypatch):
    from pv_agents import mcp_server
    from pv_agents.schemas import DrugNormalization

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", lambda name: DrugNormalization(
        query=name, rxcui=None, matched_name=None, ingredients=[], ingredient_rxcuis=[], method="not_found"))
    async with Toolbox() as toolbox:
        await assess(Case(drug="Notadrug", event="rash"), context(toolbox, scripted_team()))

    assert total(reader, "pv_runs", outcome="out_of_scope") == 1
    assert total(reader, "pv_out_of_scope", reason="drug_not_found") == 1
    assert total(reader, "pv_llm_calls") == 0


@pytest.mark.anyio
async def test_a_failing_specialist_makes_the_run_partial(fakes, reader):
    team = scripted_team()
    team["trials"] = Scripted(*[reply()] * 8)  # never calls a tool
    async with Toolbox() as toolbox:
        await assess(CASE, context(toolbox, team))

    assert total(reader, "pv_runs", outcome="partial") == 1
    assert total(reader, "pv_agent_failures", agent="trials") == 1
    assert total(reader, "pv_llm_no_tool_call", agent="trials") == 8


@pytest.mark.anyio
async def test_a_run_that_raises_counts_as_error(fakes, reader):
    class Broken(Scripted):
        async def ainvoke(self, messages):
            raise TimeoutError("model timed out")

    team = scripted_team()
    team["writer"] = Broken()
    async with Toolbox() as toolbox:
        with pytest.raises(TimeoutError):
            await assess(CASE, context(toolbox, team))

    assert total(reader, "pv_runs", outcome="error") == 1
    assert total(reader, "pv_llm_errors", agent="writer", error_type="TimeoutError") == 1


@pytest.mark.anyio
async def test_rejected_answers_are_counted_by_reason(fakes, reader):
    team = scripted_team(classification="possible_new_signal")  # breaks the label rule once
    async with Toolbox() as toolbox:
        await assess(CASE, context(toolbox, team))
    assert total(reader, "pv_answers_rejected", agent="writer", reason="rule") == 1


@pytest.mark.anyio
async def test_refusals_are_counted(fakes, reader):
    refusal = AIMessage(content="I can't help with that.", additional_kwargs={"refusal": "I can't help with that."},
                        response_metadata={"model_name": "m", "token_usage": {"cost": 0.0}})
    team = scripted_team()
    team["trials"] = Scripted(refusal, *[reply()] * 7)
    async with Toolbox() as toolbox:
        await assess(CASE, context(toolbox, team))
    assert total(reader, "pv_llm_refusals", agent="trials") == 1


@pytest.mark.anyio
async def test_budget_stop_is_counted_once_per_run(fakes, reader):
    async with Toolbox() as toolbox:
        ctx = context(toolbox, scripted_team(), max_cost_usd=0.0)
        await assess(CASE, ctx)
    assert total(reader, "pv_budget_stops", kind="cost") == 1


def test_out_of_scope_reasons_match_the_normalize_messages():
    from pv_agents.agents.observe import out_of_scope_reason

    assert out_of_scope_reason("Drug not recognised: no RxNorm match") == "drug_not_found"
    assert out_of_scope_reason("Zestoretic is a combination of lisinopril, hydrochlorothiazide. Assess...") \
        == "combination_product"
    assert out_of_scope_reason("Event not found in FAERS: nothing") == "event_not_found"


# --- Metrics: public APIs ------------------------------------------------------------------------


def test_api_calls_record_cache_hits_retries_and_errors(make_client, reader):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if request.url.path == "/flaky" and calls["n"] == 1:
            return httpx.Response(503)
        if request.url.path == "/down":
            return httpx.Response(500)
        return httpx.Response(200, json={"ok": True})

    client = make_client(handler)
    client.get_json("t", "https://api.example.org/flaky", {})
    client.get_json("t", "https://api.example.org/flaky", {})  # now from the cache
    with pytest.raises(ApiError):
        client.get_json("t", "https://api.example.org/down", {})

    host = "api.example.org"
    assert total(reader, "pv_api_requests", host=host, result="ok") == 1
    assert total(reader, "pv_api_requests", host=host, result="cache_hit") == 1
    assert total(reader, "pv_api_requests", host=host, result="http_error") == 1
    assert total(reader, "pv_api_retries", host=host, reason="503") == 1
    assert total(reader, "pv_api_retries", host=host, reason="500") == 3


# --- Metrics: setup ---------------------------------------------------------------------------------


def test_metrics_are_off_without_an_endpoint(monkeypatch):
    monkeypatch.delenv("PV_OTLP_ENDPOINT", raising=False)
    assert telemetry.setup("test") is False


def test_unreachable_collector_turns_metrics_off_instead_of_slowing_runs(monkeypatch):
    monkeypatch.setenv("PV_OTLP_ENDPOINT", "http://127.0.0.1:9")  # discard port: nothing listens
    assert telemetry.setup("test") is False
    telemetry.run_finished(system="x", outcome="answered", seconds=1, cost_usd=0)  # a no-op, no error


# --- Langfuse tracing ------------------------------------------------------------------------------


@pytest.fixture
def spans(monkeypatch):
    """Langfuse with an in-memory exporter in place of the network."""
    from langfuse import Langfuse

    exporter = InMemorySpanExporter()
    n = next(_keys)
    client = Langfuse(public_key=f"pk-lf-test-{n}", secret_key=f"sk-lf-test-{n}", base_url="http://127.0.0.1:9",
                      span_exporter=exporter, tracing_enabled=True, should_export_span=tracing._should_export)
    monkeypatch.setattr(tracing, "_client", client)
    yield exporter
    client.shutdown()


def kind(span) -> str:
    return span.attributes.get("langfuse.observation.type", "")


@pytest.mark.anyio
async def test_a_run_is_one_trace_with_agents_model_calls_and_tools_inside(fakes, spans):
    async with Toolbox() as toolbox:
        ctx = context(toolbox, scripted_team())
        await assess(CASE, ctx)
    tracing.client().flush()
    done = spans.get_finished_spans()
    by_name = {s.name: s for s in done}

    root = by_name["assess Farxiga / Fournier's gangrene"]
    assert root.parent is None
    assert {s.context.trace_id for s in done} == {root.context.trace_id}  # one trace

    faers = by_name["faers"]
    assert kind(faers) == "agent" and faers.parent.span_id == root.context.span_id
    llm = next(s for s in done if s.name == "faers llm")
    assert kind(llm) == "generation" and llm.parent.span_id == faers.context.span_id
    tool = next(s for s in done if s.name == "faers_disproportionality")
    assert kind(tool) == "tool" and tool.parent.span_id == faers.context.span_id
    # one span per tool call: the MCP SDK's own duplicate spans are filtered out
    assert not [s for s in done if s.instrumentation_scope.name == "mcp-python-sdk"]
    assert sum(s.name == "faers_disproportionality" for s in done) == 1
    assert kind(by_name["normalize_drug"]) == "tool"
    assert kind(by_name["writer answer check"]) == "guardrail"


@pytest.mark.anyio
async def test_a_rejected_answer_shows_as_a_failed_guardrail(fakes, spans):
    async with Toolbox() as toolbox:
        await assess(CASE, context(toolbox, scripted_team(classification="possible_new_signal")))
    tracing.client().flush()
    checks = [s for s in spans.get_finished_spans() if s.name == "writer answer check"]
    levels = sorted(s.attributes.get("langfuse.observation.level", "DEFAULT") for s in checks)
    assert levels == ["DEFAULT", "WARNING"]  # rejected once, then accepted


def test_tracing_is_off_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    monkeypatch.setattr(tracing, "_client", None)
    assert tracing.client() is None
    with tracing.observation("x", "span") as obs:
        assert obs is tracing.NOOP


def test_pv_tracing_off_wins_over_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setenv("PV_TRACING", "off")
    assert tracing.enabled() is False
