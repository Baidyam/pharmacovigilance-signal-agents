"""MCP server that exposes the pharmacovigilance tools to any MCP client.

This module is a thin adapter. For each call it:
  1. validates the arguments against the published input schema,
  2. calls the functions in ``pv_agents.tools``, which translate the arguments
     into each API's own request format and parse each API's own response,
  3. wraps the result in one standard ``ToolEnvelope``.

Every outcome, whether success, not found, bad input, API failure, an
unknown tool or a bug, comes back as the same envelope, so a client needs
one reader for all tools. It holds no analysis logic of its own.

Run it:
    pv-mcp                                  # stdio, for Claude Desktop or Claude Code
    pv-mcp --transport http --port 8000     # Streamable HTTP on 127.0.0.1

With stdio, stdout carries the protocol, so nothing here may print to it.
Logs go to stderr.
"""

from __future__ import annotations

import argparse
import json
import re
import logging
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field, ValidationError

from pv_agents import __version__, telemetry
from pv_agents.http import ApiError, CallRecord, record_calls
from pv_agents.schemas import (
    CoReportedDrugs,
    DisproportionalityResult,
    DrugNormalization,
    ErrorInfo,
    EventTermResolution,
    FaersDisproportionality,
    LabelEvidence,
    LiteratureSearch,
    Provenance,
    Table2x2,
    ToolEnvelope,
    TrialAdverseEvents,
    TrialSearch,
)
from pv_agents.tools.faers import get_co_reported_drugs, get_faers_counts, resolve_event_term
from pv_agents.tools.label import find_event_in_label, get_label
from pv_agents.tools.pubmed import build_query, fetch_abstracts, search_pubmed
from pv_agents.tools.rxnorm import normalize_drug as rxnorm_normalize
from pv_agents.tools.stats import compute_disproportionality as stats_compute
from pv_agents.tools.trials import get_trial_adverse_events as trials_adverse_events
from pv_agents.tools.trials import search_trials

log = logging.getLogger("pv_agents.mcp")

METHODOLOGY = Path(__file__).with_name("methodology.md")

FAERS_LIMITATIONS = [
    "Disproportionality is not causation and not incidence.",
    "openFDA does not deduplicate reports.",
    "A report counts for the drug whether it was suspect or concomitant, so co-prescribed drugs share signals.",
    "Reporting can be stimulated by publicity, label changes or litigation.",
]

