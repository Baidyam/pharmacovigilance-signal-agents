"""Critic: checks the writer's draft against the evidence before anyone reads it.

Code already guarantees that every cited ID exists. The critic checks what
code cannot: does the cited evidence actually say what the claim says, are
numbers copied correctly, is the classification justified, are conflicting
sources explained, and is the wording free of causal claims.

Cheap code flags (``auto_flags``) point the critic at likely problems, such as
a claim about papers that cites no paper. The critic decides whether each
flag is a real problem.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from pv_agents.agents.base import Agent, Case, EvidenceStore
from pv_agents.agents.writer_agent import WriterDraft


class Issue(BaseModel):
    claim_id: str | None = Field(description="The claim with the problem; null for the classification or rationale")
    kind: Literal["wrong_citation", "number_mismatch", "unsupported_claim", "unsupported_classification",
                  "conflict_not_explained", "causal_language", "missing_evidence", "other"]
    problem: str = Field(max_length=300)
    fix: str = Field(max_length=300, description="What the writer should change")


class CriticReview(BaseModel):
    verdict: Literal["approve", "revise"]
    issues: list[Issue] = Field(default=[], max_length=8,
                                description="Problems the writer must fix; empty when approving")
    summary: str = Field(max_length=400, description="One or two sentences on the draft's quality")


INSTRUCTIONS = """
You are the Critic in a pharmacovigilance signal assessment team. The Report
Writer drafted an assessment from four specialists' evidence. Check it before
a human safety reviewer sees it.

For every claim, compare it with the evidence it cites (evidence_summaries):
- wrong_citation: the cited evidence is about something else (a claim about
  papers that cites the label, a claim about one trial citing another).
- number_mismatch: a number differs from facts or the evidence summary.
- unsupported_claim: the evidence does not say this.
- causal_language: says or implies the drug causes the event.

For the draft as a whole:
- unsupported_classification: the classification does not follow from the
  evidence and the rules (known_signal needs the event on the label;
  possible_new_signal needs it off the label; confounding that explains the
  FAERS result removes FAERS support).
- conflict_not_explained: sources disagree (strong FAERS signal but no trial
  difference) and the rationale does not say why.
- missing_evidence: an important finding from the specialists is left out.

auto_flags are hints from simple code checks. Confirm or dismiss each.

Approve only if there is nothing a careful reviewer would need changed. Minor
style points are not issues. Every issue needs a concrete fix.
"""

# Words that suggest which source a claim is about, and the evidence prefix it should cite
_SOURCE_HINTS = {
    "pmid-": re.compile(r"\b(case reports?|papers?|literature|pubmed|published|reviews?|studies|study)\b", re.I),
    "nct-": re.compile(r"\b(trials?|placebo|randomi[sz]ed|nct\d+)\b", re.I),
    "label-": re.compile(r"\b(label|labell?ed|labell?ing|warnings and precautions|prescribing information)\b", re.I),
    "faers-": re.compile(r"\b(faers|ror|prr|disproportional\w*|reports? in faers)\b", re.I),
}
_CAUSAL = re.compile(r"\b(causes|caused by|causing|leads to|induces|is responsible for)\b", re.I)
_NEGATED = re.compile(r"\b(not|no|cannot|does not|do not|nor)\b[^.]{0,40}$", re.I)


def auto_flags(draft: WriterDraft) -> list[str]:
    """Simple keyword checks. They can be wrong; the critic judges them."""
    flags = []
    for claim in draft.claims:
        prefixes = {e.split("-")[0] + "-" for e in claim.evidence_ids}
        for prefix, pattern in _SOURCE_HINTS.items():
            if pattern.search(claim.text) and prefix not in prefixes:
                flags.append(f"{claim.id}: mentions {pattern.search(claim.text).group(0)!r} "  # type: ignore[union-attr]
                             f"but cites no {prefix} evidence")
    for where, text in [("rationale", draft.rationale)] + [(c.id, c.text) for c in draft.claims]:
        for m in _CAUSAL.finditer(text):
            if not _NEGATED.search(text[: m.start()]):
                flags.append(f"{where}: possible causal wording {m.group(0)!r}")
    return flags


def evidence_summaries(draft: WriterDraft, evidence: EvidenceStore) -> dict[str, Any]:
    """What each cited ID holds, in brief, so the critic can compare claim and source."""
    out: dict[str, Any] = {}
    for eid in sorted({e for c in draft.claims for e in c.evidence_ids}):
        record = evidence.latest(eid)
        if record is None:
            continue
        item: dict[str, Any] = {"tool": record.tool, "summary": record.summary}
        if eid.startswith("pmid-") and isinstance(record.data, dict):
            item = {"tool": record.tool, "title": record.data.get("title"), "year": record.data.get("year"),
                    "types": record.data.get("publication_types"),
                    "abstract": (record.data.get("abstract") or "")[:600]}
        elif eid.startswith("nct-") and isinstance(record.data, dict) and record.tool == "get_trial_adverse_events":
            item["matches"] = [{"term": m["term"], "arms": [(a["arm"], a["affected"], a["at_risk"]) for a in m["arms"]]}
                               for m in record.data.get("matches", [])]
        out[eid] = item
    return out


class CriticAgent(Agent[CriticReview]):
    name = "critic"
    role = "critic"
    tools = ()
    output = CriticReview
    instructions = INSTRUCTIONS
    max_turns = 3

    def task(self, case: Case, context: dict[str, Any]) -> str:
        draft: WriterDraft = context["draft"]
        brief = {
            "drug": case.ingredient, "event": case.event,
            "draft": draft.model_dump(),
            "auto_flags": auto_flags(draft),
            "evidence_summaries": evidence_summaries(draft, context["evidence"]),
            "facts": context["facts"], "findings": context["findings"], "errors": context["errors"],
        }
        return "Review this draft:\n" + json.dumps(brief, indent=1, default=str)

    def check(self, finding: CriticReview, evidence: EvidenceStore, context: dict[str, Any]) -> list[str]:
        problems = []
        if finding.verdict == "revise" and not finding.issues:
            problems.append("a revise verdict needs at least one issue")
        if finding.verdict == "approve" and finding.issues:
            problems.append("an approve verdict must have no issues; use revise, or drop minor points")
        claim_ids = {c.id for c in context["draft"].claims}
        for issue in finding.issues:
            if issue.claim_id is not None and issue.claim_id not in claim_ids:
                problems.append(f"issue refers to claim {issue.claim_id!r}, which is not in the draft")
        return problems
