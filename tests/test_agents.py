"""Offline tests for the agents and the orchestrator.

The chat model is replaced by a script of replies, so these tests cost
nothing and are repeatable. Tools run for real through the MCP server in
memory, with the data functions underneath replaced by the same fakes the
server tests use (no network).
"""

from itertools import count

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from test_mcp_server import fakes  # noqa: F401 - pytest fixture

from pv_agents.agents.base import AgentContext, AgentFailed, Case
from pv_agents.agents.faers_agent import FaersAgent
from pv_agents.agents.graph import assess
from pv_agents.agents.report import to_markdown
from pv_agents.agents.toolbox import Toolbox
from pv_agents.agents.trace import RunTrace

_ids = count()


@pytest.fixture
def anyio_backend():
    return "asyncio"


def reply(*calls: tuple[str, dict], cost: float = 0.0001) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": n, "args": a, "id": f"call{next(_ids)}", "type": "tool_call"} for n, a in calls],
        response_metadata={"model_name": "scripted", "token_usage": {"cost": cost}},
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
    )


class Scripted:
    """Stands in for a chat model: returns the planned replies in order."""

    def __init__(self, *turns: AIMessage):
        self.turns = list(turns)
        self.tool_names: list[str] = []
        self.feedback: list[str] = []  # what the agent loop sent back for each tool call
        self.tasks: list[str] = []

    def bind_tools(self, tools, tool_choice=None):
        self.tool_names = [t["function"]["name"] for t in tools]
        assert tool_choice == "any"
        return self

    async def ainvoke(self, messages):
        self.feedback = [m.content for m in messages if isinstance(m, ToolMessage)]
        self.tasks.append(messages[1].content)  # the task the agent was given
        if not self.turns:
            return reply()
        return self.turns.pop(0)


def context(toolbox, models: dict[str, Scripted], **trace_kw) -> AgentContext:
    trace = RunTrace("Farxiga", "Fournier's gangrene", **({"max_cost_usd": 1.0} | trace_kw))
    return AgentContext(toolbox=toolbox, trace=trace, model_for=lambda name: models[name])


CASE = Case(drug="Farxiga", event="Fournier's gangrene", ingredient="dapagliflozin",
            event_term="FOURNIER^S GANGRENE", brand="Farxiga")
FAERS_ARGS = {"ingredient": "dapagliflozin", "event_term": "FOURNIER^S GANGRENE"}
GOOD_FAERS = {"main_evidence_id": "faers-x-y", "confounding": "unlikely", "confounding_by_indication": "not_applicable",
              "confounding_evidence_ids": ["faers-coreported-x-y"],
              "interpretation": "Reported more often with dapagliflozin; not explained by co-reported drugs."}


# --- One agent -------------------------------------------------------------------------


@pytest.mark.anyio
async def test_faers_agent_must_check_confounding_before_it_is_accepted(fakes):
    model = Scripted(
        reply(("faers_disproportionality", FAERS_ARGS)),
        # Submits too early: the screening rule is met but confounding is not checked
        reply(("submit_finding", {"main_evidence_id": "faers-x-y", "confounding": "not_needed", "confounding_by_indication": "not_applicable",
                                  "interpretation": "Strong signal."})),
        reply(("faers_co_reported_drugs", FAERS_ARGS),
              ("faers_disproportionality", FAERS_ARGS | {"exclude_drugs": ["metformin"]})),
        reply(("submit_finding", GOOD_FAERS)),
    )
    async with Toolbox() as toolbox:
        ctx = context(toolbox, {"faers": model})
        result = await FaersAgent().run(CASE, ctx)

    assert model.tool_names == ["faers_disproportionality", "faers_co_reported_drugs", "submit_finding"]
    assert result.finding.confounding == "unlikely"
    # Numbers in facts come from the tool results, not from the model
    assert result.facts["main"]["reports"] == 20 and result.facts["main"]["meets_screening_rule"] is True
    assert result.facts["top_co_reported"][0] == ("EMPAGLIFLOZIN", 0.66)
    tools_run = [e["tool"] for e in ctx.trace.events if e["kind"] == "tool"]
    # The last two run in parallel (asyncio.gather), so their order in the trace can vary
    assert tools_run[0] == "faers_disproportionality"
    assert sorted(tools_run[1:]) == ["faers_co_reported_drugs", "faers_disproportionality"]
    assert ctx.trace.totals()["llm_calls"] == 4