# Which source each tool reads, for the envelope's provenance
SOURCES: dict[str, tuple[str, str | None]] = {
    "normalize_drug": ("RxNorm (NLM RxNav)", "https://rxnav.nlm.nih.gov/REST"),
    "resolve_adverse_event": ("openFDA drug event (FAERS)", "https://api.fda.gov/drug/event.json"),
    "faers_disproportionality": ("openFDA drug event (FAERS)", "https://api.fda.gov/drug/event.json"),
    "faers_co_reported_drugs": ("openFDA drug event (FAERS)", "https://api.fda.gov/drug/event.json"),
    "compute_disproportionality": ("Local computation", None),
    "check_label_for_event": ("openFDA drug label", "https://api.fda.gov/drug/label.json"),
    "search_literature": ("PubMed (NCBI E-utilities)", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"),
    "search_clinical_trials": ("ClinicalTrials.gov API v2", "https://clinicaltrials.gov/api/v2/studies"),
    "get_trial_adverse_events": ("ClinicalTrials.gov API v2", "https://clinicaltrials.gov/api/v2/studies"),
}

INSTRUCTIONS = """\
Tools for pharmacovigilance signal assessment over public data: FAERS (openFDA),
FDA drug labels, PubMed and ClinicalTrials.gov.

Every tool returns the same envelope. Read status first (ok, not_found or
error), then summary, warnings and evidence_ids; the tool-specific result is
in data. On error, error.retryable says whether to try again.

Typical order for "is there a signal for drug X and event Y?":
1. normalize_drug to get the ingredient.
2. resolve_adverse_event to get the exact FAERS term.
3. faers_disproportionality, check_label_for_event, search_literature and
   search_clinical_trials (these are independent).
4. get_trial_adverse_events for the largest trials with results.
5. If the FAERS screening rule is met, faers_co_reported_drugs, then
   faers_disproportionality again with exclude_drugs set to any drug that is on
   a large share of the reports, to check for confounding.

Cite evidence_ids for each claim. Statistics are computed by the tools; do not
recalculate them. Never state that a drug causes an event. Read the resource
pv://methodology for definitions and limitations.
"""


# --- Envelope building ----------------------------------------------------------


class EnvelopeError(ToolError):
    """A failure the client should see as a structured error envelope."""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def _provenance(tool: str, calls: Sequence[CallRecord] = ()) -> Provenance:
    source, url = SOURCES.get(tool, ("Unknown", None))
    as_of = sorted({c.data_as_of for c in calls if c.data_as_of})
    return Provenance(
        source=source,
        source_url=url,
        retrieved_at=min((c.fetched_at for c in calls), default=None),
        from_cache=bool(calls) and all(c.from_cache for c in calls),
        data_as_of=as_of[0] if as_of else None,  # the oldest, if responses disagree
        responses=len(calls),
        network_calls=sum(not c.from_cache for c in calls),
    )


def _envelope(
    tool: str,
    request: dict[str, Any],
    calls: Sequence[CallRecord],
    *,
    data: Any,
    summary: str,
    status: Literal["ok", "not_found"] = "ok",
    evidence_ids: Sequence[str] = (),
    warnings: Sequence[str] = (),
) -> ToolEnvelope:
    return ToolEnvelope(
        tool=tool,
        status=status,
        summary=summary,
        request=request,
        evidence_ids=list(evidence_ids),
        warnings=list(warnings),
        provenance=_provenance(tool, calls),
        data=data,
    )


def _error_result(tool: str, request: dict[str, Any], error: ErrorInfo) -> CallToolResult:
    envelope = ToolEnvelope(
        tool=tool,
        status="error",
        summary=f"{tool} failed: {error.message}",
        request=request,
        evidence_ids=[],
        warnings=[],
        provenance=_provenance(tool),
        error=error,
    )
    body = envelope.model_dump(mode="json")
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(body, indent=2))],
        structured_content=body,
        is_error=True,
    )


def _classify(exc: ToolError) -> ErrorInfo:
    cause = exc.__cause__
    if isinstance(cause, EnvelopeError):
        return ErrorInfo(code=cause.code, message=str(cause), retryable=cause.retryable)
    if isinstance(cause, ValidationError):
        # Field names and rules only; the rejected values are the caller's own data
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in cause.errors())
        return ErrorInfo(code="invalid_input", message=problems, retryable=False)
    if str(exc).startswith("Unknown tool"):
        return ErrorInfo(code="unknown_tool", message=str(exc), retryable=False)
    return ErrorInfo(code="tool_error", message=str(exc), retryable=False)


class EnvelopeServer(MCPServer):
    """MCPServer whose every tool outcome, including failures the SDK raises
    before a tool runs, is returned as a ToolEnvelope."""

    async def call_tool(self, name, arguments, context=None):  # type: ignore[override]
        started = time.perf_counter()
        result = await self._call_tool(name, arguments, context)
        body = getattr(result, "structured_content", None) or {}
        error = body.get("error") or {}
        # Unknown tool names are the caller's text: keep them out of metric labels
        tool = name if name in SOURCES else "unknown"
        telemetry.tool_call(tool, body.get("status", "unknown"), time.perf_counter() - started, error.get("code"))
        return result

    async def _call_tool(self, name, arguments, context):  # type: ignore[no-untyped-def]
        try:
            return await super().call_tool(name, arguments, context)
        except MCPError:
            raise  # protocol-level errors stay protocol-level
        except UnexpectedToolError:
            log.exception("Tool %r raised an unexpected exception", name)
            error = ErrorInfo(code="internal_error", message="The tool hit an internal error.", retryable=False)
            return _error_result(name, arguments, error)
        except ToolError as exc:
            error = _classify(exc)
            log.info("Tool %r returned %s: %s", name, error.code, error.message)
            return _error_result(name, arguments, error)


