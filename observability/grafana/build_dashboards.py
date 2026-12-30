"""Build the Grafana dashboards and alert rules from code.

    python observability/grafana/build_dashboards.py

Writes dashboards/*.json and provisioning/alerting/pv-rules.yaml. Grafana loads
them read-only (allowUiUpdates: false): change this file and rebuild, rather
than editing panels in the UI.

Three dashboards:
- Overview: volume, outcomes, out-of-scope requests, refusals, latency, cost, quality.
- System health: public APIs, cache, rate limits, MCP tools, model errors, the metrics pipeline.
- Agents and models: per-agent and per-model latency, tokens, cost and rejected answers.

The traffic is low and bursty (a run every few minutes, or an evaluation batch),
so ratios and percentiles use a selectable window ($window, default 1h)
instead of a 1-minute rate that would be empty most of the time.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DS = {"type": "prometheus", "uid": "pv-prometheus"}
RUN = 'system=~"$system", entrypoint=~"$entrypoint"'  # filter for run-level metrics

# Colors for outcomes, so the same state reads the same on every panel
OUTCOME_COLORS = {"answered": "green", "partial": "yellow", "out_of_scope": "blue",
                  "no_answer": "orange", "error": "red"}


class Layout:
    """Places panels left to right, wrapping at Grafana's 24-column grid."""

    def __init__(self) -> None:
        self.x = 0
        self.y = 0
        self.row_h = 0
        self.panels: list[dict[str, Any]] = []
        self.next_id = 1

    def add(self, panel: dict[str, Any], w: int, h: int) -> None:
        if self.x + w > 24:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        panel["id"] = self.next_id
        self.next_id += 1
        panel["gridPos"] = {"x": self.x, "y": self.y, "w": w, "h": h}
        self.panels.append(panel)
        self.x += w
        self.row_h = max(self.row_h, h)

    def row(self, title: str) -> None:
        if self.x:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        self.panels.append({"type": "row", "title": title, "id": self.next_id, "collapsed": False,
                            "gridPos": {"x": 0, "y": self.y, "w": 24, "h": 1}, "panels": []})
        self.next_id += 1
        self.y += 1


def target(expr: str, legend: str = "", ref: str = "A", instant: bool = False) -> dict[str, Any]:
    t: dict[str, Any] = {"datasource": DS, "refId": ref, "expr": expr, "legendFormat": legend or "__auto"}
    if instant:
        t.update(instant=True, range=False, format="table")
    return t


def thresholds(steps: list[tuple[float | None, str]]) -> dict[str, Any]:
    return {"mode": "absolute", "steps": [{"value": v, "color": c} for v, c in steps]}


def stat(title: str, expr: str, unit: str, *, desc: str, decimals: int | None = None,
         steps: list[tuple[float | None, str]] | None = None, mappings: list[dict] | None = None) -> dict[str, Any]:
    defaults: dict[str, Any] = {"unit": unit, "thresholds": thresholds(steps or [(None, "blue")]),
                                "color": {"mode": "thresholds"}, "noValue": "0"}
    if decimals is not None:
        defaults["decimals"] = decimals
    if mappings:
        defaults["mappings"] = mappings
    return {"type": "stat", "title": title, "description": desc, "datasource": DS,
            "targets": [target(expr, instant=True)],
            "fieldConfig": {"defaults": defaults, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "colorMode": "value", "graphMode": "none", "textMode": "value", "justifyMode": "center"}}


