"""The orchestrator: a LangGraph graph that decides which agent runs when.

    START -> normalize --(drug or event not found)--> END
                 |
                 +--> faers ------+
                 +--> label ------+--> writer --> critic --(approve, or 2 revisions done)--> END
                 +--> literature -+       ^         |
                 +--> trials -----+       +-revise--+

The flow is fixed in code: every assessment needs all four sources, the same
process must run every time (auditability), and the four specialists do not
depend on each other, so they run in parallel. The models decide only what
happens inside each step. The only loop is writer <-> critic, and it is
bounded.

Each specialist writes into its own key of the shared state; the reducers
below merge them, so parallel branches never overwrite each other.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from pv_agents.agents.base import Agent, AgentContext, AgentFailed, Case, EvidenceStore
from pv_agents.agents.critic_agent import CriticAgent
from pv_agents.agents.observe import observe_run
from pv_agents.agents.faers_agent import FaersAgent
from pv_agents.agents.inputs import check_case
from pv_agents.agents.label_agent import LabelAgent
from pv_agents.agents.literature_agent import LiteratureAgent
from pv_agents.agents.trace import BudgetExceeded
from pv_agents.agents.trials_agent import TrialsAgent
from pv_agents.agents.writer_agent import LABELLED, WriterAgent, WriterDraft
from pv_agents.schemas import Assessment

SPECIALISTS: dict[str, Agent[Any]] = {a.name: a for a in (FaersAgent(), LabelAgent(), LiteratureAgent(), TrialsAgent())}
MAX_REVISIONS = 2


def _merge(left: dict, right: dict) -> dict:
    return {**left, **right}


class State(TypedDict, total=False):
    case: Case
    stop_reason: str | None
    notes: Annotated[list[str], operator.add]
    findings: Annotated[dict[str, dict[str, Any]], _merge]  # agent -> finding
    facts: Annotated[dict[str, dict[str, Any]], _merge]  # agent -> numbers copied by code
    errors: Annotated[dict[str, str], _merge]  # agent -> why it failed
    evidence: Annotated[list[EvidenceStore], operator.add]
    draft: WriterDraft | None
    drafts: Annotated[list[dict[str, Any]], operator.add]  # every draft, in order
    reviews: Annotated[list[dict[str, Any]], operator.add]  # every critic review, in order


@dataclass
class RunResult:
    case: Case
    assessment: Assessment | None
    draft: WriterDraft | None
    findings: dict[str, dict[str, Any]] = field(default_factory=dict)
    facts: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    evidence: EvidenceStore = field(default_factory=EvidenceStore)
    stop_reason: str | None = None
    drafts: list[dict[str, Any]] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)
    system: str = "multi_agent"


# --- Shared steps ----------------------------------------------------------------------


async def normalize_case(case: Case, ctx: AgentContext) -> tuple[Case | None, list[str], str | None]:
    """Resolve the drug to an ingredient and the event to its FAERS term (code, no model).

    Returns (case, notes, stop_reason); stop_reason is set when the run cannot go on.
    """
    case, notes, stop = check_case(case)
    if stop:
        ctx.trace.step("orchestrator", stop)
        return None, notes, stop
    ctx.trace.step("orchestrator", f"normalize {case.drug!r} / {case.event!r}")
    drug = await ctx.toolbox.call("normalize_drug", {"name": case.drug}, agent="orchestrator", trace=ctx.trace)
    if drug.status != "ok":
        return None, [], f"Drug not recognised: {drug.summary}"
    ingredients = drug.data["ingredients"]
    if len(ingredients) > 1:
        return None, [], f"{case.drug} is a combination of {', '.join(ingredients)}. Assess each ingredient separately."
    notes += drug.warnings
    case.ingredient = ingredients[0]
    if case.brand is None and drug.data["matched_name"].lower() != case.ingredient:
        case.brand = drug.data["matched_name"]

    event = await ctx.toolbox.call("resolve_adverse_event", {"event": case.event}, agent="orchestrator", trace=ctx.trace)
    data = event.data or {}
    if event.status == "error" or (data.get("term") is None and not data.get("candidates")):
        return None, notes, f"Event not found in FAERS: {event.summary}"
    if data["term"]:
        case.event_term = data["term"]
    else:
        case.event_term = data["candidates"][0]["term"]
        notes.append(f"No exact FAERS term for {case.event!r}; used the closest stored term {case.event_term}.")

    # Synonyms that are FAERS terms themselves are counted with the event: reporters
    # code the same event differently (MYOCARDIAL INFARCTION / ACUTE MYOCARDIAL INFARCTION)
    for synonym in case.synonyms:
        if len(case.faers_terms) == 5:
            break
        found = await ctx.toolbox.call("resolve_adverse_event", {"event": synonym}, agent="orchestrator",
                                       trace=ctx.trace)
        term = (found.data or {}).get("term") if found.status == "ok" else None
        if term and term != case.event_term and term not in case.faers_terms:
            case.faers_terms.append(term)
    if case.faers_terms:
        notes.append(f"FAERS counts {case.event_term} together with {', '.join(case.faers_terms)}.")
    return case, notes, None


def label_status(how_listed: str | None) -> str:
    if how_listed in (None, "label_not_found"):
        return "unknown"
    return "listed" if how_listed in LABELLED else "not_listed"


def _store(state: State) -> EvidenceStore:
    store = EvidenceStore()
    for part in state.get("evidence", []):
        store.merge(part)
    return store


# --- Graph -------------------------------------------------------------------------------


def build_graph(ctx: AgentContext, *, use_critic: bool = True, max_revisions: int = MAX_REVISIONS):
    """The graph for one run. Nodes close over the shared MCP session and trace."""

    async def normalize(state: State) -> dict[str, Any]:
        case, notes, stop = await normalize_case(state["case"], ctx)
        if stop:
            return {"stop_reason": stop, "notes": notes}
        return {"case": case, "notes": notes}

    def after_normalize(state: State) -> list[str] | str:
        if state.get("stop_reason"):
            return END
        return list(SPECIALISTS)  # fan out: all four run in parallel

    def specialist_node(agent: Agent[Any]):
        async def node(state: State) -> dict[str, Any]:
            try:
                result = await agent.run(state["case"], ctx)
            except (AgentFailed, BudgetExceeded) as exc:
                ctx.trace.step(agent.name, f"failed: {exc}")
                return {"errors": {agent.name: str(exc)}}
            return {
                "findings": {agent.name: result.finding.model_dump()},
                "facts": {agent.name: result.facts},
                "evidence": [result.evidence],
            }
        return node

    async def writer(state: State) -> dict[str, Any]:
        store = _store(state)
        context: dict[str, Any] = {"findings": state.get("findings", {}), "facts": state.get("facts", {}),
                                   "errors": state.get("errors", {}), "known_ids": store.ids()}
        reviews = state.get("reviews", [])
        if reviews and reviews[-1]["verdict"] == "revise" and state.get("draft") is not None:
            must_fix = [i for i in reviews[-1]["issues"] if i["severity"] == "must_fix"]
            context["revise"] = {"previous_draft": state["draft"].model_dump(), "issues": must_fix}
        try:
            result = await WriterAgent().run(state["case"], ctx, context)
        except (AgentFailed, BudgetExceeded) as exc:
            ctx.trace.step("writer", f"failed: {exc}")
            # Keep the previous draft, if any: a failed revision should not lose it
            return {"errors": {"writer": str(exc)}}
        return {"draft": result.finding, "drafts": [result.finding.model_dump()]}

    def after_writer(state: State) -> str:
        if not use_critic or state.get("draft") is None or "writer" in state.get("errors", {}):
            return END
        return "critic"

    async def critic(state: State) -> dict[str, Any]:
        context = {"draft": state["draft"], "evidence": _store(state), "facts": state.get("facts", {}),
                   "findings": state.get("findings", {}), "errors": state.get("errors", {}),
                   "previous_reviews": state.get("reviews", [])}
        try:
            result = await CriticAgent().run(state["case"], ctx, context)
        except (AgentFailed, BudgetExceeded) as exc:
            ctx.trace.step("critic", f"failed: {exc}")
            return {"errors": {"critic": str(exc)}, "reviews": [{"verdict": "error", "issues": [], "summary": str(exc)}]}
        return {"reviews": [result.finding.model_dump()]}

    def after_critic(state: State) -> str:
        last = state["reviews"][-1]
        revisions = len(state.get("drafts", [])) - 1
        if last["verdict"] == "revise" and revisions < max_revisions:
            return "writer"
        return END

    graph = StateGraph(State)
    graph.add_node("normalize", normalize)
    for name, agent in SPECIALISTS.items():
        graph.add_node(name, specialist_node(agent))
        graph.add_edge(name, "writer")  # writer waits for all four
    graph.add_node("writer", writer)
    graph.add_node("critic", critic)
    graph.add_edge(START, "normalize")
    graph.add_conditional_edges("normalize", after_normalize, [*SPECIALISTS, END])
    graph.add_conditional_edges("writer", after_writer, ["critic", END])
    graph.add_conditional_edges("critic", after_critic, ["writer", END])
    return graph.compile()


async def assess(case: Case, ctx: AgentContext, *, use_critic: bool = True) -> RunResult:
    """Run the whole graph for one drug-event pair, with metrics and a Langfuse trace."""
    with observe_run(case, ctx.trace, "multi_agent_critic" if use_critic else "multi_agent") as observed:
        result = await _assess(case, ctx, use_critic=use_critic)
        observed.result = result
    return result


async def _assess(case: Case, ctx: AgentContext, *, use_critic: bool) -> RunResult:
    final: State = await build_graph(ctx, use_critic=use_critic).ainvoke(
        {"case": case, "notes": [], "findings": {}, "facts": {}, "errors": {}, "evidence": [],
         "draft": None, "drafts": [], "reviews": []},
        {"recursion_limit": 40},
    )
    case = final["case"]
    draft = final.get("draft")
    assessment = None
    if draft is not None:
        assessment = Assessment(
            drug=case.ingredient, event=case.event, classification=draft.classification,
            label_status=label_status(final["facts"].get("label", {}).get("how_listed")),  # type: ignore[arg-type]
            claims=draft.claims, limitations=draft.limitations, recommended_next_step=draft.recommended_next_step,
        )
    return RunResult(case=case, assessment=assessment, draft=draft, findings=final.get("findings", {}),
                     facts=final.get("facts", {}), errors=final.get("errors", {}), notes=final.get("notes", []),
                     evidence=_store(final), stop_reason=final.get("stop_reason"),
                     drafts=final.get("drafts", []), reviews=final.get("reviews", []),
                     system="multi_agent_critic" if use_critic else "multi_agent")
