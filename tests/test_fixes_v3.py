"""Offline tests of the fixes made after the version 2 error analysis (no model, no network)."""

import json

from pv_agents.agents.base import Case, Evidence, EvidenceStore
from pv_agents.agents.critic_agent import auto_flags
from pv_agents.agents.faers_agent import FaersAgent, FaersFinding
from pv_agents.agents.label_agent import LabelAgent, LabelFinding
from pv_agents.agents.writer_agent import WriterAgent, WriterDraft
from pv_agents.evalkit import metrics as M
from pv_agents.evaluate import load_sets
from pv_agents.tools.faers import _event_group


def store(*items: tuple[str, str, dict]) -> EvidenceStore:
    s = EvidenceStore()
    for eid, tool, data in items:
        s.items.setdefault(eid, []).append(Evidence(eid, tool, "summary", "source", None, data))
    return s


# --- Fix 1: label match types ----------------------------------------------------------------


LISTED = ("label-1", "check_label_for_event", {"status": "listed", "matches": [{"section": "warnings", "term": "x"}]})


def label(how_listed: str, match_type: str) -> LabelFinding:
    return LabelFinding(evidence_id="label-1", how_listed=how_listed, match_type=match_type, interpretation="i")


def test_a_different_event_on_the_label_does_not_count_as_listed():
    agent = LabelAgent()
    problems = agent.check(label("warning_or_precaution", "different_event"), store(LISTED), {})
    assert any("does not cover this event" in p for p in problems)
    assert agent.check(label("warning_or_precaution", "broader_term_includes_event"), store(LISTED), {}) == []
    assert agent.check(label("other_mention", "different_event"), store(LISTED), {}) == []


# --- Fix 2: a labelled event is a known signal --------------------------------------------------


def draft(classification: str) -> WriterDraft:
    return WriterDraft(classification=classification, rationale="r", limitations=[], recommended_next_step="x",
                       claims=[{"id": "c1", "text": "t", "evidence_ids": ["label-1"]},
                               {"id": "c2", "text": "t", "evidence_ids": ["label-1"]}])


def test_labelled_event_is_known_whatever_faers_shows():
    facts = {"label": {"how_listed": "adverse_reactions_only"},
             "faers": {"main": {"reports": 0, "meets_screening_rule": False}},
             "literature": {"overall": "little_or_none"}}
    ctx = {"facts": facts, "known_ids": {"label-1"}}
    for c in ("no_signal", "insufficient_evidence", "possible_new_signal"):
        assert any("so it is a known_signal" in p for p in WriterAgent().check(draft(c), EvidenceStore(), ctx)), c
    # Zero FAERS reports and no literature no longer block known_signal for a labelled event
    assert WriterAgent().check(draft("known_signal"), EvidenceStore(), ctx) == []


# --- Fix 3: confounding needs enough reports left --------------------------------------------------


def faers(eid: str, a: int, excluded=(), also=()) -> tuple[str, str, dict]:
    return (eid, "faers_disproportionality",
            {"counts": {"substance": "etodolac", "excluded_drugs": list(excluded), "also_terms": list(also),
                        "event_term": "ACUTE KIDNEY INJURY", "table": {"a": a}, "drug_reports": 1000},
             "stats": {"meets_evans_criteria": True, "prr": 3.0, "ror": 3.3, "ror_ci95": [2.8, 3.9]}})


def finding(**kw) -> FaersFinding:
    return FaersFinding(**{"main_evidence_id": "faers-main", "confounding": "likely", "suspected_confounders": ["omeprazole"],
                           "confounding_evidence_ids": ["faers-excl"], "confounding_by_indication": "not_applicable",
                           "interpretation": "i"} | kw)


def test_confounding_is_not_likely_when_too_few_reports_remain():
    ev = store(faers("faers-main", 141), faers("faers-excl", 12, excluded=["omeprazole"]))
    problems = FaersAgent().check(finding(), ev, {"case": Case(drug="d", event="e")})
    assert any("too few to call confounding likely" in p for p in problems)
    ev = store(faers("faers-main", 141), faers("faers-excl", 60, excluded=["omeprazole"]))
    assert not any("too few" in p for p in FaersAgent().check(finding(), ev, {"case": Case(drug="d", event="e")}))


# --- Fix 4: FAERS counts a group of equivalent terms ------------------------------------------------


def test_event_group_counts_equivalent_terms_together():
    extra, clause = _event_group("ACUTE MYOCARDIAL INFARCTION", ["myocardial infarction", "ACUTE MYOCARDIAL INFARCTION"])
    assert extra == ["MYOCARDIAL INFARCTION"]
    assert clause.startswith("(") and " OR " in clause and "MYOCARDIAL INFARCTION" in clause
    assert _event_group("RHABDOMYOLYSIS", []) == ([], 'patient.reaction.reactionmeddrapt.exact:"RHABDOMYOLYSIS"')


def test_faers_main_result_must_use_the_term_group():
    case = Case(drug="d", event="e", faers_terms=["MYOCARDIAL INFARCTION"])
    no_group = store(faers("faers-main", 141))
    f = finding(confounding="unlikely", suspected_confounders=[])
    assert any("also_terms" in p for p in FaersAgent().check(f, no_group, {"case": case}))
    with_group = store(faers("faers-main", 141, also=["MYOCARDIAL INFARCTION"]), faers("faers-excl", 120, ["x"]))
    assert not any("also_terms" in p for p in FaersAgent().check(f, with_group, {"case": case}))


# --- Fixes 6 and 7: needs review, and citable searches ----------------------------------------------


def test_triage_counts_needs_review_as_flagged():
    rows = [{"expected": "known_signal", "classification": "insufficient_evidence"},
            {"expected": "known_signal", "classification": "no_signal"},
            {"expected": "no_signal", "classification": "no_signal"},
            {"expected": "no_signal", "classification": "insufficient_evidence"}]
    t = M.triage(rows)
    assert t["sensitivity"]["k"] == 1 and t["specificity"]["k"] == 1 and t["review_rate"]["k"] == 2


def test_a_search_id_covers_a_no_papers_claim():
    d = WriterDraft(classification="no_signal", rationale="r", limitations=[], recommended_next_step="x",
                    claims=[{"id": "c1", "text": "PubMed returned no papers.", "evidence_ids": ["pubmed-search-x-y"]},
                            {"id": "c2", "text": "No trials were found.", "evidence_ids": ["trials-search-x"]}])
    assert not [f for f in auto_flags(d) if "cites no" in f]


# --- Fix 8: a fresh test set ---------------------------------------------------------------------------


def test_fresh_test_set_shares_no_drug_with_earlier_sets():
    cases = load_sets("dev,heldout,test")
    test = [c for c in cases if c["set"] == "test"]
    earlier = {c["drug"].lower() for c in cases if c["set"] != "test"} | {"dapagliflozin", "levothyroxine"}
    assert len(test) >= 40 and all(c["id"].startswith("T") for c in test)
    assert not earlier & {c["drug"] for c in test}
    assert {c["category"] for c in test} == {"positive_control", "negative_control"}
    data = json.loads(open("evals/test.json", encoding="utf-8").read())
    assert data["set"] == "test" and "seed 7" in data["description"]