def series(title: str, targets: list[dict[str, Any]], unit: str, *, desc: str, bars: bool = False,
           stack: bool = False, overrides: list[dict] | None = None, min_interval: str | None = None,
           decimals: int | None = None) -> dict[str, Any]:
    custom: dict[str, Any] = {"drawStyle": "bars" if bars else "line", "lineWidth": 2,
                              "fillOpacity": 70 if bars else 10, "spanNulls": True, "showPoints": "auto",
                              "pointSize": 4, "stacking": {"mode": "normal" if stack else "none"}}
    defaults: dict[str, Any] = {"unit": unit, "custom": custom, "color": {"mode": "palette-classic"}, "min": 0}
    if decimals is not None:
        defaults["decimals"] = decimals
    if unit == "percentunit":
        defaults["max"] = 1  # a ratio: keep the axis at 0-100%
    panel = {"type": "timeseries", "title": title, "description": desc, "datasource": DS, "targets": targets,
             "fieldConfig": {"defaults": defaults, "overrides": overrides or []},
             "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                         "tooltip": {"mode": "multi", "sort": "desc"}}}
    if min_interval:
        panel["interval"] = min_interval
    return panel


def bars_by(title: str, expr: str, legend: str, unit: str, *, desc: str,
            overrides: list[dict] | None = None, decimals: int | None = 0) -> dict[str, Any]:
    """A horizontal bar per label value, totalled over the dashboard's time range."""
    defaults: dict[str, Any] = {"unit": unit, "color": {"mode": "palette-classic"}, "min": 0}
    if decimals is not None:
        defaults["decimals"] = decimals
    t = target(expr, legend)
    t.update(instant=True, range=False)
    return {"type": "bargauge", "title": title, "description": desc, "datasource": DS, "targets": [t],
            "fieldConfig": {"defaults": defaults, "overrides": overrides or []},
            "options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True,
                        "valueMode": "color", "namePlacement": "left", "sizing": "auto",
                        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}}


def color_by_name(colors: dict[str, str]) -> list[dict[str, Any]]:
    return [{"matcher": {"id": "byName", "options": name},
             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]}
            for name, color in colors.items()]


def query_var(name: str, label: str, metric: str, label_name: str) -> dict[str, Any]:
    return {"name": name, "label": label, "type": "query", "datasource": DS,
            "query": {"query": f"label_values({metric}, {label_name})", "refId": name},
            "definition": f"label_values({metric}, {label_name})",
            "multi": True, "includeAll": True, "allValue": ".*", "refresh": 2, "sort": 1,
            "current": {"selected": True, "text": ["All"], "value": ["$__all"]}}


WINDOW_VAR = {
    "name": "window", "label": "Window for rates and percentiles", "type": "custom",
    "query": "15m,1h,6h,1d", "current": {"selected": True, "text": "1h", "value": "1h"},
    "options": [{"text": v, "value": v, "selected": v == "1h"} for v in ("15m", "1h", "6h", "1d")],
}


def dashboard(uid: str, title: str, description: str, layout: Layout, variables: list[dict[str, Any]],
              links: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "uid": uid, "title": title, "description": description, "tags": ["pv-signal-agents"],
        "timezone": "browser", "schemaVersion": 41, "version": 1, "editable": False,
        "time": {"from": "now-24h", "to": "now"}, "refresh": "30s",
        "templating": {"list": variables}, "annotations": {"list": []},
        "links": links, "panels": layout.panels,
    }


LINKS = [{"type": "dashboards", "tags": ["pv-signal-agents"], "asDropdown": False, "title": "PV dashboards",
          "includeVars": False, "keepTime": True}]


# --- Overview ----------------------------------------------------------------------------------