@contextmanager
def _calls(tool: str) -> Iterator[list[CallRecord]]:
    """Record the API responses a tool uses and turn expected failures into envelope errors."""
    started = time.perf_counter()
    try:
        with record_calls() as calls:
            yield calls
    except (ToolError, ValidationError):
        # A ValidationError here is our bug, not the caller's input: it becomes
        # an internal_error envelope instead of blaming the input.
        raise
    except ApiError as exc:
        source = SOURCES[tool][0]
        log.warning("%s: %s error: %s", tool, source, exc)
        raise EnvelopeError(
            "upstream_error", f"{source} request failed ({exc}). The service may be busy; try again shortly.", True
        ) from exc
    except ValueError as exc:
        raise EnvelopeError("invalid_input", str(exc)) from exc
    finally:
        log.info("%s finished in %.2fs", tool, time.perf_counter() - started)


# --- Server and tool inputs ---------------------------------------------------------

server = EnvelopeServer(
    name="pv-signal",
    title="Pharmacovigilance Signal Tools",
    description="FAERS disproportionality, drug labels, PubMed and clinical trial evidence for drug-event pairs.",
    version=__version__,
    instructions=INSTRUCTIONS,
)

# Every tool only reads public data. Telling clients so lets them auto-approve and retry safely.
READ_ONLY_REMOTE = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)
READ_ONLY_LOCAL = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

DrugName = Annotated[str, Field(min_length=1, max_length=200, description="Brand or generic drug name")]
Ingredient = Annotated[
    str, Field(min_length=1, max_length=200, description="Active ingredient from normalize_drug, e.g. 'dapagliflozin'")
]
EventName = Annotated[str, Field(min_length=1, max_length=200, description="Adverse event, e.g. \"Fournier's gangrene\"")]
Synonyms = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=200)]],
    Field(max_length=10, description="Other names for the event, e.g. 'necrotizing fasciitis'"),
]
Count = Annotated[int, Field(ge=0, le=1_000_000_000)]


def _ci(ci: tuple[float, float] | None) -> str:
    return f"{ci[0]:.1f}-{ci[1]:.1f}" if ci else "n/a"


# --- Tools ---------------------------------------------------------------------------


@server.tool(title="Normalize drug name", annotations=READ_ONLY_REMOTE)
def normalize_drug(name: DrugName) -> ToolEnvelope[DrugNormalization]:
    """Map a brand, generic or misspelled drug name to its active ingredient(s) using RxNorm.

    Call this first: the other tools expect an ingredient name. A combination
    product returns several ingredients. data.method="approximate" means the
    name was guessed from a close spelling; confirm it with the user before
    relying on it. status="not_found" means RxNorm has no match.
    """
    tool = "normalize_drug"
    with _calls(tool) as calls:
        result = rxnorm_normalize(name)

    if result.method == "not_found":
        return _envelope(tool, {"name": name}, calls, data=result, status="not_found",
                         summary=f"No RxNorm match for {name!r}.",
                         warnings=["Check the spelling, or try the generic name."])
    warnings = []
    if result.method == "approximate":
        warnings.append(f"Approximate match: {name!r} was read as {result.matched_name!r}. Confirm before relying on it.")
    if len(result.ingredients) > 1:
        warnings.append(f"Combination product with {len(result.ingredients)} ingredients; assess each one separately.")
    return _envelope(tool, {"name": name}, calls, data=result, warnings=warnings,
                     summary=f"{name} -> {', '.join(result.ingredients)} ({result.method} match, RxCUI {result.rxcui})")


@server.tool(title="Resolve adverse event term", annotations=READ_ONLY_REMOTE)
def resolve_adverse_event(event: EventName) -> ToolEnvelope[EventTermResolution]:
    """Find the exact term FAERS uses for an adverse event, with related terms.

    FAERS stores MedDRA terms in upper case with ^ for apostrophes, for example
    FOURNIER^S GANGRENE. If status is "not_found", nothing matched exactly:
    choose one of data.candidates (most reported first) and pass it to
    faers_disproportionality.
    """
    tool = "resolve_adverse_event"
    with _calls(tool) as calls:
        result = resolve_event_term(event)

    if result.term is None:
        return _envelope(tool, {"event": event}, calls, data=result, status="not_found",
                         summary=f"No exact FAERS term for {event!r}; {len(result.candidates)} related term(s) in data.candidates.",
                         warnings=["Pick a candidate term, or try the MedDRA preferred term."])
    return _envelope(tool, {"event": event}, calls, data=result,
                     summary=f"{event} -> {result.term} ({result.reports:,} FAERS reports)")


