"""Report Writer: weighs the four findings and drafts the cited assessment.

It calls no data tools. It sees the specialists' findings, the numbers code
copied from the evidence, and the list of valid evidence IDs. Code then checks
the classification against hard rules and every citation against the store.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from pv_agents.agents.base import Agent, Case, EvidenceStore
from pv_agents.schemas import Claim, Classification

LABELLED = {"boxed_warning", "warning_or_precaution", "contraindication", "adverse_reactions_only"}


def new_signal_supported(facts: dict[str, Any]) -> bool:
    """Is there evidence that could make an unlabelled event a possible new signal?"""
    faers = facts.get("faers") or {}
    faers_ok = (faers.get("main", {}).get("meets_screening_rule")
                and faers.get("confounding") != "likely"
                and faers.get("confounding_by_indication") != "likely")
    lit_ok = (facts.get("literature") or {}).get("overall") == "consistent_support"
    trials_ok = (facts.get("trials") or {}).get("overall") == "higher_on_drug"
    return bool(faers_ok or lit_ok or trials_ok)


class WriterDraft(BaseModel):
    classification: Classification
    rationale: str = Field(max_length=2000, description="Why this classification, weighing the sources: "
                                                    "at most 150 words")
    claims: list[Claim] = Field(min_length=2, max_length=12,
                                description="One factual statement per item, ids c1, c2..., each citing evidence_ids")
    limitations: list[str] = Field(max_length=6)
    recommended_next_step: str = Field(max_length=800, description="What a human safety reviewer should do next: "
                                                                 "at most 50 words")


INSTRUCTIONS = """
You are the Report Writer in a pharmacovigilance signal assessment team. Four
specialists have gathered evidence. Weigh it and draft the assessment for a
human safety reviewer.

Classification:
- known_signal: the event is on the label (warning, precaution,
  contraindication or adverse reactions; facts.label.how_listed). A labelled
  event is a known risk whatever FAERS shows: weak or absent FAERS reporting
  does not remove it (FAERS counts one exact term, misses unreported cases and
  cannot show incidence). Report the FAERS result in the rationale.
- possible_new_signal: the event is not on the label, AND either
  disproportionate FAERS reporting that neither co-reported drugs nor the
  disease being treated explains, or literature that consistently supports an
  association, or trials with more events on the drug. Mixed literature or case
  reports alone are not enough. This needs human review.
- no_signal: the event is not on the label, there is no disproportionate
  reporting (or confounding likely explains it), and no consistent support
  from literature or trials.
- insufficient_evidence: the event is not on the label and the evidence is too
  thin or too conflicting to decide. It means "needs human review", not "no
  signal": a person will look at it.

A missed signal costs more than a false alarm: when unsure between no_signal
and insufficient_evidence, choose insufficient_evidence.

Weighing:
- FAERS shows reporting disproportionality, not causation or incidence. Say so.
- If confounding is likely, the FAERS result does not support an association.
- Trials are too small for rare events; "no difference" in a small count does
  not rule a rare event out.
- Case reports show that the event occurs with the drug, not how often.
- If a source failed (listed under errors), say the assessment is incomplete.
- The Literature Agent reads the most relevant 10 or so papers by design;
  facts.literature.pubmed_matches is how many PubMed found in all. Reading the
  top papers is not an incomplete search.
- A claim that something was NOT found cites the result that showed it: the
  label for "not on the label", the trial for "not reported in this trial",
  the search (pubmed-search-..., trials-search-...) for "no papers" or "no
  trials". A claim about the literature as a whole ("7 of 10 papers support")
  cites the search and the papers it counts. If no evidence ID covers a
  claim, put it under limitations instead of claims.

Claims: short factual statements. Copy numbers exactly as they appear in "facts"
(already rounded for reporting). Cite the
evidence_ids each claim relies on, only from "valid_evidence_ids".
"""


class WriterAgent(Agent[WriterDraft]):
    name = "writer"
    role = "writer"
    tools = ()
    output = WriterDraft
    instructions = INSTRUCTIONS
    max_turns = 4

    def task(self, case: Case, context: dict[str, Any]) -> str:
        brief = {
            "drug": case.ingredient, "drug_as_entered": case.drug, "event": case.event,
            "faers_term": case.event_term,
            "findings": context["findings"], "facts": context["facts"], "errors": context["errors"],
            "valid_evidence_ids": sorted(context["known_ids"]),
        }
        text = "Draft the assessment from this evidence:\n" + json.dumps(brief, indent=1, default=str)
        if revise := context.get("revise"):
            text += ("\n\nA critic reviewed your previous draft and asked for changes. Submit a revised draft "
                     "that fixes every issue below and keeps what was right. If you are sure an issue is "
                     "wrong, keep your text and say so in one short sentence in the rationale. Keep the "
                     "rationale within 150 words.\n"
                     + json.dumps(revise, indent=1, default=str))
        return text

    def check(self, finding: WriterDraft, evidence: EvidenceStore, context: dict[str, Any]) -> list[str]:
        problems = super().check(finding, evidence, context)
        facts, c = context["facts"], finding.classification
        how_listed = facts.get("label", {}).get("how_listed")
        if how_listed in LABELLED and c != "known_signal":
            problems.append(f"the event is on the label ({how_listed}), so it is a known_signal (a labelled risk) "
                            "whatever FAERS shows; describe the FAERS result in the rationale")
        if c == "known_signal" and how_listed not in LABELLED:
            problems.append("known_signal needs the event on the label, which the Label Agent did not find")
        faers = facts.get("faers", {})
        few = faers.get("main", {}).get("reports", 99) < 3
        no_lit = facts.get("literature", {}).get("overall") in (None, "little_or_none")
        if few and no_lit and c == "possible_new_signal":
            problems.append("fewer than 3 FAERS reports and no literature support: use insufficient_evidence or no_signal")
        if c == "possible_new_signal" and not new_signal_supported(facts):
            problems.append("possible_new_signal needs disproportionate FAERS reporting not explained by confounding "
                            "(co-reported drugs or indication), consistent literature support, or more events on "
                            "the drug in trials. None of these holds: use no_signal or insufficient_evidence")
        return problems
