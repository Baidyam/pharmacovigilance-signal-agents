"""Metrics for Prometheus and Grafana, sent with OpenTelemetry.

Off unless ``PV_OTLP_ENDPOINT`` is set (e.g. ``http://localhost:4318``, the
collector in ``observability/compose.yaml``). When it is off, every function
here is a cheap no-op, so the code paths that record metrics never change.

Why OpenTelemetry and a collector rather than a ``/metrics`` endpoint: most
runs are short processes (``pv-assess``, ``pv-eval``) that exit before
Prometheus could scrape them. Each process pushes *delta* counts to the
collector, which adds them up into one running total per series
(``deltatocumulative``) and serves that to Prometheus. Totals from many short
processes, the Streamlit app and the MCP server therefore land in the same
series, and ``increase()`` in Grafana sees every run.

Label values are kept to small fixed sets (agent, tool, host, outcome...), never
drug or event names, so the number of series stays bounded.
"""

from __future__ import annotations

import atexit
import logging
import os
from typing import Any

from opentelemetry import metrics

from pv_agents import __version__, config  # noqa: F401 - config loads .env

log = logging.getLogger(__name__)

SERVICE_NAME = "pv-signal-agents"
_entrypoint = "library"
_provider: Any = None  # the SDK MeterProvider once set up

# Bucket edges, in seconds or dollars, sized for this system's real ranges
RUN_SECONDS = [5, 10, 20, 30, 45, 60, 90, 120, 180, 300, 600]
LLM_SECONDS = [0.5, 1, 2, 3, 5, 8, 13, 20, 30, 60, 120]
CALL_SECONDS = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60]
RUN_DOLLARS = [0.001, 0.0025, 0.005, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.5]


def endpoint() -> str | None:
    value = os.environ.get("PV_OTLP_ENDPOINT", "").strip().rstrip("/")
    return value or None


