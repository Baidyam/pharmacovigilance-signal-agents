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
- known_signal: the evidence points to an association AND the event is already
  on the label (warning, precaution, contraindication or adverse reactions).
- possible_new_signal: disproportionate FAERS reporting that confounding does
  not explain, or supportive literature or trials, AND the event is not on the
  label. This needs human review.
- no_signal: no disproportionate reporting, or confounding likely explains it,
  and no supportive literature or trial data.
- insufficient_evidence: too little data (fewer than 3 FAERS reports and little
  literature), or sources conflict so much that no direction is clear.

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
  label for "not on the label", the trial for "not reported in this trial".
  If no evidence ID covers it, put it under limitations instead of claims.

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
        if how_listed in LABELLED and c == "possible_new_signal":
            problems.append(f"the event is on the label ({how_listed}), so it cannot be a new signal")
        if c == "known_signal" and how_listed not in LABELLED:
            problems.append("known_signal needs the event on the label, which the Label Agent did not find")
        faers = facts.get("faers", {})
        few = faers.get("main", {}).get("reports", 99) < 3
        no_lit = facts.get("literature", {}).get("overall") in (None, "little_or_none")
        if few and no_lit and c in {"known_signal", "possible_new_signal"}:
            problems.append("fewer than 3 FAERS reports and no literature support: use insufficient_evidence or no_signal")
        return problems