def overview() -> dict[str, Any]:
    L = Layout()
    total = f"sum(increase(pv_runs_total{{{RUN}}}[$__range]))"
    L.add(stat("Runs", total, "none", decimals=0,
               desc="Assessment runs that ended in the time range, from any entry point (CLI, app, evaluation)."), 6, 3)
    L.add(stat("Answered", f'sum(increase(pv_runs_total{{{RUN}, outcome="answered"}}[$__range])) / {total}',
               "percentunit", decimals=0, steps=[(None, "red"), (0.6, "orange"), (0.8, "green")],
               desc="Share of runs that ended with a full assessment from every source. Out-of-scope "
                    "requests count against it."), 6, 3)
    L.add(stat("Out of scope", f"sum(increase(pv_out_of_scope_total{{{RUN}}}[$__range]))", "none", decimals=0,
               steps=[(None, "blue")],
               desc="Requests the system could not assess: drug not in RxNorm, a combination product, or an "
                    "event with no FAERS term. Stopped before any model call, at no cost."), 6, 3)
    L.add(stat("Model refusals", "sum(increase(pv_llm_refusals_total[$__range]))", "none", decimals=0,
               steps=[(None, "green"), (1, "orange")],
               desc="Model replies that refused, or that the provider's content filter cut."), 6, 3)
    L.add(stat("Failed runs", f'sum(increase(pv_runs_total{{{RUN}, outcome=~"no_answer|error"}}[$__range]))',
               "none", decimals=0, steps=[(None, "green"), (1, "red")],
               desc="Runs with no assessment: the writer failed, the budget ran out, or the run raised."), 6, 3)
    L.add(stat("p95 run time", "histogram_quantile(0.95, sum by (le) (increase(pv_run_duration_seconds_bucket"
               f'{{{RUN}, outcome=~"answered|partial"}}[$__range])))', "s", decimals=0,
               steps=[(None, "green"), (120, "orange"), (300, "red")],
               desc="95th percentile wall time of runs that produced an assessment."), 6, 3)
    L.add(stat("Cost per run", f"sum(increase(pv_run_cost_usd_sum{{{RUN}}}[$__range])) / "
               f"sum(increase(pv_run_cost_usd_count{{{RUN}}}[$__range]))", "currencyUSD", decimals=4,
               steps=[(None, "green"), (0.05, "orange"), (0.1, "red")],
               desc="Average model cost of one run, as OpenRouter reports it. The default cap is $0.10."), 6, 3)
    L.add(stat("Spend", f"sum(increase(pv_run_cost_usd_sum{{{RUN}}}[$__range]))", "currencyUSD", decimals=3,
               desc="Total model spend in the time range."), 6, 3)

    L.row("Traffic and outcomes")
    L.add(series("Runs by outcome", [target(f"sum by (outcome) (increase(pv_runs_total{{{RUN}}}[$__interval]))",
                                            "{{outcome}}")], "none", bars=True, stack=True, min_interval="5m",
                 decimals=0, overrides=color_by_name(OUTCOME_COLORS),
                 desc="answered: full assessment. partial: an assessment, but a source or the critic failed. "
                      "out_of_scope: could not be assessed. no_answer: no assessment. error: the run raised."),
          12, 8)
    L.add(series("Out-of-scope requests by reason",
                 [target(f"sum by (reason) (increase(pv_out_of_scope_total{{{RUN}}}[$__interval]))", "{{reason}}")],
                 "none", bars=True, stack=True, min_interval="5m", decimals=0,
                 desc="Why the normalize step stopped a run. Many drug_not_found may mean misspellings or "
                      "brand names RxNorm does not know. invalid_input: refused by the input checks "
                      "(not shaped like a drug or event name; a spike may be prompt-injection attempts)."), 12, 8)
    L.add(bars_by("Classifications", f"sum by (classification) (increase(pv_assessments_total{{{RUN}}}[$__range]))",
                  "{{classification}}", "none",
                  desc="What the finished assessments concluded. A sudden shift (e.g. many possible_new_signal) "
                       "is worth a look in Langfuse."), 8, 8)
    L.add(bars_by("Runs by system and entry point",
                  f"sum by (system, entrypoint) (increase(pv_runs_total{{{RUN}}}[$__range]))",
                  "{{system}} / {{entrypoint}}", "none",
                  desc="multi_agent_critic is the full system; single_agent and multi_agent are evaluation "
                       "baselines."), 8, 8)
    L.add(bars_by("Agents that failed inside a run",
                  f"sum by (agent) (increase(pv_agent_failures_total{{{RUN}}}[$__range]))", "{{agent}}", "none",
                  desc="A failed specialist makes the run partial; a failed writer means no answer."), 8, 8)

    L.row("Latency")
    L.add(series("Run time by system (p50, p95)", [
        target("histogram_quantile(0.5, sum by (le, system) (rate(pv_run_duration_seconds_bucket"
               f'{{{RUN}, outcome=~"answered|partial"}}[$window])))', "p50 {{system}}", "A"),
        target("histogram_quantile(0.95, sum by (le, system) (rate(pv_run_duration_seconds_bucket"
               f'{{{RUN}, outcome=~"answered|partial"}}[$window])))', "p95 {{system}}", "B"),
    ], "s", desc="Wall time of runs that produced an assessment, over the selected window."), 12, 8)
    L.add(series("Model call time by agent (p95)", [
        target("histogram_quantile(0.95, sum by (le, agent) (rate(pv_llm_duration_seconds_bucket[$window])))",
               "{{agent}}")], "s",
        desc="The writer and critic read every source's evidence, so their calls are the longest."), 12, 8)

    L.row("Cost and tokens")
    L.add(series("Spend by model", [target("sum by (model) (increase(pv_llm_cost_usd_total[$__interval]))",
                                           "{{model}}")], "currencyUSD", bars=True, stack=True, min_interval="5m",
                 desc="Model spend per time bucket, as OpenRouter reports it."), 8, 8)
    L.add(series("Cost per run (p50, p95)", [
        target(f"histogram_quantile(0.5, sum by (le) (rate(pv_run_cost_usd_bucket{{{RUN}}}[$window])))", "p50", "A"),
        target(f"histogram_quantile(0.95, sum by (le) (rate(pv_run_cost_usd_bucket{{{RUN}}}[$window])))", "p95", "B"),
    ], "currencyUSD", desc="Estimated from histogram buckets, so values are approximate."), 8, 8)
    L.add(series("Tokens", [target("sum by (direction) (increase(pv_llm_tokens_total[$__interval]))",
                                   "{{direction}}")], "short", bars=True, stack=True, min_interval="5m",
                 desc="Input tokens dominate: each agent re-reads its tool results on every turn."), 8, 8)

    L.row("Quality and guardrails")
    L.add(series("Answers rejected by code checks", [
        target("sum by (reason) (increase(pv_answers_rejected_total[$__interval]))", "{{reason}}")],
        "none", bars=True, stack=True, min_interval="5m", decimals=0,
        overrides=color_by_name({"invalid_citation": "red", "rule": "orange", "schema": "yellow"}),
        desc="Hallucination guard. invalid_citation: an answer cited an evidence_id no tool returned. rule: it broke "
             "a classification rule. schema: wrong shape. Each one went back to the agent to fix."), 12, 8)
    L.add(series("Refusals and replies without a tool call", [
        target("sum by (agent) (increase(pv_llm_refusals_total[$__interval]))", "refused: {{agent}}", "A"),
        target("sum by (agent) (increase(pv_llm_no_tool_call_total[$__interval]))", "no tool call: {{agent}}", "B"),
    ], "none", bars=True, stack=True, min_interval="5m", decimals=0,
        desc="Every turn must call a tool. Free-text replies are sent back with a reminder; refusals are flagged "
             "in the run's trace."), 12, 8)
    L.add(bars_by("Critic's final verdict", f"sum by (verdict) (increase(pv_critic_final_verdicts_total{{{RUN}}}"
                  "[$__range]))", "{{verdict}}", "none",
                  overrides=color_by_name({"approve": "green", "revise": "orange", "error": "red"}),
                  desc="revise as the final verdict means the revision limit was reached with issues still open."),
          6, 7)
    L.add(bars_by("Unresolved must-fix issues", f"sum by (kind) (increase(pv_unresolved_issues_total{{{RUN}}}"
                  "[$__range]))", "{{kind}}", "none",
                  desc="Issues the critic still flagged when the run ended; the report lists them."), 6, 7)
    L.add(stat("Revisions per reviewed run", f"sum(increase(pv_revisions_total{{{RUN}}}[$__range])) / "
               f"sum(increase(pv_critic_final_verdicts_total{{{RUN}}}[$__range]))", "none", decimals=2,
               steps=[(None, "green"), (1, "orange"), (1.5, "red")],
               desc="How often the critic sends the draft back. The limit is 2."), 6, 7)
    L.add(stat("Budget stops", "sum(increase(pv_budget_stops_total[$__range]))", "none", decimals=0,
               steps=[(None, "green"), (1, "orange")],
               desc="Runs stopped by the per-run spending or tool-call limit."), 6, 7)

    return dashboard("pv-overview", "PV signal agents: overview",
                     "Volume, outcomes, out-of-scope requests, refusals, latency, cost and answer quality.",
                     L, [query_var("system", "System", "pv_runs_total", "system"),
                         query_var("entrypoint", "Entry point", "pv_runs_total", "entrypoint"), WINDOW_VAR], LINKS)


