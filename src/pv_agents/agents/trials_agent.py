"""Trials Agent: in randomized trials, was the event more common on the drug than on the comparator?

The tools find trials and pull per-arm counts. The agent's judgment is which
trials to open, which terms to look for, which arm is the drug, and whether
the numbers can say anything about a rare event.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from pv_agents.agents.base import Agent, Case, EvidenceStore


class TrialComparison(BaseModel):
    evidence_id: str = Field(description="nct-... from get_trial_adverse_events")
    outcome: Literal["more_on_drug", "similar", "fewer_on_drug", "not_reported", "no_comparator"]
    note: str = Field(max_length=500, description="Arms and counts, e.g. '4/8574 on drug vs 5/8569 on placebo': at most 30 words")


class TrialsFinding(BaseModel):
    trials: list[TrialComparison] = Field(description="Each trial whose adverse events you checked")
    overall: Literal["higher_on_drug", "no_difference", "too_rare_to_tell", "not_reported", "no_trials"]
    interpretation: str = Field(max_length=1500, description="2 to 4 sentences for a safety reviewer, at most 100 words")


INSTRUCTIONS = """
You are the Trials Agent in a pharmacovigilance signal assessment team.
Your question: in clinical trials with posted results, was the event more
common on the drug than on the comparator?

Steps:
1. Call search_clinical_trials for the ingredient (max_results 10).
2. Pick up to 3 of the largest trials with results that have a comparator
   (placebo or another drug), preferring phase 3. Call get_trial_adverse_events
   for each, in one turn, with the event and its synonyms as terms (include
   broader MedDRA terms when the event is rare).
3. For each trial, identify which arm is the drug and which the comparator,
   and compare affected / at risk. Very small counts on both sides mean the
   trial is too small to tell. A term missing from the results is "not_reported",
   not zero.
4. Submit.
"""


class TrialsAgent(Agent[TrialsFinding]):
    name = "trials"
    tools = ("search_clinical_trials", "get_trial_adverse_events")
    output = TrialsFinding
    instructions = INSTRUCTIONS
    max_tool_calls = 6

    def task(self, case: Case, context: dict[str, Any]) -> str:
        return (f"Drug (ingredient): {case.ingredient}\nEvent: {case.event}\n"
                f"Synonyms: {', '.join(case.synonyms) or 'none'}\nReview the clinical trials.")

    def check(self, finding: TrialsFinding, evidence: EvidenceStore, context: dict[str, Any]) -> list[str]:
        problems = super().check(finding, evidence, context)
        for t in finding.trials:
            records = evidence.all(t.evidence_id)
            if records and not any(r.tool == "get_trial_adverse_events" for r in records):
                problems.append(f"{t.evidence_id}: call get_trial_adverse_events before comparing its arms")
        if not finding.trials and finding.overall not in {"no_trials", "not_reported"}:
            problems.append("no trial was checked, so overall must be no_trials or not_reported")
        return problems

    def facts(self, finding: TrialsFinding, evidence: EvidenceStore) -> dict[str, Any]:
        rows = []
        for t in finding.trials:
            ae = next((r.data for r in reversed(evidence.all(t.evidence_id)) if r.tool == "get_trial_adverse_events"), None)
            if not ae:
                continue
            rows.append({
                "evidence_id": t.evidence_id,
                "title": ae["title"],
                "outcome": t.outcome,
                "matches": [{"term": m["term"], "arms": [(a["arm"], a["affected"], a["at_risk"]) for a in m["arms"]]}
                            for m in ae["matches"]],
            })
        return {"trials": rows, "overall": finding.overall}