@pytest.mark.anyio
async def test_rejection_reasons_go_back_to_the_model(fakes):
    model = Scripted(
        reply(("faers_disproportionality", FAERS_ARGS)),
        reply(("submit_finding", {"main_evidence_id": "faers-x-y", "confounding": "not_needed", "confounding_by_indication": "not_applicable",
                                  "interpretation": "x"})),
        reply(("submit_finding", GOOD_FAERS | {"confounding_evidence_ids": ["faers-made-up"]})),
    )
    async with Toolbox() as toolbox:
        agent = FaersAgent()
        agent.max_turns = 4  # the 4th turn receives the 3rd answer's rejection
        with pytest.raises(AgentFailed):
            await agent.run(CASE, context(toolbox, {"faers": model}))
    assert "Not accepted" in model.feedback[-1]
    assert "'faers-made-up' was not returned by any tool" in model.feedback[-1]


@pytest.mark.anyio
async def test_tools_outside_the_agents_list_are_refused(fakes):
    model = Scripted(reply(("search_literature", {"ingredient": "x", "event": "y"})))
    async with Toolbox() as toolbox:
        agent = FaersAgent()
        agent.max_turns = 1
        ctx = context(toolbox, {"faers": model})
        with pytest.raises(AgentFailed):
            await agent.run(CASE, ctx)
    assert ctx.trace.tool_calls == 0


@pytest.mark.anyio
async def test_budget_stops_the_run(fakes):
    model = Scripted(reply(("faers_disproportionality", FAERS_ARGS), cost=0.02))
    async with Toolbox() as toolbox:
        ctx = context(toolbox, {"faers": model}, max_cost_usd=0.01)
        from pv_agents.agents.trace import BudgetExceeded

        with pytest.raises(BudgetExceeded):
            await FaersAgent().run(CASE, ctx)


# --- The whole graph -----------------------------------------------------------------------


APPROVE = reply(("submit_finding", {"verdict": "approve", "issues": [], "summary": "Accurate and well cited."}))


def draft(text: str = "20 FAERS reports.", classification: str = "known_signal") -> AIMessage:
    return reply(("submit_finding", {
        "classification": classification, "rationale": "Disproportionate reporting, on the label.",
        "claims": [{"id": "c1", "text": text, "evidence_ids": ["faers-x-y"]},
                   {"id": "c2", "text": "In Warnings and Precautions.", "evidence_ids": ["label-1"]}],
        "limitations": [], "recommended_next_step": "Routine monitoring."}))


def revise(problem: str = "c1 says 'papers' but cites FAERS.") -> AIMessage:
    return reply(("submit_finding", {"verdict": "revise", "summary": "One wrong citation.", "issues": [
        {"claim_id": "c1", "kind": "wrong_citation", "severity": "must_fix", "problem": problem,
         "fix": "Cite the paper."}]}))