def setup(entrypoint: str) -> bool:
    """Start exporting metrics for this process. Safe to call more than once.

    ``entrypoint`` (cli, eval, ui, mcp) becomes a label on run metrics, so the
    dashboards can tell the app's traffic from evaluation batches.
    Returns whether metrics are exported.
    """
    global _entrypoint, _provider
    _entrypoint = entrypoint
    url = endpoint()
    if url is None or _provider is not None:
        return _provider is not None
    if not _reachable(url):
        # Otherwise every export retries for seconds and logs a warning, and exit waits on it
        log.warning("metrics collector not reachable at %s; metrics are off for this process "
                    "(start it with: docker compose -f observability/compose.yaml --env-file .env up -d)", url)
        return False
    try:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.sdk.metrics import Counter, Histogram, MeterProvider, UpDownCounter
        from opentelemetry.sdk.metrics.export import AggregationTemporality, PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
    except ImportError:  # pragma: no cover - the packages are dependencies
        log.warning("PV_OTLP_ENDPOINT is set but the OpenTelemetry SDK is not installed")
        return False

    delta = AggregationTemporality.DELTA
    exporter = OTLPMetricExporter(
        endpoint=f"{url}/v1/metrics",
        preferred_temporality={Counter: delta, UpDownCounter: delta, Histogram: delta},
        timeout=5,
    )
    interval = int(float(os.environ.get("PV_METRICS_INTERVAL_SECONDS", "10")) * 1000)
    reader = PeriodicExportingMetricReader(exporter, export_interval_millis=interval)
    # One fixed instance id for every process, so their deltas add into the same
    # series. (The SDK would otherwise give each process a random id, and a
    # short CLI run would become a one-sample series that increase() cannot see.)
    resource = Resource.create({"service.name": SERVICE_NAME, "service.version": __version__,
                                "service.instance.id": "all"})
    # shutdown_on_exit=False: our own atexit hook below does it (the SDK's would run it twice)
    use_provider(MeterProvider(resource=resource, metric_readers=[reader], shutdown_on_exit=False))
    atexit.register(shutdown)
    log.info("exporting metrics to %s every %ss", url, interval // 1000)
    return True


def use_provider(provider: Any) -> None:
    """Record into this MeterProvider (tests pass one with an in-memory reader)."""
    global _provider
    _provider = provider
    _instruments.clear()  # instruments made before were bound to the old provider


def _reachable(url: str, timeout: float = 0.5) -> bool:
    """Can we open a TCP connection to the collector? A quick check, not a health probe."""
    import socket
    from urllib.parse import urlparse

    parsed = urlparse(url)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((parsed.hostname or "localhost", port), timeout=timeout):
            return True
    except OSError:
        return False


def shutdown() -> None:
    """Send what is left and stop. Called at exit; short CLI runs depend on it."""
    if _provider is not None:
        try:
            _provider.shutdown(timeout_millis=5000)
        except Exception:  # noqa: BLE001 - never fail a run over metrics
            log.debug("metrics shutdown failed", exc_info=True)
        use_provider(None)


def entrypoint() -> str:
    return _entrypoint


# --- Instruments -------------------------------------------------------------------------

_instruments: dict[str, Any] = {}


def _meter() -> metrics.Meter:
    # Our own provider, not the global one: Langfuse's OpenTelemetry setup stays separate,
    # and with no provider the global default hands out no-op instruments
    provider = _provider or metrics.get_meter_provider()
    return provider.get_meter("pv_agents", __version__)


def _counter(name: str, description: str) -> Any:
    if name not in _instruments:
        _instruments[name] = _meter().create_counter(name, unit="1", description=description)
    return _instruments[name]


def _histogram(name: str, unit: str, description: str, buckets: list[float]) -> Any:
    if name not in _instruments:
        _instruments[name] = _meter().create_histogram(
            name, unit=unit, description=description, explicit_bucket_boundaries_advisory=buckets
        )
    return _instruments[name]


def _safe(fn):
    """Metrics must never break a run: log and carry on."""

    def wrapper(*args: Any, **kwargs: Any) -> None:
        try:
            fn(*args, **kwargs)
        except Exception:  # noqa: BLE001
            log.debug("recording metric %s failed", fn.__name__, exc_info=True)

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


# --- Runs ----------------------------------------------------------------------------------


@_safe
def run_finished(
    *,
    system: str,
    outcome: str,
    seconds: float,
    cost_usd: float,
    classification: str | None = None,
    out_of_scope_reason: str | None = None,
    source_failures: list[str] | None = None,
    critic_verdict: str | None = None,
    revisions: int = 0,
    unresolved_issues: list[str] | None = None,
) -> None:
    """One assessment run ended. ``outcome``: answered, partial, out_of_scope, no_answer or error."""
    base = {"system": system, "entrypoint": _entrypoint}
    _counter("pv_runs", "Assessment runs, by how they ended").add(1, {**base, "outcome": outcome})
    _histogram("pv_run_duration", "s", "Wall time of one assessment run", RUN_SECONDS).record(
        seconds, {**base, "outcome": outcome})
    _histogram("pv_run_cost_usd", "1", "Model cost of one assessment run, in US dollars", RUN_DOLLARS).record(
        cost_usd, base)
    if classification:
        _counter("pv_assessments", "Finished assessments, by classification").add(
            1, {**base, "classification": classification})
    if out_of_scope_reason:
        _counter("pv_out_of_scope", "Requests the system could not assess, by reason").add(
            1, {**base, "reason": out_of_scope_reason})
    for agent in source_failures or []:
        _counter("pv_agent_failures", "Agents that failed inside a run").add(1, {**base, "agent": agent})
    if critic_verdict:
        _counter("pv_critic_final_verdicts", "The critic's last verdict on each run").add(
            1, {**base, "verdict": critic_verdict})
    if revisions:
        _counter("pv_revisions", "Writer revisions the critic asked for").add(revisions, base)
    for kind in unresolved_issues or []:
        _counter("pv_unresolved_issues", "must_fix issues still open when the run ended").add(
            1, {**base, "kind": kind})


@_safe
def budget_stop(kind: str) -> None:
    """A run hit its cost or tool-call limit (kind: cost or tool_calls)."""
    _counter("pv_budget_stops", "Runs stopped by the spending or tool-call limit").add(
        1, {"kind": kind, "entrypoint": _entrypoint})


# --- Models --------------------------------------------------------------------------------


@_safe
def llm_call(agent: str, model: str | None, seconds: float, input_tokens: int, output_tokens: int,
             cost_usd: float) -> None:
    labels = {"agent": agent, "model": model or "unknown"}
    _counter("pv_llm_calls", "Model calls").add(1, labels)
    _histogram("pv_llm_duration", "s", "Latency of one model call", LLM_SECONDS).record(seconds, labels)
    tokens = _counter("pv_llm_tokens", "Tokens used by model calls")
    tokens.add(int(input_tokens or 0), {**labels, "direction": "input"})
    tokens.add(int(output_tokens or 0), {**labels, "direction": "output"})
    _counter("pv_llm_cost_usd", "Model spend in US dollars, as OpenRouter reports it").add(float(cost_usd or 0), labels)


@_safe
def llm_error(agent: str, error_type: str) -> None:
    _counter("pv_llm_errors", "Model calls that raised (timeouts, rate limits, no credit)").add(
        1, {"agent": agent, "error_type": error_type})


@_safe
def llm_refusal(agent: str, model: str | None) -> None:
    _counter("pv_llm_refusals", "Model replies that refused or were blocked by a content filter").add(
        1, {"agent": agent, "model": model or "unknown"})


@_safe
def llm_off_protocol(agent: str) -> None:
    _counter("pv_llm_no_tool_call", "Model replies with free text instead of a tool call").add(1, {"agent": agent})


@_safe
def answer_rejected(agent: str, reason: str) -> None:
    """Code refused an agent's submitted answer (reason: schema, invalid_citation or rule)."""
    _counter("pv_answers_rejected", "Answers rejected by code checks before anyone saw them").add(
        1, {"agent": agent, "reason": reason})


# --- Tools and upstream APIs -------------------------------------------------------------------


@_safe
def tool_call(tool: str, status: str, seconds: float, error_code: str | None = None) -> None:
    labels = {"tool": tool, "status": status, "error_code": error_code or ""}
    _counter("pv_tool_calls", "MCP tool calls, by envelope status").add(1, labels)
    _histogram("pv_tool_duration", "s", "Latency of one MCP tool call", CALL_SECONDS).record(seconds, {"tool": tool})


@_safe
def api_request(host: str, result: str, seconds: float | None = None) -> None:
    """One response served to a tool. result: cache_hit, ok, not_found, http_error or network_error."""
    _counter("pv_api_requests", "Public API requests, including cache hits").add(1, {"host": host, "result": result})
    if seconds is not None:
        _histogram("pv_api_duration", "s", "Latency of one public API request, retries included",
                   CALL_SECONDS).record(seconds, {"host": host})


@_safe
def api_retry(host: str, reason: str) -> None:
    """A request is being retried (reason: an HTTP status like 429 or 503, or network)."""
    _counter("pv_api_retries", "Retries of public API requests").add(1, {"host": host, "reason": reason})


@_safe
def rate_limit_wait(host: str, seconds: float) -> None:
    _counter("pv_rate_limit_wait_seconds", "Time spent waiting for our own per-host rate limit").add(
        seconds, {"host": host})