@server.tool(title="FAERS disproportionality", annotations=READ_ONLY_REMOTE)
def faers_disproportionality(
    ingredient: Ingredient,
    event_term: Annotated[str, Field(min_length=1, max_length=200, description="Exact term from resolve_adverse_event")],
    date_from: Annotated[date | None, Field(description="Earliest FAERS receive date, YYYY-MM-DD")] = None,
    date_to: Annotated[date | None, Field(description="Latest FAERS receive date, YYYY-MM-DD")] = None,
    sex: Annotated[Literal["male", "female"] | None, Field(description="Restrict to one sex, for a subgroup check")] = None,
    exclude_drugs: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]],
        Field(max_length=10, description="Leave out every report listing any of these ingredients, to test confounding"),
    ] = [],  # noqa: B006 - copied by pydantic per call
    also_terms: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]],
        Field(max_length=5, description="Equivalent FAERS terms counted together with event_term "
                                        "(a report with any of them counts once)"),
    ] = [],  # noqa: B006 - copied by pydantic per call
) -> ToolEnvelope[FaersDisproportionality]:
    """Count FAERS reports for a drug-event pair and compute PRR, ROR, 95% CIs and chi-square.

    data holds the 2x2 table, the statistics and whether the Evans screening
    rule is met (PRR >= 2, chi-square >= 4, at least 3 cases). A met rule is a
    reason to look closer, not a conclusion: read data.limitations, especially
    confounding by co-prescribed drugs. Run it again with sex or dates to check
    whether the result holds in subgroups, or with exclude_drugs (from
    faers_co_reported_drugs) to check whether another drug explains it: if the
    ROR falls to about 1 once that drug's reports are left out, the signal is
    probably confounded.
    """
    tool = "faers_disproportionality"
    request = {"ingredient": ingredient, "event_term": event_term, "date_from": date_from, "date_to": date_to,
               "sex": sex, "exclude_drugs": exclude_drugs, "also_terms": also_terms}
    if date_from and date_to and date_from > date_to:
        raise EnvelopeError("invalid_input", "date_from must be on or before date_to.")
    with _calls(tool) as calls:
        counts = get_faers_counts(ingredient, event_term, date_from=date_from, date_to=date_to, sex=sex,
                                  exclude_drugs=exclude_drugs, also_terms=also_terms)
        stats = stats_compute(counts.table)

    result = FaersDisproportionality(
        evidence_id=counts.evidence_id, counts=counts, stats=stats, limitations=FAERS_LIMITATIONS
    )
    label = f"{counts.substance} + {counts.event_term}" + (f" or {', '.join(counts.also_terms)}" if counts.also_terms else "") \
        + (f" ({sex})" if sex else "")
    if counts.excluded_drugs:
        label += f" excluding reports with {', '.join(counts.excluded_drugs)}"
    if stats.ror is None:
        summary = f"{label}: {counts.table.a} reports; ratios undefined."
    else:
        verdict = "screening rule met" if stats.meets_evans_criteria else "screening rule not met"
        summary = f"{label}: {counts.table.a:,} reports, ROR {stats.ror:.1f} ({_ci(stats.ror_ci95)}), {verdict}"
    return _envelope(tool, request, calls, data=result, summary=summary,
                     evidence_ids=[counts.evidence_id], warnings=stats.notes)


