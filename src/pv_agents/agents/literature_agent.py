"""Literature Agent: what do published papers say about this drug and event?

PubMed search is done by the tool. The agent's judgment is classifying each
paper: what kind of study it is, whether it is really about this drug and
event, and whether it supports an association.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, Field

from pv_agents.agents.base import Agent, Case, EvidenceStore


class PaperAssessment(BaseModel):
    evidence_id: str = Field(description="pmid-... from search_literature")
    study_type: Literal["case_report", "case_series", "observational", "trial", "meta_analysis",
                        "review", "pharmacovigilance", "mechanistic", "other"]
    relevance: Literal["direct", "related", "not_relevant"] = Field(
        description="direct: about this drug (or its class) and this event"
    )
    direction: Literal["supports", "against", "neutral"] = Field(
        description="Does the paper report an association between the drug and the event?"
    )
    note: str = Field(max_length=400, description="What the paper found: at most 25 words")


class LiteratureFinding(BaseModel):
    papers: list[PaperAssessment] = Field(description="Every paper you read, each classified")
    overall: Literal["consistent_support", "mixed", "mostly_against", "little_or_none"]
    interpretation: str = Field(max_length=1500, description="2 to 4 sentences for a safety reviewer, at most 100 words")


INSTRUCTIONS = """
You are the Literature Agent in a pharmacovigilance signal assessment team.
Your question: what does the published literature say about this drug and
this event?

Steps:
1. Call search_literature with the ingredient and the event (max_results 10).
2. If fewer than 3 papers come back, try once more with a synonym.
3. Classify every paper you received from its title, publication type and
   abstract. Case reports show an event happened, not how often or why.
   Observational studies and meta-analyses weigh more.
4. Submit, with one entry per paper.
"""


class LiteratureAgent(Agent[LiteratureFinding]):
    name = "literature"
    tools = ("search_literature",)
    output = LiteratureFinding
    instructions = INSTRUCTIONS
    max_tool_calls = 3

    def task(self, case: Case, context: dict[str, Any]) -> str:
        return (f"Drug (ingredient): {case.ingredient}\nEvent: {case.event}\n"
                f"Synonyms: {', '.join(case.synonyms) or 'none'}\nReview the literature.")

    def check(self, finding: LiteratureFinding, evidence: EvidenceStore, context: dict[str, Any]) -> list[str]:
        problems = super().check(finding, evidence, context)
        returned = {eid for eid in evidence.ids() if eid.startswith("pmid-")}
        assessed = {p.evidence_id for p in finding.papers}
        if missing := sorted(returned - assessed):
            problems.append(f"classify every paper you received; missing: {', '.join(missing)}")
        if not returned and finding.overall != "little_or_none":
            problems.append("no papers were found, so overall must be little_or_none")
        return problems

    def facts(self, finding: LiteratureFinding, evidence: EvidenceStore) -> dict[str, Any]:
        searches = [(req, data) for tool, req, data in evidence.results if tool == "search_literature"]
        relevant = [p for p in finding.papers if p.relevance != "not_relevant"]
        return {
            "papers_assessed": len(finding.papers),
            "relevant": len(relevant),
            "by_type": dict(Counter(p.study_type for p in relevant)),
            "by_direction": dict(Counter(p.direction for p in relevant)),
            "years": sorted({evidence.latest(p.evidence_id).data.get("year")  # type: ignore[union-attr]
                             for p in relevant if evidence.latest(p.evidence_id)} - {None}),
            "searches": len(searches),
            # PubMed matches in all; the agent reads only the top ones, by design
            "pubmed_matches": max((data["total_count"] for _, data in searches), default=0),
            "overall": finding.overall,
        }
