"""Offline checks of the evaluation set and scoring (no model, no network)."""

from pv_agents.agents.base import Case
from pv_agents.agents.graph import RunResult
from pv_agents.agents.trace import RunTrace
from pv_agents.agents.writer_agent import WriterDraft
from pv_agents.evaluate import CLASSES, load_cases, score, summarize
from pv_agents.schemas import Assessment


def test_reference_set_is_well_formed():
    cases = load_cases()
    assert len(cases) >= 25
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        assert c["expected"] in c["acceptable"] and set(c["acceptable"]) <= set(CLASSES), c["id"]
        assert c["expected_label"] in {"listed", "not_listed"}
        assert c["category"] in {"known", "confounded", "negative", "possible_new"}
        if c["category"] == "known":
            assert c["expected"] == "known_signal" and c["expected_label"] == "listed", c["id"]
    assert {c["category"] for c in cases} == {"known", "confounded", "negative", "possible_new"}


def result(classification: str, label: str = "not_listed", claim_text: str = "No papers found.") -> RunResult:
    draft = WriterDraft(classification=classification, rationale="r", limitations=[], recommended_next_step="x",
                        claims=[{"id": "c1", "text": claim_text, "evidence_ids": ["label-1"]},
                                {"id": "c2", "text": "ROR 3.0.", "evidence_ids": ["faers-a"]}])
    a = Assessment(drug="d", event="e", classification=classification, label_status=label, claims=draft.claims,
                   limitations=[], recommended_next_step="x")
    return RunResult(case=Case(drug="d", event="e"), assessment=a, draft=draft,
                     facts={"faers": {"confounding": "likely"}}, drafts=[{}, {}],
                     reviews=[{"verdict": "revise"}, {"verdict": "approve"}])


CASE = {"id": "C01", "category": "confounded", "drug": "atorvastatin", "event": "Fournier's gangrene",
        "expected": "no_signal", "acceptable": ["no_signal", "insufficient_evidence"], "expected_label": "not_listed"}


def test_score_marks_acceptable_answers_and_flags():
    row = score(CASE, "critic", result("insufficient_evidence"), RunTrace("d", "e"), None)
    assert row["correct"] and not row["exact"] and row["label_correct"]
    assert row["citation_flags"] == 1  # "papers" claim cites the label
    assert row["revisions"] == 1 and row["critic_verdicts"] == ["revise", "approve"]
    assert row["confounding"] == "likely"

    wrong = score(CASE, "single", result("possible_new_signal"), RunTrace("d", "e"), None)
    assert not wrong["correct"]

    failed = score(CASE, "multi", None, RunTrace("d", "e"), "BudgetExceeded: over")
    assert failed["classification"] is None and not failed["correct"] and failed["errors"]["run"]


def test_summary_compares_systems():
    rows = [score(CASE, "single", result("possible_new_signal"), RunTrace("d", "e"), None),
            score(CASE, "multi", result("no_signal"), RunTrace("d", "e"), None),
            score(CASE, "critic", result("no_signal"), RunTrace("d", "e"), None)]
    md = summarize(rows)
    assert "| Measure | Single agent | Multi-agent | Multi-agent + critic |" in md
    assert "| Classification correct | 0% (0/1) | 100% (1/1) | 100% (1/1) |" in md
    assert "| C01 | Single agent | atorvastatin + Fournier's gangrene | no_signal | possible_new_signal |" in md