@server.tool(title="FAERS co-reported drugs", annotations=READ_ONLY_REMOTE)
def faers_co_reported_drugs(
    ingredient: Ingredient,
    event_term: Annotated[str, Field(min_length=1, max_length=200, description="Exact term from resolve_adverse_event")],
    top_n: Annotated[int, Field(ge=1, le=25, description="How many drugs to return")] = 10,
    also_terms: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]],
        Field(max_length=5, description="Equivalent FAERS terms counted together with event_term "
                                        "(a report with any of them counts once)"),
    ] = [],  # noqa: B006 - copied by pydantic per call
) -> ToolEnvelope[CoReportedDrugs]:
    """List the other drugs most often reported together with this drug and event.

    FAERS counts every drug on a report, so a drug that is often co-prescribed
    with the real cause can show a false signal. A drug on a large share of the
    reports (data.drugs[].share) is a candidate confounder. Test it with
    faers_disproportionality and exclude_drugs. A high share alone proves
    nothing: background drugs for the same disease are expected.
    """
    tool = "faers_co_reported_drugs"
    with _calls(tool) as calls:
        result = get_co_reported_drugs(ingredient, event_term, top_n=top_n, also_terms=also_terms)

    request = {"ingredient": ingredient, "event_term": event_term, "top_n": top_n, "also_terms": also_terms}
    if result.reports_with_both == 0:
        return _envelope(tool, request, calls, data=result, status="not_found", evidence_ids=[result.evidence_id],
                         summary=f"No reports list both {result.substance} and {result.event_term}.")
    top = ", ".join(f"{d.name} {d.share:.0%}" for d in result.drugs[:3]) or "none"
    warnings = [f"{d.name} is on {d.share:.0%} of these reports; check whether it explains the signal."
                for d in result.drugs if d.share >= 0.5]
    if result.reports_with_both < 3:
        warnings.append("Fewer than 3 reports; shares are not meaningful.")
    return _envelope(tool, request, calls, data=result, evidence_ids=[result.evidence_id], warnings=warnings,
                     summary=f"{result.reports_with_both:,} reports list {result.substance} and {result.event_term}; "
                             f"most co-reported: {top}")


@server.tool(title="Compute disproportionality", annotations=READ_ONLY_LOCAL)
def compute_disproportionality(a: Count, b: Count, c: Count, d: Count) -> ToolEnvelope[DisproportionalityResult]:
    """Compute PRR, ROR, 95% CIs and Yates chi-square for any 2x2 table of report counts.

    a = drug and event, b = drug with other events, c = event with other drugs,
    d = neither. Use faers_disproportionality for FAERS; use this for counts
    from another source. No network access.
    """
    tool = "compute_disproportionality"
    with _calls(tool) as calls:
        result = stats_compute(Table2x2(a=a, b=b, c=c, d=d))
    if result.prr is None:
        summary = "No cases (a = 0); ratios undefined."
    else:
        verdict = "screening rule met" if result.meets_evans_criteria else "screening rule not met"
        summary = f"PRR {result.prr:.2f} ({_ci(result.prr_ci95)}), ROR {result.ror:.2f} ({_ci(result.ror_ci95)}), {verdict}"
    return _envelope(tool, {"a": a, "b": b, "c": c, "d": d}, calls, data=result, summary=summary, warnings=result.notes)


@server.tool(title="Check drug label for event", annotations=READ_ONLY_REMOTE)
def check_label_for_event(
    ingredient: Ingredient,
    event: EventName,
    synonyms: Synonyms = [],
    brand: Annotated[str | None, Field(max_length=200, description="Brand name the user gave, to pick that label")] = None,
) -> ToolEnvelope[LabelEvidence]:
    """Check whether an event is already on the current FDA label, and in which sections.

    Searches the boxed warning, contraindications, warnings and precautions and
    adverse reactions, and returns a short snippet for each section that matches.
    Spelling variants (apostrophes, British spelling, hyphens) are handled.
    data.status "not_listed" only means none of the terms matched; try synonyms first.
    """
    tool = "check_label_for_event"
    request = {"ingredient": ingredient, "event": event, "synonyms": synonyms, "brand": brand}
    with _calls(tool) as calls:
        label = get_label(ingredient, brand=brand)
        result = find_event_in_label(label, event, synonyms=synonyms)

    if result.status == "label_not_found":
        return _envelope(tool, request, calls, data=result, status="not_found",
                         summary=f"No FDA label found for {ingredient}.",
                         warnings=["Check the ingredient name with normalize_drug."])
    where = f"{result.drug} label version {result.effective_time}"
    if result.status == "listed":
        sections = ", ".join(m.section for m in result.matches)
        return _envelope(tool, request, calls, data=result, evidence_ids=[result.evidence_id],
                         summary=f"{event} is listed on the {where} ({sections})")
    return _envelope(tool, request, calls, data=result, evidence_ids=[result.evidence_id],
                     summary=f"{event} was not found on the {where}",
                     warnings=["No match for the terms searched. Try synonyms before concluding the event is unlabeled."])