# --- System health -------------------------------------------------------------------------------


def health() -> dict[str, Any]:
    L = Layout()
    upstream = 'pv_api_requests_total{result!="cache_hit"}'
    L.add(stat("Metrics pipeline", 'up{job="otel-collector"}', "none",
               steps=[(None, "red"), (1, "green")],
               mappings=[{"type": "value", "options": {"0": {"text": "DOWN"}, "1": {"text": "UP"}}}],
               desc="Is Prometheus reaching the OpenTelemetry Collector? If DOWN, no app metrics arrive."), 4, 4)
    L.add(stat("Public API errors", f'sum(increase(pv_api_requests_total{{result=~"http_error|network_error"}}'
               f"[$__range])) / sum(increase({upstream}[$__range]))", "percentunit", decimals=1,
               steps=[(None, "green"), (0.02, "orange"), (0.1, "red")],
               desc="Share of network requests to openFDA, PubMed, ClinicalTrials.gov and RxNorm that failed "
                    "after retries. 404s the tools expect are not errors."), 4, 4)
    L.add(stat("Cache hit rate", 'sum(increase(pv_api_requests_total{result="cache_hit"}[$__range])) / '
               "sum(increase(pv_api_requests_total[$__range]))", "percentunit", decimals=0,
               steps=[(None, "orange"), (0.3, "green")],
               desc="Responses served from the local SQLite cache (30-day TTL). Repeat assessments and "
                    "evaluation reruns should be mostly cache hits."), 4, 4)
    L.add(stat("Model call errors", "sum(increase(pv_llm_errors_total[$__range])) / "
               "(sum(increase(pv_llm_calls_total[$__range])) + sum(increase(pv_llm_errors_total[$__range])))",
               "percentunit", decimals=1, steps=[(None, "green"), (0.01, "orange"), (0.05, "red")],
               desc="Model calls that raised after the client's own retries: timeouts, rate limits, "
                    "no credit left on OpenRouter."), 4, 4)
    L.add(stat("Tool errors", 'sum(increase(pv_tool_calls_total{status="error"}[$__range])) / '
               "sum(increase(pv_tool_calls_total[$__range]))", "percentunit", decimals=1,
               steps=[(None, "green"), (0.05, "orange"), (0.15, "red")],
               desc="MCP tool calls that returned an error envelope (upstream failure, bad input...)."), 4, 4)
    L.add(stat("429 retries", 'sum(increase(pv_api_retries_total{reason="429"}[$__range]))', "none", decimals=0,
               steps=[(None, "green"), (1, "orange"), (20, "red")],
               desc="Times a public API said 'too many requests'. The per-host rate limits should keep this "
                    "near zero; add API keys (OPENFDA_API_KEY, NCBI_API_KEY) for higher limits."), 4, 4)

    L.row("Public APIs (openFDA, PubMed, ClinicalTrials.gov, RxNorm)")
    L.add(series("Requests by host and result", [
        target("sum by (host, result) (increase(pv_api_requests_total[$__interval]))", "{{host}} {{result}}")],
        "none", bars=True, stack=True, min_interval="5m", decimals=0,
        desc="cache_hit: served locally. ok / not_found: answered by the API. http_error / network_error: failed "
             "after retries."), 12, 8)
    L.add(series("Error rate by host", [
        # "or ... * 0" shows 0% for a host with traffic but no errors, instead of no line
        target('(sum by (host) (rate(pv_api_requests_total{result=~"http_error|network_error"}[$window])) '
               'or sum by (host) (rate(pv_api_requests_total{result!="cache_hit"}[$window])) * 0) / '
               'sum by (host) (rate(pv_api_requests_total{result!="cache_hit"}[$window]))', "{{host}}")],
        "percentunit", desc="Failed share of network requests per API, over the selected window."), 12, 8)
    L.add(series("Latency by host (p95, retries included)", [
        target("histogram_quantile(0.95, sum by (le, host) (rate(pv_api_duration_seconds_bucket[$window])))",
               "{{host}}")], "s",
        desc="Includes our own rate-limit waits and retry back-off, so a jump often means retries."), 8, 8)
    L.add(series("Retries by host and reason", [
        target("sum by (host, reason) (increase(pv_api_retries_total[$__interval]))", "{{host}} {{reason}}")],
        "none", bars=True, stack=True, min_interval="5m", decimals=0,
        desc="Reasons are HTTP statuses (429, 500, 502, 503, 504) or network."), 8, 8)
    L.add(series("Waiting for rate limits", [
        target("sum by (host) (increase(pv_rate_limit_wait_seconds_total[$__interval]))", "{{host}}")],
        "s", bars=True, stack=True, min_interval="5m",
        desc="Seconds spent pausing to stay under each API's published limit (e.g. ClinicalTrials.gov ~50/min)."),
          8, 8)
    L.add(series("Cache hit rate by host", [
        target('sum by (host) (rate(pv_api_requests_total{result="cache_hit"}[$window])) / '
               "sum by (host) (rate(pv_api_requests_total[$window]))", "{{host}}")], "percentunit",
        desc="Low hit rates mean new drugs or events, or an expired cache."), 24, 7)

    L.row("MCP tools")
    L.add(series("Tool calls by status", [
        target("sum by (status) (increase(pv_tool_calls_total[$__interval]))", "{{status}}")],
        "none", bars=True, stack=True, min_interval="5m", decimals=0,
        overrides=color_by_name({"ok": "green", "not_found": "blue", "error": "red"}),
        desc="Every tool call, from the agents or from any MCP client (Claude Desktop, ...)."), 8, 8)
    L.add(series("Tool latency (p95)", [
        target("histogram_quantile(0.95, sum by (le, tool) (rate(pv_tool_duration_seconds_bucket[$window])))",
               "{{tool}}")], "s", desc="Time inside the MCP server, API calls and cache lookups included."), 8, 8)
    L.add(bars_by("Tool errors by code",
                  'sum by (tool, error_code) (increase(pv_tool_calls_total{status="error"}[$__range]))',
                  "{{tool}}: {{error_code}}", "none",
                  desc="upstream_error: a public API failed. invalid_input: bad arguments from the caller. "
                       "internal_error: a bug."), 8, 8)

    L.row("Models and runs")
    L.add(series("Model call errors by type", [
        target("sum by (error_type) (increase(pv_llm_errors_total[$__interval]))", "{{error_type}}")],
        "none", bars=True, stack=True, min_interval="5m", decimals=0,
        desc="Exception class of failed model calls (APITimeoutError, RateLimitError, APIStatusError...)."), 8, 8)
    L.add(series("Agent failures", [
        target("sum by (agent) (increase(pv_agent_failures_total[$__interval]))", "{{agent}}")],
        "none", bars=True, stack=True, min_interval="5m", decimals=0,
        desc="Agents that gave up or hit the budget inside a run."), 8, 8)
    L.add(series("Runs that raised or gave no answer", [
        target('sum by (outcome) (increase(pv_runs_total{outcome=~"error|no_answer"}[$__interval]))',
               "{{outcome}}")], "none", bars=True, stack=True, min_interval="5m", decimals=0,
        overrides=color_by_name(OUTCOME_COLORS),
        desc="error usually means a model call failed past its retries; no_answer, that the writer did not finish."),
          8, 8)

    L.row("Metrics pipeline (OpenTelemetry Collector)")
    L.add(series("Metric points received and refused", [
        target('sum(rate({__name__=~"otelcol_receiver_accepted_metric_points(_total)?"}[$window]))', "accepted", "A"),
        target('sum(rate({__name__=~"otelcol_receiver_refused_metric_points(_total)?"}[$window]))', "refused", "B"),
        target('sum(rate({__name__=~"otelcol_receiver_failed_metric_points(_total)?"}[$window]))', "failed", "C"),
    ], "short", desc="Points per second the collector took from the app. Refused or failed points are lost."),
          12, 7)
    L.add(series("Collector memory", [
        target('{__name__="otelcol_process_memory_rss"}', "RSS")], "bytes",
        desc="The memory_limiter starts refusing data at 200 MiB."), 12, 7)

    return dashboard("pv-health", "PV signal agents: system health",
                     "Public APIs, cache, rate limits, MCP tools, model errors and the metrics pipeline.",
                     L, [WINDOW_VAR], LINKS)


