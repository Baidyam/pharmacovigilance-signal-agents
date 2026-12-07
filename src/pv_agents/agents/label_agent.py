"""Label Agent: is the event already on the FDA label, and how prominently?

The tool says whether a term matched. The agent's judgment is in trying
synonyms and reading the snippets: a match in a list of reactions is not the
same as a warning, and a mention can even be a negative statement.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from pv_agents.agents.base import Agent, Case, EvidenceStore


class LabelFinding(BaseModel):
    evidence_id: str = Field(description="evidence_id of the label from check_label_for_event")
    how_listed: Literal[
        "boxed_warning", "warning_or_precaution", "contraindication", "adverse_reactions_only",
        "other_mention", "not_mentioned", "label_not_found",
    ] = Field(description="The most prominent place the event appears, judged from the snippets")
    terms_matched: list[str] = Field(default=[], description="Search terms that matched")
    match_type: Literal["exact", "synonym", "broader_term_includes_event", "narrower_form_of_event",
                        "different_event", "none"] = Field(
        description="How the best label term relates to the event asked about. none when nothing matched"
    )
    interpretation: str = Field(max_length=1200, description="Where and how the label covers it: at most 70 words")


# A match of these kinds means the label covers the event; "different_event" does not
COVERS_EVENT = {"exact", "synonym", "broader_term_includes_event", "narrower_form_of_event"}


INSTRUCTIONS = """
You are the Label Agent in a pharmacovigilance signal assessment team.
Your question: is this event already described on the drug's current FDA
label, and how prominently?

Steps:
1. Call check_label_for_event with the event, the synonyms you were given, and
   the brand name if there is one.
2. If it is not listed, try once more with medical synonyms you know (for
   example the MedDRA term, a broader or narrower term).
3. Read every snippet. Decide the most prominent place the event appears.
   A snippet that only says the event was NOT seen, or mentions it about a
   different drug, does not count as listed: use other_mention.
4. Decide match_type: how the label's term relates to the event asked about.
   - exact: the same term.
   - synonym: the same clinical event in other words (hepatotoxicity or
     hepatic failure for drug-induced liver injury; acute renal failure for
     acute kidney injury; myocardial infarction for acute myocardial infarction).
   - broader_term_includes_event: a wider term that contains the event
     (gastrointestinal bleeding contains upper gastrointestinal haemorrhage;
     serious skin reactions naming SJS/TEN contain Stevens-Johnson syndrome).
   - narrower_form_of_event: a specific form of the event (hepatic
     veno-occlusive disease is a form of liver injury).
   - different_event: a related but different event, often milder or a symptom
     (myalgia or muscle weakness is not rhabdomyolysis; nausea is not
     pancreatitis; a rash is not Stevens-Johnson syndrome). This does NOT
     count as listed: use other_mention for how_listed.
   The first four count as the event being on the label. Judge medically,
   not by spelling: a label need not use the exact words to cover the event.
5. Submit.
"""


class LabelAgent(Agent[LabelFinding]):
    name = "label"
    tools = ("check_label_for_event",)
    output = LabelFinding
    instructions = INSTRUCTIONS
    max_tool_calls = 3

    def task(self, case: Case, context: dict[str, Any]) -> str:
        return (f"Drug (ingredient): {case.ingredient}\nBrand: {case.brand or 'none given'}\n"
                f"Event: {case.event}\nSynonyms given: {', '.join(case.synonyms) or 'none'}\n"
                f"Check the label.")

    def check(self, finding: LabelFinding, evidence: EvidenceStore, context: dict[str, Any]) -> list[str]:
        problems = super().check(finding, evidence, context)
        records = evidence.all(finding.evidence_id)
        if not records:
            return problems
        if records[-1].tool != "check_label_for_event":
            return problems + ["evidence_id must come from check_label_for_event"]
        statuses = {r.data["status"] for r in records}
        if finding.how_listed == "label_not_found" and statuses != {"label_not_found"}:
            problems.append("a label was found; choose how the event appears on it")
        labelled = finding.how_listed in {"boxed_warning", "warning_or_precaution", "contraindication",
                                          "adverse_reactions_only"}
        if labelled and "listed" not in statuses:
            problems.append(f"no tool result shows the event on the label, so it cannot be {finding.how_listed}")
        if labelled and finding.match_type not in COVERS_EVENT:
            problems.append(f"match_type {finding.match_type} means the label does not cover this event: "
                            "use other_mention or not_mentioned for how_listed")
        if finding.how_listed in {"not_mentioned", "label_not_found"} and finding.match_type != "none":
            problems.append("nothing on the label matched, so match_type must be none")
        return problems

    def facts(self, finding: LabelFinding, evidence: EvidenceStore) -> dict[str, Any]:
        records = evidence.all(finding.evidence_id)
        best = next((r for r in records if r.data["status"] == "listed"), records[-1] if records else None)
        data = best.data if best else {}
        return {
            "evidence_id": finding.evidence_id,
            "tool_status": data.get("status"),
            "how_listed": finding.how_listed,
            "match_type": finding.match_type,
            "terms_matched": finding.terms_matched,
            "sections": sorted({m["section"] for m in data.get("matches", [])}),
            "label_date": data.get("effective_time"),
        }