@server.tool(title="Search PubMed", annotations=READ_ONLY_REMOTE)
def search_literature(
    ingredient: Ingredient,
    event: EventName,
    max_results: Annotated[int, Field(ge=1, le=20, description="How many papers to return")] = 10,
    abstract_chars: Annotated[int, Field(ge=0, le=4000, description="Trim each abstract to this length; 0 drops it")] = 1500,
) -> ToolEnvelope[LiteratureSearch]:
    """Search PubMed for papers that mention both the drug and the event in the title or abstract.

    data.papers lists the most relevant papers with PMID, year, publication
    type (case report, review, trial...) and abstract. Classify each paper
    yourself as supporting, contradicting or irrelevant, and cite it by evidence_id.
    """
    tool = "search_literature"
    request = {"ingredient": ingredient, "event": event, "max_results": max_results, "abstract_chars": abstract_chars}
    with _calls(tool) as calls:
        query = build_query(ingredient, event)
        found = search_pubmed(query, max_results=max_results)
        papers = [
            p.model_copy(update={"abstract": _trim(p.abstract, abstract_chars)})
            for p in fetch_abstracts(found.pmids)
        ]
    result = LiteratureSearch(evidence_id=f"pubmed-search-{_id_slug(ingredient)}-{_id_slug(event)}",
                              query=query, total_count=found.total_count, papers=papers)
    warnings = [] if papers else ["No papers found. Absence of literature is weak evidence either way."]
    # The search has its own ID, so "no papers were found" can be cited
    return _envelope(tool, request, calls, data=result, warnings=warnings,
                     evidence_ids=[result.evidence_id, *(p.evidence_id for p in papers)],
                     summary=f"{found.total_count} PubMed paper(s) for {ingredient} + {event}; returned {len(papers)}")


def _id_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    return text[: cut if cut > 0 else limit].rstrip() + " [...]"


@server.tool(title="Search clinical trials", annotations=READ_ONLY_REMOTE)
def search_clinical_trials(
    ingredient: Ingredient,
    condition: Annotated[str | None, Field(max_length=200, description="Optional disease or condition filter")] = None,
    with_results_only: Annotated[bool, Field(description="Only trials that posted results")] = True,
    max_results: Annotated[int, Field(ge=1, le=50, description="How many trials to return")] = 10,
) -> ToolEnvelope[TrialSearch]:
    """Find ClinicalTrials.gov studies of a drug, largest enrollment first.

    Only trials with posted results have adverse event tables, so
    with_results_only defaults to true. Pass a trial's nct_id to
    get_trial_adverse_events for its per-arm event counts.
    """
    tool = "search_clinical_trials"
    request = {"ingredient": ingredient, "condition": condition, "with_results_only": with_results_only,
               "max_results": max_results}
    with _calls(tool) as calls:
        result = search_trials(ingredient, condition=condition, with_results_only=with_results_only,
                               max_results=max_results)
    result = result.model_copy(update={"evidence_id": f"trials-search-{_id_slug(ingredient)}"
                                                      + (f"-{_id_slug(condition)}" if condition else "")})
    kind = "trial(s) with posted results" if with_results_only else "trial(s)"
    summary = f"{result.total_count} {kind} for {ingredient}; returned {len(result.trials)}"
    if result.trials:
        top = result.trials[0]
        summary += f", largest {top.nct_id} (n={top.enrollment})"
    return _envelope(tool, request, calls, data=result, summary=summary,
                     evidence_ids=[result.evidence_id, *(t.evidence_id for t in result.trials)],
                     warnings=[] if result.trials else ["No trials found."])