def scripted_team(classification: str = "known_signal") -> dict[str, Scripted]:
    trial = {"nct_id": "NCT01730534", "terms": ["Fournier's gangrene", "necrotizing fasciitis"]}
    return {
        "critic": Scripted(APPROVE),
        "faers": Scripted(
            reply(("faers_disproportionality", FAERS_ARGS)),
            reply(("faers_co_reported_drugs", FAERS_ARGS)),
            reply(("submit_finding", GOOD_FAERS)),
        ),
        "label": Scripted(
            reply(("check_label_for_event", {"ingredient": "dapagliflozin", "event": "Fournier's gangrene",
                                             "brand": "Farxiga"})),
            reply(("submit_finding", {"evidence_id": "label-1", "how_listed": "warning_or_precaution", "match_type": "exact",
                                      "interpretation": "In Warnings and Precautions."})),
        ),
        "literature": Scripted(
            reply(("search_literature", {"ingredient": "dapagliflozin", "event": "Fournier's gangrene"})),
            reply(("submit_finding", {"papers": [{"evidence_id": "pmid-111", "study_type": "case_report",
                                                  "relevance": "direct", "direction": "supports", "note": "A case."}],
                                      "overall": "consistent_support", "interpretation": "One case report."})),
        ),
        "trials": Scripted(
            reply(("search_clinical_trials", {"ingredient": "dapagliflozin"})),
            reply(("get_trial_adverse_events", trial)),
            reply(("submit_finding", {"trials": [{"evidence_id": "nct-NCT01730534", "outcome": "similar",
                                                  "note": "4/8574 vs 5/8569"}],
                                      "overall": "too_rare_to_tell", "interpretation": "Too rare."})),
        ),
        "writer": Scripted(
            reply(("submit_finding", {
                "classification": classification, "rationale": "Disproportionate reporting, on the label.",
                "claims": [{"id": "c1", "text": "20 FAERS reports, ROR 20.2.", "evidence_ids": ["faers-x-y"]},
                           {"id": "c2", "text": "In Warnings and Precautions.", "evidence_ids": ["label-1"]}],
                "limitations": ["FAERS is not deduplicated."],
                "recommended_next_step": "Routine monitoring."})),
            reply(("submit_finding", {
                "classification": "known_signal", "rationale": "On the label.",
                "claims": [{"id": "c1", "text": "20 FAERS reports.", "evidence_ids": ["faers-x-y"]},
                           {"id": "c2", "text": "Labelled.", "evidence_ids": ["label-1"]}],
                "limitations": [], "recommended_next_step": "Routine monitoring."})),
        ),
    }


@pytest.mark.anyio
async def test_full_graph_runs_all_four_specialists_then_the_writer(fakes):
    team = scripted_team()
    async with Toolbox() as toolbox:
        ctx = context(toolbox, team)
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), ctx)

    assert result.stop_reason is None and result.errors == {}
    assert result.case.ingredient == "dapagliflozin" and result.case.event_term == "FOURNIER^S GANGRENE"
    assert set(result.findings) == {"faers", "label", "literature", "trials"}
    assert result.assessment.classification == "known_signal"
    assert result.assessment.label_status == "listed"
    assert {"faers-x-y", "label-1", "pmid-111", "nct-NCT01730534"} <= result.evidence.ids()

    agents_in_order = [e["agent"] for e in ctx.trace.events if e["kind"] == "step" and e["message"] == "started"]
    assert set(agents_in_order[:4]) == {"faers", "label", "literature", "trials"} and agents_in_order[4] == "writer"

    md = to_markdown(result, ctx.trace.totals())
    assert "KNOWN SIGNAL" in md and "`faers-x-y`" in md and "4/8,574" in md


@pytest.mark.anyio
async def test_writer_cannot_call_a_labelled_event_a_new_signal(fakes):
    team = scripted_team(classification="possible_new_signal")
    async with Toolbox() as toolbox:
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), context(toolbox, team))
    # First draft rejected by the code rule, second accepted
    assert "so it is a known_signal" in team["writer"].feedback[-1]
    assert result.assessment.classification == "known_signal"


@pytest.mark.anyio
async def test_one_failing_specialist_does_not_stop_the_run(fakes):
    team = scripted_team()
    team["trials"] = Scripted(*[reply()] * 8)  # never calls a tool or submits
    async with Toolbox() as toolbox:
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), context(toolbox, team))
    assert "trials" in result.errors and result.assessment is not None
    assert "Trials**: not available" in to_markdown(result)


@pytest.mark.anyio
async def test_unknown_drug_stops_before_any_agent_runs(fakes, monkeypatch):
    from pv_agents import mcp_server
    from pv_agents.schemas import DrugNormalization

    monkeypatch.setattr(mcp_server, "rxnorm_normalize", lambda name: DrugNormalization(
        query=name, rxcui=None, matched_name=None, ingredients=[], ingredient_rxcuis=[], method="not_found"))
    team = scripted_team()
    async with Toolbox() as toolbox:
        ctx = context(toolbox, team)
        result = await assess(Case(drug="Notadrug", event="rash"), ctx)
    assert result.stop_reason.startswith("Drug not recognised")
    assert ctx.trace.totals()["llm_calls"] == 0
    assert "Stopped" in to_markdown(result)


