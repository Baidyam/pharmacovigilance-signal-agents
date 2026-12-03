"""MCP server that exposes the pharmacovigilance tools to any MCP client.

This module is a thin adapter: it validates inputs, calls the functions in
``pv_agents.tools`` and turns known failures into clear tool errors. It holds
no analysis logic of its own.

Run it:
    pv-mcp                                  # stdio, for Claude Desktop or Claude Code
    pv-mcp --transport http --port 8000     # Streamable HTTP on 127.0.0.1

With stdio, stdout carries the protocol, so nothing here may print to it.
Logs go to stderr.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field, ValidationError

from pv_agents import __version__
from pv_agents.http import ApiError
from pv_agents.schemas import (
    DisproportionalityResult,
    DrugNormalization,
    EventTermResolution,
    FaersDisproportionality,
    LabelEvidence,
    LiteratureSearch,
    Table2x2,
    TrialAdverseEvents,
    TrialSearch,
)
from pv_agents.tools.faers import get_faers_counts, resolve_event_term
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

INSTRUCTIONS = """\
Tools for pharmacovigilance signal assessment over public data: FAERS (openFDA),
FDA drug labels, PubMed and ClinicalTrials.gov.

Typical order for "is there a signal for drug X and event Y?":
1. normalize_drug to get the ingredient.
2. resolve_adverse_event to get the exact FAERS term.
3. faers_disproportionality, check_label_for_event, search_literature and
   search_clinical_trials (these are independent).
4. get_trial_adverse_events for the largest trials with results.