# --- Agents and models ------------------------------------------------------------------------------


def agents() -> dict[str, Any]:
    L = Layout()
    sel = 'agent=~"$agent", model=~"$model"'
    L.add(bars_by("Model calls by agent", f"sum by (agent) (increase(pv_llm_calls_total{{{sel}}}[$__range]))",
                  "{{agent}}", "none", desc="How many turns each agent took in the time range."), 8, 8)
    L.add(bars_by("Spend by agent", f"sum by (agent) (increase(pv_llm_cost_usd_total{{{sel}}}[$__range]))",
                  "{{agent}}", "currencyUSD", decimals=4, desc="Where the money goes."), 8, 8)
    L.add(bars_by("Tokens per call by agent",
                  f"sum by (agent) (increase(pv_llm_tokens_total{{{sel}}}[$__range])) / "
                  f"sum by (agent) (increase(pv_llm_calls_total{{{sel}}}[$__range]))", "{{agent}}", "short",
                  desc="Input plus output tokens per model call. Large values point at long tool results."), 8, 8)

    L.add(series("Model call time by agent (p50)", [
        target(f"histogram_quantile(0.5, sum by (le, agent) (rate(pv_llm_duration_seconds_bucket{{{sel}}}[$window])))",
               "{{agent}}")], "s", desc="Median latency of one model call."), 12, 8)
    L.add(series("Model call time by model (p95)", [
        target(f"histogram_quantile(0.95, sum by (le, model) (rate(pv_llm_duration_seconds_bucket{{{sel}}}"
               "[$window])))", "{{model}}")], "s", desc="Compare models when you change MODEL_* in .env."), 12, 8)
    L.add(series("Tokens by agent and direction", [
        target(f"sum by (agent, direction) (increase(pv_llm_tokens_total{{{sel}}}[$__interval]))",
               "{{agent}} {{direction}}")], "short", bars=True, stack=True, min_interval="5m",
        desc="Token use per time bucket."), 12, 8)
    L.add(series("Spend by agent", [
        target(f"sum by (agent) (increase(pv_llm_cost_usd_total{{{sel}}}[$__interval]))", "{{agent}}")],
        "currencyUSD", bars=True, stack=True, min_interval="5m", desc="Model spend per time bucket."), 12, 8)

    L.row("Answers rejected and off-protocol replies")
    L.add(series("Rejected answers by agent and reason", [
        target('sum by (agent, reason) (increase(pv_answers_rejected_total{agent=~"$agent"}[$__interval]))',
               "{{agent}} {{reason}}")], "none", bars=True, stack=True, min_interval="5m", decimals=0,
        desc="Code refused the agent's submitted answer and sent it back with the reasons."), 12, 8)
    L.add(bars_by("Rejected answers per model call, by agent",
                  '(sum by (agent) (increase(pv_answers_rejected_total{agent=~"$agent"}[$__range])) '
                  'or sum by (agent) (increase(pv_llm_calls_total{agent=~"$agent"}[$__range])) * 0) / '
                  'sum by (agent) (increase(pv_llm_calls_total{agent=~"$agent"}[$__range]))', "{{agent}}",
                  "percentunit", decimals=1,
                  desc="Rejections as a share of the agent's model calls: how often its first try is wrong."), 12, 8)

    return dashboard("pv-agents", "PV signal agents: agents and models",
                     "Per-agent and per-model latency, tokens, cost and rejected answers.",
                     L, [query_var("agent", "Agent", "pv_llm_calls_total", "agent"),
                         query_var("model", "Model", "pv_llm_calls_total", "model"), WINDOW_VAR], LINKS)