# --- Critic and revision loop -----------------------------------------------------------


@pytest.mark.anyio
async def test_critic_sends_the_draft_back_and_the_writer_fixes_it(fakes):
    team = scripted_team()
    team["writer"] = Scripted(draft("Papers report 20 cases."), draft("20 FAERS reports."))
    team["critic"] = Scripted(revise(), APPROVE)
    async with Toolbox() as toolbox:
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), context(toolbox, team))

    assert [r["verdict"] for r in result.reviews] == ["revise", "approve"]
    assert len(result.drafts) == 2
    assert result.draft.claims[0].text == "20 FAERS reports."
    # The writer saw the critic's issue when revising
    writer_task = team["writer"].tasks[-1]
    assert "c1 says 'papers' but cites FAERS." in writer_task and "previous_draft" in writer_task
    # The critic saw the code's flag on the first draft
    assert "mentions 'Papers' but cites no pmid- evidence" in team["critic"].tasks[0]
    md = to_markdown(result)
    assert "Final verdict: **approve** after 1 revision(s)" in md and "Fixed after review" in md


@pytest.mark.anyio
async def test_revisions_stop_at_the_limit(fakes):
    team = scripted_team()
    team["writer"] = Scripted(draft(), draft(), draft(), draft())
    team["critic"] = Scripted(revise(), revise(), revise(), revise())
    async with Toolbox() as toolbox:
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), context(toolbox, team))
    assert len(result.drafts) == 3 and len(result.reviews) == 3  # first draft + 2 revisions
    assert result.assessment is not None
    assert "Unresolved issues" in to_markdown(result)


@pytest.mark.anyio
async def test_no_critic_mode_skips_the_review(fakes):
    team = scripted_team()
    async with Toolbox() as toolbox:
        ctx = context(toolbox, team)
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), ctx, use_critic=False)
    assert result.reviews == [] and result.system == "multi_agent"
    assert "critic" not in {e["agent"] for e in ctx.trace.events}


def test_auto_flags():
    from pv_agents.agents.critic_agent import auto_flags
    from pv_agents.agents.writer_agent import WriterDraft

    d = WriterDraft(classification="no_signal", rationale="Dapagliflozin causes it. It does not cause rash.",
                    limitations=[], recommended_next_step="x", claims=[
                        {"id": "c1", "text": "No papers were found.", "evidence_ids": ["label-1"]},
                        {"id": "c2", "text": "ROR 3.0 in FAERS.", "evidence_ids": ["faers-a-b"]}])
    flags = auto_flags(d)
    assert "c1: mentions 'papers' but cites no pmid- evidence" in flags
    assert "rationale: possible causal wording 'causes'" in flags
    assert not any(f.startswith("c2") for f in flags)
    assert sum("causal" in f for f in flags) == 1  # "does not cause" is not flagged


# --- Single-agent baseline ---------------------------------------------------------------


@pytest.mark.anyio
async def test_single_agent_baseline(fakes):
    from pv_agents.agents.single_agent import assess_single

    single = Scripted(
        reply(("faers_disproportionality", FAERS_ARGS),
              ("check_label_for_event", {"ingredient": "dapagliflozin", "event": "Fournier's gangrene"})),
        draft(),
    )
    async with Toolbox() as toolbox:
        result = await assess_single(Case(drug="Farxiga", event="Fournier's gangrene"), context(toolbox, {"single": single}))
    assert result.system == "single_agent"
    assert result.assessment.classification == "known_signal"
    assert result.assessment.label_status == "listed"  # read from the label tool's result by code
    assert "search_literature" in single.tool_names and "faers_co_reported_drugs" in single.tool_names


def test_too_long_text_gets_a_length_the_model_can_act_on():
    from pv_agents.agents.writer_agent import WriterAgent

    _, message = WriterAgent()._review({
        "classification": "no_signal", "rationale": "x" * 2100, "limitations": [], "recommended_next_step": "y",
        "claims": [{"id": "c1", "text": "a", "evidence_ids": ["e"]}, {"id": "c2", "text": "b", "evidence_ids": ["e"]}],
    }, None, {"known_ids": {"e"}, "facts": {}})
    assert "rationale: 2100 characters, the limit is 2000. Shorten it to about 285 words." in message