@server.tool(title="Trial adverse events by arm", annotations=READ_ONLY_REMOTE)
def get_trial_adverse_events(
    nct_id: Annotated[str, Field(pattern=r"^[Nn][Cc][Tt]\d{8}$", description="Trial ID, e.g. NCT01730534")],
    terms: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]],
        Field(min_length=1, max_length=10, description="Event names and synonyms to look for"),
    ],
) -> ToolEnvelope[TrialAdverseEvents]:
    """Get per-arm counts (drug vs comparator) for adverse events in one trial's posted results.

    Unlike FAERS, trials give a comparator arm and the number at risk. Matching
    handles British MedDRA spelling ("Necrotising"). A term missing from the
    results is not a zero: non-serious events appear only above
    data.other_events_threshold_pct, and trials are often too small for rare events.
    """
    tool = "get_trial_adverse_events"
    request = {"nct_id": nct_id, "terms": terms}
    with _calls(tool) as calls:
        result = trials_adverse_events(nct_id, terms=terms)

    if result is None:
        return _envelope(tool, request, calls, data=None, status="not_found",
                         summary=f"{nct_id.upper()} was not found on ClinicalTrials.gov.",
                         warnings=["Check the ID with search_clinical_trials."])
    if not result.has_results:
        return _envelope(tool, request, calls, data=result, evidence_ids=[result.evidence_id],
                         summary=f"{result.nct_id} has no posted results.",
                         warnings=["Without posted results there are no adverse event tables."])
    if not result.matches:
        threshold = result.other_events_threshold_pct
        return _envelope(tool, request, calls, data=result, evidence_ids=[result.evidence_id],
                         summary=f"{result.nct_id}: none of the terms among {result.total_event_terms} reported event rows",
                         warnings=[f"A missing term is not a zero: non-serious events are listed only above "
                                   f"{threshold if threshold is not None else 'a frequency threshold'}%, and rare "
                                   "events may not occur in a trial of this size."])
    rows = "; ".join(
        f"{m.term} ({m.seriousness}): " + ", ".join(f"{a.arm} {a.affected}/{a.at_risk}" for a in m.arms)
        for m in result.matches
    )
    return _envelope(tool, request, calls, data=result, evidence_ids=[result.evidence_id],
                     summary=f"{result.nct_id}: {rows}")


# --- Resource and prompt ----------------------------------------------------------------


@server.resource(
    "pv://methodology",
    name="methodology",
    title="Methodology and limitations",
    description="Definitions, screening rules, evidence ID formats and the limitations of each data source.",
    mime_type="text/markdown",
)
def methodology() -> str:
    return METHODOLOGY.read_text(encoding="utf-8")


@server.prompt(title="Assess a drug-event signal")
def assess_signal(drug: str, event: str) -> str:
    """Instructions for a full, cited signal assessment of one drug-event pair."""
    return f"""Assess whether there is a safety signal for {drug} and {event}.

Use the pv-signal tools in this order:
1. normalize_drug("{drug}") and resolve_adverse_event("{event}").
2. faers_disproportionality, check_label_for_event, search_literature and
   search_clinical_trials. Repeat faers_disproportionality with sex="male" and
   sex="female" to see whether the result holds in both.
3. get_trial_adverse_events for up to three of the largest trials with results.
4. If the FAERS screening rule is met, faers_co_reported_drugs; for any drug on a
   large share of the reports, faers_disproportionality with exclude_drugs.

Each tool returns the same envelope: check status, read summary and warnings,
and take numbers from data.

Then write:
- Classification: known_signal, possible_new_signal, no_signal or insufficient_evidence.
- Evidence: one line per source with its key numbers and evidence_id.
- Limitations: from the tool warnings, data.limitations and the pv://methodology resource.
- Recommended next step for a human safety reviewer.

Rules: cite an evidence_id for every factual claim; use only numbers the tools
returned; never say the drug causes the event; say "insufficient evidence" when
there are fewer than 3 FAERS cases or the sources conflict."""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pv-mcp", description="Pharmacovigilance MCP server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP only. Keep 127.0.0.1 unless you add authentication.")
    parser.add_argument("--port", type=int, default=8000, help="HTTP only")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = parser.parse_args(argv)

    # The SDK configures logging when the server object is created, so replace
    # that setup (force=True) instead of silently keeping it.
    logging.basicConfig(
        stream=sys.stderr,  # stdout belongs to the MCP protocol
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    server.settings.log_level = args.log_level  # also used by the HTTP server
    log.info("pv-signal %s starting (%s)", __version__, args.transport)
    telemetry.setup("mcp")  # exports metrics only when PV_OTLP_ENDPOINT is set
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
