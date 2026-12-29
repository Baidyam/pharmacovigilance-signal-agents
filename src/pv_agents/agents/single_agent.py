"""Baseline for the evaluation: one agent with every tool, and no specialists or critic.

It gets the same model, the same normalized case, the same tools through MCP,
the same classification definitions and the same citation check as the
multi-agent system. What it lacks is the structure: no specialist rules (such
as "check confounding before you submit"), no facts copied by code, no critic.
Comparing the two measures what the structure adds.
"""

from __future__ import annotations

from typing import Any

from pv_agents.agents.base import Agent, AgentContext, AgentFailed, Case
from pv_agents.agents.graph import RunResult, normalize_case
from pv_agents.agents.observe import observe_run
from pv_agents.agents.trace import BudgetExceeded
from pv_agents.agents.writer_agent import WriterDraft
from pv_agents.schemas import Assessment

INSTRUCTIONS = """
You are a pharmacovigilance analyst. Assess whether there is a safety signal
for a drug and an adverse event, using the tools, then submit the assessment.

Gather evidence from all four sources: FAERS (faers_disproportionality, and
faers_co_reported_drugs to check confounding, leaving out every member of a
suspect class with exclude_drugs; if the disease being treated is a risk factor
for the event, compare with an active comparator drug for the same disease), the FDA label
(check_label_for_event), PubMed (search_literature) and ClinicalTrials.gov
(search_clinical_trials, get_trial_adverse_events). In every FAERS call, pass
the equivalent FAERS terms you are given as also_terms.

Classification:
- known_signal: the event is on the label (warning, precaution,
  contraindication or adverse reactions), as the same event, a synonym, or a
  broader term that includes it; a related but different event (myalgia for
  rhabdomyolysis) does not count. A labelled event is a known risk whatever
  FAERS shows.
- possible_new_signal: the event is not on the label, AND either
  disproportionate FAERS reporting that neither co-reported drugs nor the
  disease being treated explains, or literature that consistently supports an
  association, or trials with more events on the drug. Mixed literature or case
  reports alone are not enough.
- no_signal: not on the label, no disproportionate reporting (or confounding
  likely explains it), and no consistent support from literature or trials.
  Confounding is only "likely" if the exclusion test leaves enough reports
  (at least 10, and a quarter of the original) to say so.
- insufficient_evidence: not on the label, and the evidence is too thin or too
  conflicting to decide. It means "needs human review". A missed signal costs
  more than a false alarm: when unsure, prefer it to no_signal.

Claims: short factual statements, ids c1, c2..., each citing the evidence_ids
it relies on. A search result's ID (pubmed-search-..., trials-search-...)
supports "no papers" or "no trials" claims.
"""


class SingleAgent(Agent[WriterDraft]):
    name = "single"
    tools = ("faers_disproportionality", "faers_co_reported_drugs", "check_label_for_event",
             "search_literature", "search_clinical_trials", "get_trial_adverse_events")
    output = WriterDraft
    instructions = INSTRUCTIONS
    max_turns = 16
    max_tool_calls = 20

    def task(self, case: Case, context: dict[str, Any]) -> str:
        return (f"Drug (ingredient): {case.ingredient}\nBrand: {case.brand or 'none given'}\n"
                f"Event: {case.event}\nExact FAERS term: {case.event_term}\n"
                f"Equivalent FAERS terms (also_terms): {', '.join(case.faers_terms) or 'none'}\n"
                f"Synonyms: {', '.join(case.synonyms) or 'none'}\nAssess this drug-event pair.")


def _label_status_from_tools(result_store) -> str:
    statuses = [data.get("status") for tool, _, data in result_store.results
                if tool == "check_label_for_event" and isinstance(data, dict)]
    if "listed" in statuses:
        return "listed"
    if "not_listed" in statuses:
        return "not_listed"
    return "unknown"


async def assess_single(case: Case, ctx: AgentContext) -> RunResult:
    with observe_run(case, ctx.trace, "single_agent") as observed:
        result = await _assess_single(case, ctx)
        observed.result = result
    return result


async def _assess_single(case: Case, ctx: AgentContext) -> RunResult:
    normalized, notes, stop = await normalize_case(case, ctx)
    if stop:
        return RunResult(case=case, assessment=None, draft=None, notes=notes, stop_reason=stop, system="single_agent")
    try:
        result = await SingleAgent().run(normalized, ctx)
    except (AgentFailed, BudgetExceeded) as exc:
        return RunResult(case=normalized, assessment=None, draft=None, notes=notes,
                         errors={"single": str(exc)}, system="single_agent")
    draft = result.finding
    assessment = Assessment(
        drug=normalized.ingredient, event=normalized.event, classification=draft.classification,
        label_status=_label_status_from_tools(result.evidence),  # type: ignore[arg-type]
        claims=draft.claims, limitations=draft.limitations, recommended_next_step=draft.recommended_next_step,
    )
    return RunResult(case=normalized, assessment=assessment, draft=draft, notes=notes, evidence=result.evidence,
                     drafts=[draft.model_dump()], system="single_agent")