@pytest.mark.anyio
async def test_minor_issues_do_not_block_approval_and_are_not_sent_back(fakes):
    minor = {"claim_id": "c2", "kind": "other", "severity": "minor", "problem": "Could name the section.", "fix": "x"}
    must = {"claim_id": "c1", "kind": "wrong_citation", "severity": "must_fix", "problem": "Wrong source.", "fix": "y"}
    team = scripted_team()
    team["writer"] = Scripted(draft(), draft())
    team["critic"] = Scripted(
        reply(("submit_finding", {"verdict": "revise", "summary": "s", "issues": [must, minor]})),
        reply(("submit_finding", {"verdict": "approve", "summary": "s", "issues": [minor]})),
    )
    async with Toolbox() as toolbox:
        result = await assess(Case(drug="Farxiga", event="Fournier's gangrene"), context(toolbox, team))
    assert [r["verdict"] for r in result.reviews] == ["revise", "approve"]
    revise_task = team["writer"].tasks[-1]
    assert "Wrong source." in revise_task and "Could name the section." not in revise_task
    assert "previous_reviews" in team["critic"].tasks[-1] and "Wrong source." in team["critic"].tasks[-1]
    md = to_markdown(result)
    assert "Minor points:" in md and "Unresolved" not in md


def test_critic_verdict_must_match_severity():
    from pv_agents.agents.critic_agent import CriticAgent

    agent, ctx = CriticAgent(), {"draft": type("D", (), {"claims": []})()}
    minor = {"claim_id": None, "kind": "other", "severity": "minor", "problem": "p", "fix": "f"}
    _, msg = agent._review({"verdict": "revise", "summary": "s", "issues": [minor]}, None, ctx)
    assert "with only minor issues, approve" in msg
    _, msg = agent._review({"verdict": "approve", "summary": "s", "issues": [minor | {"severity": "must_fix"}]}, None, ctx)
    assert "cannot have must_fix" in msg



# --- Confounding by indication and the new-signal rule -----------------------------------


@pytest.mark.anyio
async def test_active_comparator_must_be_another_drug(fakes):
    comparator_args = {"ingredient": "sitagliptin", "event_term": "FOURNIER^S GANGRENE"}
    with_indication = GOOD_FAERS | {"confounding_by_indication": "likely"}
    model = Scripted(
        reply(("faers_disproportionality", FAERS_ARGS), ("faers_co_reported_drugs", FAERS_ARGS)),
        reply(("submit_finding", with_indication)),  # no comparator cited
        reply(("faers_disproportionality", comparator_args)),
        reply(("submit_finding", with_indication | {"comparator_evidence_ids": ["faers-x-y"]})),  # the drug itself
        reply(("submit_finding", with_indication | {"comparator_evidence_ids": ["faers-x-y"]})),
    )
    async with Toolbox() as toolbox:
        agent = FaersAgent()
        agent.max_turns = 5  # the 5th turn receives the 4th answer's rejection
        with pytest.raises(AgentFailed):
            await agent.run(CASE, context(toolbox, {"faers": model}))
    # The fake FAERS tool gives every ingredient the same evidence id, so the
    # comparator here looks like the drug itself: exactly what the check catches.
    assert "is the drug itself, not a comparator" in model.feedback[-1]


def test_possible_new_signal_needs_support_that_survives_confounding():
    from pv_agents.agents.writer_agent import new_signal_supported

    met = {"main": {"meets_screening_rule": True}}
    assert new_signal_supported({"faers": met | {"confounding": "unlikely", "confounding_by_indication": "unlikely"}})
    assert not new_signal_supported({"faers": met | {"confounding": "likely"}})
    assert not new_signal_supported({"faers": met | {"confounding_by_indication": "likely"}})
    not_met = {"faers": {"main": {"meets_screening_rule": False}}}
    assert not new_signal_supported(not_met | {"literature": {"overall": "mixed"}})
    assert new_signal_supported(not_met | {"literature": {"overall": "consistent_support"}})
    assert new_signal_supported(not_met | {"trials": {"overall": "higher_on_drug"}})
