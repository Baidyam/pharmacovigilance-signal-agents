"""One place that turns a finished run into metrics (Prometheus) and a trace summary (Langfuse).

``assess`` and ``assess_single`` wrap their work in ``observe_run``, so every
entry point (CLI, evaluation, Streamlit app) is covered without code of its own.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pv_agents import telemetry, tracing

if TYPE_CHECKING:
    from pv_agents.agents.base import Case
    from pv_agents.agents.graph import RunResult
    from pv_agents.agents.trace import RunTrace


def out_of_scope_reason(stop_reason: str) -> str:
    """A fixed label for why normalize_case stopped a run (its messages, in graph.py)."""
    if stop_reason.startswith("Drug not recognised"):
        return "drug_not_found"
    if " is a combination of " in stop_reason:
        return "combination_product"
    if stop_reason.startswith("Event not found"):
        return "event_not_found"
    if stop_reason.startswith("Input not accepted"):
        return "invalid_input"
    return "other"


def outcome_of(result: RunResult) -> str:
    """answered, partial (an answer, but a source or the critic failed), out_of_scope or no_answer."""
    if result.stop_reason:
        return "out_of_scope"
    if result.assessment is None:
        return "no_answer"
    return "partial" if result.errors else "answered"


def critic_summary(result: RunResult) -> tuple[str | None, int, list[str]]:
    """(final verdict, revisions, kinds of must_fix issues left open), as the report shows them."""
    if not result.reviews:
        return None, 0, []
    last = result.reviews[-1]
    revisions = max(len(result.drafts) - 1, 0)
    open_kinds = [i["kind"] for i in last.get("issues", [])
                  if last["verdict"] == "revise" and i.get("severity") == "must_fix"]
    return last["verdict"], revisions, open_kinds


@dataclass
class ObservedRun:
    result: RunResult | None = None
    trace_url: str | None = None


@contextmanager
def observe_run(case: Case, trace: RunTrace, system: str) -> Iterator[ObservedRun]:
    """Wrap one run. Set ``.result`` before the block ends; an exception counts as outcome=error."""
    started = time.perf_counter()
    entry = telemetry.entrypoint()
    meta = {"system": system, "entrypoint": entry, "drug": case.drug, "event": case.event}
    observed = ObservedRun()
    with tracing.run(f"assess {case.drug} / {case.event}", tags=[system, entry], metadata=meta,
                     input={"drug": case.drug, "event": case.event, "synonyms": case.synonyms}) as root:
        observed.trace_url = tracing.trace_url()
        trace.trace_url = observed.trace_url
        try:
            yield observed
        except BaseException:
            telemetry.run_finished(system=system, outcome="error", seconds=time.perf_counter() - started,
                                   cost_usd=trace.cost_usd)
            raise
        result = observed.result
        if result is None:  # the caller forgot to set it: still count the run
            telemetry.run_finished(system=system, outcome="error", seconds=time.perf_counter() - started,
                                   cost_usd=trace.cost_usd)
            return
        _record(result, trace, system, time.perf_counter() - started, root)


def _record(result: RunResult, trace: RunTrace, system: str, seconds: float, root: Any) -> None:
    outcome = outcome_of(result)
    verdict, revisions, open_kinds = critic_summary(result)
    reason = out_of_scope_reason(result.stop_reason) if result.stop_reason else None
    classification = result.assessment.classification if result.assessment else None
    telemetry.run_finished(
        system=system, outcome=outcome, seconds=seconds, cost_usd=trace.cost_usd,
        classification=classification, out_of_scope_reason=reason, source_failures=sorted(result.errors),
        critic_verdict=verdict, revisions=revisions, unresolved_issues=open_kinds,
    )

    output: dict[str, Any] = {"outcome": outcome, "classification": classification}
    if result.stop_reason:
        output["stop_reason"] = result.stop_reason
    if result.assessment:
        output["claims"] = [{"text": c.text, "evidence_ids": c.evidence_ids} for c in result.assessment.claims]
    if result.errors:
        output["errors"] = result.errors
    tracing.update(root, output=output, level="WARNING" if outcome in ("partial", "no_answer") else "DEFAULT",
                   metadata={"cost_usd": round(trace.cost_usd, 5), "seconds": round(seconds, 1),
                             "critic_verdict": verdict, "revisions": revisions})
    tracing.score("outcome", outcome, "CATEGORICAL")
    if verdict:
        tracing.score("critic_verdict", verdict, "CATEGORICAL")
        tracing.score("unresolved_issues", float(len(open_kinds)), "NUMERIC")
    if classification:
        tracing.score("classification", classification, "CATEGORICAL")