# --- Alert rules -----------------------------------------------------------------------------------

ALERTS = [
    # uid, title, PromQL giving one number, comparison, threshold, for, severity, summary
    ("pv-pipeline-down", "Metrics pipeline down", 'up{job="otel-collector"}', "lt", 1, "2m", "critical",
     "Prometheus cannot reach the OpenTelemetry Collector, so no app metrics arrive."),
    ("pv-api-errors", "Public API error rate above 10%",
     '(sum(increase(pv_api_requests_total{result=~"http_error|network_error"}[15m])) / '
     'sum(increase(pv_api_requests_total{result!="cache_hit"}[15m]))) and on() '
     '(sum(increase(pv_api_requests_total{result!="cache_hit"}[15m])) >= 10)',
     "gt", 0.10, "5m", "warning",
     "More than 10% of requests to openFDA, PubMed, ClinicalTrials.gov or RxNorm failed after retries (15 min)."),
    ("pv-llm-errors", "Model calls failing", "sum(increase(pv_llm_errors_total[15m]))", "gt", 2, "0s", "warning",
     "More than 2 model calls raised in 15 minutes: check OpenRouter credit, rate limits and the model id."),
    ("pv-failed-runs", "Runs ending without an answer",
     'sum(increase(pv_runs_total{outcome=~"error|no_answer"}[1h]))', "gt", 2, "0s", "warning",
     "More than 2 runs in the last hour ended with no assessment. Open the runs in Langfuse to see why."),
    ("pv-refusals", "Model refusals", "sum(increase(pv_llm_refusals_total[1h]))", "gt", 0, "0s", "info",
     "A model refused or was filtered in the last hour. Read the generation in Langfuse."),
]


