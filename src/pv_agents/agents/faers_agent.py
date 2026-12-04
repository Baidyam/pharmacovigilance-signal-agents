"""FAERS Analyst: is the event reported disproportionately, and could another drug explain it?

The numbers come from the tools. The agent's judgment is about confounding:
which co-reported drugs to test, and what the result of excluding them means.
Code makes sure it checked before submitting when the screening rule is met.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from pv_agents.agents.base import Agent, Case, EvidenceStore


def _r(value: Any) -> Any:
    """Round for the report: the full values stay in the evidence store."""
    if isinstance(value, (list, tuple)):
        return [round(v, 1) for v in value]
    return round(value, 1) if isinstance(value, float) else value


class FaersFinding(BaseModel):
    main_evidence_id: str = Field(
        description="evidence_id of faers_disproportionality for the drug and event with no exclusions, sex or dates"
    )
    confounding: Literal["not_needed", "unlikely", "possible", "likely"] = Field(
        description="not_needed only when the screening rule is not met for the main result"
    )
    suspected_confounders: list[str] = Field(default=[], description="Ingredients that may explain the signal")
    confounding_evidence_ids: list[str] = Field(
        default=[], description="evidence_ids of faers_co_reported_drugs and of runs with exclude_drugs"
    )
    interpretation: str = Field(max_length=1500, description="2 to 4 sentences for a safety reviewer, at most 100 words")
    limitations: list[str] = Field(default=[], max_length=5)


INSTRUCTIONS = """
You are the FAERS Analyst in a pharmacovigilance signal assessment team.
Your question: is this event reported disproportionately often with this drug
in FAERS, and if so, could a co-reported drug explain it?

Steps:
1. Call faers_disproportionality for the ingredient and the exact event term.
2. If the screening rule is met, check confounding:
   a. faers_co_reported_drugs.
   b. Ignore background drugs expected for the same patients unless they are on
      a very large share of reports and are themselves known for this event.
      For each candidate that could plausibly cause the event, especially drugs
      in a class known for it, call faers_disproportionality again with
      exclude_drugs (you may group drugs of one class in one call).
   c. If the ROR falls to about 1 or the rule is no longer met, confounding is
      likely. If the ROR stays well above 2, it is unlikely.
3. Optionally check both sexes (sex="male", then "female") if that adds something.
4. Submit. Main_evidence_id is the result with no exclusions, sex or dates.
"""


class FaersAgent(Agent[FaersFinding]):
    name = "faers"
    tools = ("faers_disproportionality", "faers_co_reported_drugs")
    output = FaersFinding
    instructions = INSTRUCTIONS

    def task(self, case: Case, context: dict[str, Any]) -> str:
        return (f"Drug (ingredient): {case.ingredient}\n"
                f"Event, exact FAERS term: {case.event_term}\n"
                f"Assess the FAERS evidence.")

    def check(self, finding: FaersFinding, evidence: EvidenceStore, context: dict[str, Any]) -> list[str]:
        problems = super().check(finding, evidence, context)
        main = evidence.latest(finding.main_evidence_id)
        if main is None:
            return problems
        if main.tool != "faers_disproportionality":
            return problems + ["main_evidence_id must come from faers_disproportionality"]
        counts = main.data["counts"]
        if counts["excluded_drugs"] or finding.main_evidence_id.endswith(("-male", "-female")):
            problems.append("main_evidence_id must be the result with no exclusions and no sex filter")
        met = main.data["stats"]["meets_evans_criteria"]
        if met and finding.confounding == "not_needed":
            problems.append("the screening rule is met: check confounding (faers_co_reported_drugs, then exclude_drugs)")
        if met and not finding.confounding_evidence_ids:
            problems.append("cite the confounding check in confounding_evidence_ids")
        if finding.confounding == "likely" and not finding.suspected_confounders:
            problems.append("name the suspected_confounders when confounding is likely")
        return problems

    def facts(self, finding: FaersFinding, evidence: EvidenceStore) -> dict[str, Any]:
        def stats_of(eid: str) -> dict[str, Any]:
            data = evidence.latest(eid).data  # type: ignore[union-attr]
            s, c = data["stats"], data["counts"]
            return {"evidence_id": eid, "reports": c["table"]["a"], "drug_reports": c["drug_reports"],
                    "excluded_drugs": c["excluded_drugs"], "prr": _r(s["prr"]), "ror": _r(s["ror"]),
                    "ror_ci95": _r(s["ror_ci95"]), "meets_screening_rule": s["meets_evans_criteria"]}

        adjusted = [stats_of(e) for e in finding.confounding_evidence_ids
                    if e in evidence and evidence.latest(e).tool == "faers_disproportionality"]  # type: ignore[union-attr]
        co = next((evidence.latest(e).data for e in finding.confounding_evidence_ids  # type: ignore[union-attr]
                   if e in evidence and evidence.latest(e).tool == "faers_co_reported_drugs"), None)  # type: ignore[union-attr]
        main = evidence.latest(finding.main_evidence_id)
        return {
            "main": stats_of(finding.main_evidence_id),
            "data_as_of": main.data_as_of if main else None,
            "adjusted": adjusted,
            "top_co_reported": [(d["name"], round(d["share"], 2)) for d in (co or {}).get("drugs", [])[:5]],
            "confounding": finding.confounding,
            "suspected_confounders": finding.suspected_confounders,
        }
