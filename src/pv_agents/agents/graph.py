"""The orchestrator: a LangGraph graph that decides which agent runs when.

    START -> normalize --(drug or event not found)--> END
                 |
                 +--> faers ------+
                 +--> label ------+--> writer --> END
                 +--> literature -+
                 +--> trials -----+

The flow is fixed in code: every assessment needs all four sources, the same
process must run every time (auditability), and the four specialists do not
depend on each other, so they run in parallel. The models decide only what
happens inside each step.

Each specialist writes into its own key of the shared state; the reducers
below merge them, so parallel branches never overwrite each other.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from pv_agents.agents.base import Agent, AgentContext, AgentFailed, Case, EvidenceStore
from pv_agents.agents.faers_agent import FaersAgent
from pv_agents.agents.label_agent import LabelAgent
from pv_agents.agents.literature_agent import LiteratureAgent
from pv_agents.agents.trace import BudgetExceeded
from pv_agents.agents.trials_agent import TrialsAgent
from pv_agents.agents.writer_agent import WriterAgent, WriterDraft
from pv_agents.schemas import Assessment

SPECIALISTS: dict[str, Agent[Any]] = {a.name: a for a in (FaersAgent(), LabelAgent(), LiteratureAgent(), TrialsAgent())}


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


def build_graph(ctx: AgentContext):
    """The graph for one run. Nodes close over the shared MCP session and trace."""

    async def normalize(state: State) -> dict[str, Any]:
        """Code, not a model: the names must be resolved before anything else runs."""
        case = state["case"].model_copy()
        ctx.trace.step("orchestrator", f"normalize {case.drug!r} / {case.event!r}")
        drug = await ctx.toolbox.call("normalize_drug", {"name": case.drug}, agent="orchestrator", trace=ctx.trace)
        if drug.status != "ok":
            return {"stop_reason": f"Drug not recognised: {drug.summary}"}
        ingredients = drug.data["ingredients"]
        if len(ingredients) > 1:
            return {"stop_reason": f"{case.drug} is a combination of {', '.join(ingredients)}. "
                                   "Assess each ingredient separately."}
        notes = list(drug.warnings)
        case.ingredient = ingredients[0]
        if case.brand is None and drug.data["matched_name"].lower() != case.ingredient:
            case.brand = drug.data["matched_name"]

        event = await ctx.toolbox.call("resolve_adverse_event", {"event": case.event},
                                       agent="orchestrator", trace=ctx.trace)
        if event.status == "error" or (event.data or {}).get("term") is None and not (event.data or {}).get("candidates"):
            return {"stop_reason": f"Event not found in FAERS: {event.summary}"}
        if event.data["term"]:
            case.event_term = event.data["term"]
        else:
            case.event_term = event.data["candidates"][0]["term"]
            notes.append(f"No exact FAERS term for {case.event!r}; used the closest stored term {case.event_term}.")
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
        store = EvidenceStore()
        for part in state.get("evidence", []):
            store.merge(part)
        context = {"findings": state.get("findings", {}), "facts": state.get("facts", {}),
                   "errors": state.get("errors", {}), "known_ids": store.ids()}
        try:
            result = await WriterAgent().run(state["case"], ctx, context)
        except (AgentFailed, BudgetExceeded) as exc:
            ctx.trace.step("writer", f"failed: {exc}")
            return {"errors": {"writer": str(exc)}, "draft": None}
        return {"draft": result.finding}

    graph = StateGraph(State)
    graph.add_node("normalize", normalize)
    for name, agent in SPECIALISTS.items():
        graph.add_node(name, specialist_node(agent))
        graph.add_edge(name, "writer")  # writer waits for all four
    graph.add_node("writer", writer)
    graph.add_edge(START, "normalize")
    graph.add_conditional_edges("normalize", after_normalize, [*SPECIALISTS, END])
    graph.add_edge("writer", END)
    return graph.compile()


async def assess(case: Case, ctx: AgentContext) -> RunResult:
    """Run the whole graph for one drug-event pair."""
    final: State = await build_graph(ctx).ainvoke({"case": case, "notes": [], "findings": {}, "facts": {},
                                                   "errors": {}, "evidence": [], "draft": None})
    store = EvidenceStore()
    for part in final.get("evidence", []):
        store.merge(part)
    case = final["case"]
    draft = final.get("draft")
    assessment = None
    if draft is not None:
        how = final["facts"].get("label", {}).get("how_listed")
        assessment = Assessment(
            drug=case.ingredient, event=case.event, classification=draft.classification,
            label_status="unknown" if how in (None, "label_not_found") else
                         "listed" if how in {"boxed_warning", "warning_or_precaution", "contraindication",
                                             "adverse_reactions_only"} else "not_listed",
            claims=draft.claims, limitations=draft.limitations, recommended_next_step=draft.recommended_next_step,
        )
    return RunResult(case=case, assessment=assessment, draft=draft, findings=final.get("findings", {}),
                     facts=final.get("facts", {}), errors=final.get("errors", {}), notes=final.get("notes", []),
                     evidence=store, stop_reason=final.get("stop_reason"))