def alert_rules_yaml() -> str:
    lines = [
        "# Built by observability/grafana/build_dashboards.py; edit that file, not this one.",
        "# No contact point is configured: alerts show as firing in Grafana (Alerting > Alert rules).",
        "apiVersion: 1", "groups:", "- orgId: 1", "  name: pv-signal-agents", "  folder: PV signal agents",
        "  interval: 1m", "  rules:",
    ]
    for uid, title, expr, op, value, for_, severity, summary in ALERTS:
        no_data = "Alerting" if uid == "pv-pipeline-down" else "OK"
        lines += [
            f"  - uid: {uid}", f"    title: {json.dumps(title)}", "    condition: C", "    data:",
            "    - refId: A", "      relativeTimeRange: {from: 3600, to: 0}", f"      datasourceUid: {DS['uid']}",
            "      model:", "        refId: A", f"        expr: {json.dumps(expr)}", "        instant: true",
            "        range: false",
            "    - refId: B", "      datasourceUid: __expr__", "      model:", "        refId: B",
            "        type: reduce", "        expression: A", "        reducer: last", "        settings: {mode: dropNN}",
            "    - refId: C", "      datasourceUid: __expr__", "      model:", "        refId: C",
            "        type: threshold", "        expression: B", "        conditions:",
            f"        - evaluator: {{type: {op}, params: [{value}]}}",
            f"    noDataState: {no_data}", "    execErrState: Error", f"    for: {for_}",
            "    annotations:", f"      summary: {json.dumps(summary)}",
            "    labels:", f"      severity: {severity}", "      service: pv-signal-agents",
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    out = HERE / "dashboards"
    out.mkdir(exist_ok=True)
    for name, build in (("pv-overview", overview), ("pv-health", health), ("pv-agents", agents)):
        (out / f"{name}.json").write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8")
    (HERE / "provisioning" / "alerting" / "pv-rules.yaml").write_text(alert_rules_yaml(), encoding="utf-8")
    print(f"Wrote 3 dashboards to {out} and the alert rules")


if __name__ == "__main__":
    main()