Every result has an evidence_id; cite it for each claim. Statistics are computed
by the tools; do not recalculate them. Never state that a drug causes an event.
Read the resource pv://methodology for definitions and limitations.
"""

server = MCPServer(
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


@contextmanager
def _tool_call(name: str, source: str) -> Iterator[None]:
    """Log timing and turn expected failures into messages a model can act on."""
    started = time.perf_counter()
    try:
        yield
    except (ToolError, ValidationError):
        # A ValidationError here is our bug, not the caller's input: let the SDK
        # log it and return a generic error instead of blaming the input.
        raise
    except ApiError as exc:
        log.warning("%s: %s error: %s", name, source, exc)
        raise ToolError(f"{source} request failed ({exc}). The service may be busy; try again shortly.") from exc
    except ValueError as exc:
        raise ToolError(f"Invalid input: {exc}") from exc
    finally:
        log.info("%s finished in %.2fs", name, time.perf_counter() - started)


@server.tool(title="Normalize drug name", annotations=READ_ONLY_REMOTE)
def normalize_drug(name: DrugName) -> DrugNormalization:
    """Map a brand, generic or misspelled drug name to its active ingredient(s) using RxNorm.

    Call this first: the other tools expect an ingredient name. A combination
    product returns several ingredients. method="approximate" means the name was
    guessed from a close spelling; confirm it with the user before relying on it.
    method="not_found" means RxNorm has no match.
    """
    with _tool_call("normalize_drug", "RxNorm"):
        return rxnorm_normalize(name)


@server.tool(title="Resolve adverse event term", annotations=READ_ONLY_REMOTE)
def resolve_adverse_event(event: EventName) -> EventTermResolution:
    """Find the exact term FAERS uses for an adverse event, with related terms.

    FAERS stores MedDRA terms in upper case with ^ for apostrophes, for example
    FOURNIER^S GANGRENE. If term is null, nothing matched exactly: choose one of
    the candidates (most reported first) and pass it to faers_disproportionality.
    """
    with _tool_call("resolve_adverse_event", "openFDA"):
        return resolve_event_term(event)


@server.tool(title="FAERS disproportionality", annotations=READ_ONLY_REMOTE)
def faers_disproportionality(
    ingredient: Ingredient,
    event_term: Annotated[str, Field(min_length=1, max_length=200, description="Exact term from resolve_adverse_event")],
    date_from: Annotated[date | None, Field(description="Earliest FAERS receive date, YYYY-MM-DD")] = None,
    date_to: Annotated[date | None, Field(description="Latest FAERS receive date, YYYY-MM-DD")] = None,
    sex: Annotated[Literal["male", "female"] | None, Field(description="Restrict to one sex, for a subgroup check")] = None,
) -> FaersDisproportionality:
    """Count FAERS reports for a drug-event pair and compute PRR, ROR, 95% CIs and chi-square.

    Returns the 2x2 table, the statistics and whether the Evans screening rule
    is met (PRR >= 2, chi-square >= 4, at least 3 cases). A met rule is a reason
    to look closer, not a conclusion: read the limitations, especially
    confounding by co-prescribed drugs. Run it again with sex or dates to check
    whether the result holds in subgroups.
    """
    if date_from and date_to and date_from > date_to:
        raise ToolError("date_from must be on or before date_to.")
    with _tool_call("faers_disproportionality", "openFDA"):
        counts = get_faers_counts(ingredient, event_term, date_from=date_from, date_to=date_to, sex=sex)
        return FaersDisproportionality(
            evidence_id=counts.evidence_id,
            counts=counts,
            stats=stats_compute(counts.table),
            limitations=FAERS_LIMITATIONS,
        )


@server.tool(title="Compute disproportionality", annotations=READ_ONLY_LOCAL)
def compute_disproportionality(a: Count, b: Count, c: Count, d: Count) -> DisproportionalityResult:
    """Compute PRR, ROR, 95% CIs and Yates chi-square for any 2x2 table of report counts.

    a = drug and event, b = drug with other events, c = event with other drugs,
    d = neither. Use faers_disproportionality for FAERS; use this for counts
    from another source. No network access.
    """
    with _tool_call("compute_disproportionality", "statistics"):
        return stats_compute(Table2x2(a=a, b=b, c=c, d=d))


@server.tool(title="Check drug label for event", annotations=READ_ONLY_REMOTE)
def check_label_for_event(
    ingredient: Ingredient,
    event: EventName,
    synonyms: Synonyms = [],
    brand: Annotated[str | None, Field(max_length=200, description="Brand name the user gave, to pick that label")] = None,
) -> LabelEvidence:
    """Check whether an event is already on the current FDA label, and in which sections.

    Searches the boxed warning, contraindications, warnings and precautions and
    adverse reactions, and returns a short snippet for each section that matches.
    Spelling variants (apostrophes, British spelling, hyphens) are handled.
    "not_listed" only means none of the terms matched; try synonyms first.
    """
    with _tool_call("check_label_for_event", "openFDA label"):
        label = get_label(ingredient, brand=brand)
        return find_event_in_label(label, event, synonyms=synonyms)


@server.tool(title="Search PubMed", annotations=READ_ONLY_REMOTE)
def search_literature(
    ingredient: Ingredient,
    event: EventName,
    max_results: Annotated[int, Field(ge=1, le=20, description="How many papers to return")] = 10,
    abstract_chars: Annotated[int, Field(ge=0, le=4000, description="Trim each abstract to this length; 0 drops it")] = 1500,
) -> LiteratureSearch:
    """Search PubMed for papers that mention both the drug and the event in the title or abstract.

    Returns the most relevant papers with PMID, year, publication type (case
    report, review, trial...) and abstract. Classify each paper yourself as
    supporting, contradicting or irrelevant, and cite it by evidence_id.
    """
    with _tool_call("search_literature", "PubMed"):
        query = build_query(ingredient, event)
        found = search_pubmed(query, max_results=max_results)
        papers = [
            p.model_copy(update={"abstract": _trim(p.abstract, abstract_chars)})
            for p in fetch_abstracts(found.pmids)
        ]
        return LiteratureSearch(query=query, total_count=found.total_count, papers=papers)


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
) -> TrialSearch:
    """Find ClinicalTrials.gov studies of a drug, largest enrollment first.

    Only trials with posted results have adverse event tables, so
    with_results_only defaults to true. Pass a trial's nct_id to
    get_trial_adverse_events for its per-arm event counts.
    """
    with _tool_call("search_clinical_trials", "ClinicalTrials.gov"):
        return search_trials(ingredient, condition=condition, with_results_only=with_results_only, max_results=max_results)


@server.tool(title="Trial adverse events by arm", annotations=READ_ONLY_REMOTE)
def get_trial_adverse_events(
    nct_id: Annotated[str, Field(pattern=r"^[Nn][Cc][Tt]\d{8}$", description="Trial ID, e.g. NCT01730534")],
    terms: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]],
        Field(min_length=1, max_length=10, description="Event names and synonyms to look for"),
    ],
) -> TrialAdverseEvents:
    """Get per-arm counts (drug vs comparator) for adverse events in one trial's posted results.

    Unlike FAERS, trials give a comparator arm and the number at risk. Matching
    handles British MedDRA spelling ("Necrotising"). A term missing from the
    results is not a zero: non-serious events appear only above
    other_events_threshold_pct, and trials are often too small for rare events.
    """
    with _tool_call("get_trial_adverse_events", "ClinicalTrials.gov"):
        result = trials_adverse_events(nct_id, terms=terms)
    if result is None:
        raise ToolError(f"{nct_id.upper()} was not found on ClinicalTrials.gov. Check the ID with search_clinical_trials.")
    return result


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

Then write:
- Classification: known_signal, possible_new_signal, no_signal or insufficient_evidence.
- Evidence: one line per source with its key numbers and evidence_id.
- Limitations: from the tool results and the pv://methodology resource.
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
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
