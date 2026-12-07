"""FAERS Analyst: is the event reported disproportionately, and could something else explain it?

The numbers come from the tools. The agent's judgment is about confounding:
- by co-reported drugs: which ones to test, and what excluding them shows;
- by indication: whether the disease the drug treats could explain the event,
  checked against an active comparator (another drug for the same disease).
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
    confounding_by_indication: Literal["not_applicable", "unlikely", "possible", "likely"] = Field(
        description="Could the disease the drug treats explain the event? not_applicable when the screening rule "
                    "is not met, or the disease is not a known risk factor for the event"
    )
    comparator_evidence_ids: list[str] = Field(
        default=[], description="evidence_ids of faers_disproportionality for active comparator drugs"
    )
    interpretation: str = Field(max_length=1500, description="2 to 4 sentences for a safety reviewer, at most 100 words")
    limitations: list[str] = Field(default=[], max_length=5)


INSTRUCTIONS = """
You are the FAERS Analyst in a pharmacovigilance signal assessment team.
Your question: is this event reported disproportionately often with this drug
in FAERS, and if so, could something other than the drug explain it?

Steps:
1. Call faers_disproportionality for the ingredient and the exact event term.
2. If the screening rule is met, check confounding:
   a. faers_co_reported_drugs.
   b. Ignore background drugs expected for the same patients unless they are on
      a very large share of reports and are themselves known for this event.
      For each candidate that could plausibly cause the event, especially drugs
      in a class known for it, call faers_disproportionality again with
      exclude_drugs. Exclude every member of that class together (all the
      SGLT2 inhibitors, for example), not only the ones listed.
   c. If the ROR falls to about 1 or the rule is no longer met, confounding is
      likely, but only if the exclusion leaves enough reports to tell: at
      least 10, and at least a quarter of the original. If fewer remain, the
      test is inconclusive: use possible, and prefer an active comparator
      (step 3) to judge it. If the ROR stays well above 2, it is unlikely.
3. If the screening rule is met, ask whether the disease the drug treats is
   itself a risk factor for the event (diabetes for infections, epilepsy for
   rhabdomyolysis, depression for suicidal ideation). If it is, run
   faers_disproportionality for one or two active comparators: drugs used for
   the same disease, from a different class, not known for this event.
   - Comparator ROR similar to the drug's (confidence intervals overlap, or
     within about 1.5 times): confounding_by_indication is likely.
   - Drug's ROR clearly above the comparators': unlikely.
   If the disease is not a risk factor, use not_applicable.
4. Optionally check both sexes (sex="male", then "female") if that adds something.
5. Submit. Main_evidence_id is the result with no exclusions, sex or dates.

If you are given equivalent FAERS terms, pass them as also_terms in EVERY
faers_disproportionality and faers_co_reported_drugs call, so all results
count the same group of terms.
"""


class FaersAgent(Agent[FaersFinding]):
    name = "faers"
    tools = ("faers_disproportionality", "faers_co_reported_drugs")
    output = FaersFinding
    instructions = INSTRUCTIONS

    def task(self, case: Case, context: dict[str, Any]) -> str:
        return (f"Drug (ingredient): {case.ingredient}\n"
                f"Event, exact FAERS term: {case.event_term}\n"
                f"Equivalent FAERS terms (also_terms): {', '.join(case.faers_terms) or 'none'}\n"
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
        case = context.get("case")
        wanted = set(getattr(case, "faers_terms", []) or [])
        if wanted and not wanted <= set(counts.get("also_terms", [])):
            problems.append(f"the main result must count the equivalent terms too: call faers_disproportionality "
                            f"with also_terms={sorted(wanted)}")
        if finding.confounding == "likely":
            a = counts["table"]["a"]
            adjusted = [evidence.latest(e).data["counts"]["table"]["a"]  # type: ignore[union-attr]
                        for e in finding.confounding_evidence_ids
                        if e in evidence and evidence.latest(e).tool == "faers_disproportionality"]  # type: ignore[union-attr]
            if adjusted and max(adjusted) < max(10, a / 4):
                problems.append(f"after the exclusions only {max(adjusted)} of {a} reports remain: too few to call "
                                "confounding likely. Use possible, or test an active comparator")
        met = main.data["stats"]["meets_evans_criteria"]
        if met and finding.confounding == "not_needed":
            problems.append("the screening rule is met: check confounding (faers_co_reported_drugs, then exclude_drugs)")
        if met and not finding.confounding_evidence_ids:
            problems.append("cite the confounding check in confounding_evidence_ids")
        if finding.confounding == "likely" and not finding.suspected_confounders:
            problems.append("name the suspected_confounders when confounding is likely")
        if not met and finding.confounding_by_indication != "not_applicable":
            problems.append("the screening rule is not met, so confounding_by_indication is not_applicable")
        if finding.confounding_by_indication in {"unlikely", "possible", "likely"}:
            if not finding.comparator_evidence_ids:
                problems.append("cite the active comparator results in comparator_evidence_ids")
            for eid in finding.comparator_evidence_ids:
                record = evidence.latest(eid)
                if record is None:
                    continue
                if record.tool != "faers_disproportionality":
                    problems.append(f"{eid} is not a faers_disproportionality result")
                elif record.data["counts"]["substance"] == counts["substance"]:
                    problems.append(f"{eid} is the drug itself, not a comparator")
        return problems

    def facts(self, finding: FaersFinding, evidence: EvidenceStore) -> dict[str, Any]:
        def stats_of(eid: str) -> dict[str, Any]:
            data = evidence.latest(eid).data  # type: ignore[union-attr]
            s, c = data["stats"], data["counts"]
            return {"evidence_id": eid, "reports": c["table"]["a"], "drug_reports": c["drug_reports"],
                    "terms": [c["event_term"], *c.get("also_terms", [])],
                    "excluded_drugs": c["excluded_drugs"], "prr": _r(s["prr"]), "ror": _r(s["ror"]),
                    "ror_ci95": _r(s["ror_ci95"]), "meets_screening_rule": s["meets_evans_criteria"]}

        adjusted = [stats_of(e) for e in finding.confounding_evidence_ids
                    if e in evidence and evidence.latest(e).tool == "faers_disproportionality"]  # type: ignore[union-attr]
        co = next((evidence.latest(e).data for e in finding.confounding_evidence_ids  # type: ignore[union-attr]
                   if e in evidence and evidence.latest(e).tool == "faers_co_reported_drugs"), None)  # type: ignore[union-attr]
        comparators = [stats_of(e) | {"drug": evidence.latest(e).data["counts"]["substance"]}  # type: ignore[union-attr]
                       for e in finding.comparator_evidence_ids
                       if e in evidence and evidence.latest(e).tool == "faers_disproportionality"]  # type: ignore[union-attr]
        main = evidence.latest(finding.main_evidence_id)
        return {
            "main": stats_of(finding.main_evidence_id),
            "data_as_of": main.data_as_of if main else None,
            "adjusted": adjusted,
            "top_co_reported": [(d["name"], round(d["share"], 2)) for d in (co or {}).get("drugs", [])[:5]],
            "confounding": finding.confounding,
            "suspected_confounders": finding.suspected_confounders,
            "confounding_by_indication": finding.confounding_by_indication,
            "comparators": comparators,
        }
