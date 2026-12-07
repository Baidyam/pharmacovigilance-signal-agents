"""Offline tests of the evaluation kit: metrics, code checks, case sets and the report (no model, no network)."""

import csv
import json

import pytest

from pv_agents.evalkit import artifact, checks, metrics as M
from pv_agents.evalkit.judge import HUMAN_FILE, _claims_prompt
from pv_agents.evalkit.report import build
from pv_agents.evaluate import CLASSES, load_sets


def row(case, expected, answered, system="multi", rep=0, set_name="dev", acceptable=None, **kw):
    acceptable = acceptable or ([expected] if expected != "no_signal" else ["no_signal", "insufficient_evidence"])
    return {"case": case, "set": set_name, "rep": rep, "system": system, "expected": expected,
            "acceptable": acceptable, "classification": answered, "correct": answered in acceptable,
            "exact": answered == expected, "category": "known" if expected == "known_signal" else "negative",
            "label_correct": None, "drug": "d", "event": "e", "errors": {}, "cost_usd": 0.01, "seconds": 10,
            "llm_calls": 5, "tool_calls": 6, "models": ["m"], "variant_of": None, **kw}


# --- Metrics -----------------------------------------------------------------------------------


def test_wilson_interval_matches_the_textbook_value():
    lo, hi = M.wilson(17, 20)
    assert lo == pytest.approx(0.640, abs=0.002) and hi == pytest.approx(0.948, abs=0.002)
    assert M.wilson(0, 10)[0] == 0.0 and M.wilson(10, 10)[1] == 1.0


def test_binary_signal_metrics_and_failed_runs():
    rows = [row("a", "known_signal", "known_signal"), row("b", "known_signal", "no_signal"),
            row("c", "no_signal", "no_signal"), row("d", "no_signal", "possible_new_signal"),
            row("e", "no_signal", "insufficient_evidence"), row("f", "known_signal", None)]
    b = M.binary(rows)
    assert (b["tp"], b["fn"], b["tn"], b["fp"], b["failed"]) == (1, 1, 2, 1, 1)
    assert b["sensitivity"]["value"] == 0.5 and b["specificity"]["value"] == pytest.approx(2 / 3)
    assert b["coverage"]["k"] == 5 and M.accuracy(rows)["k"] == 3  # the failed run counts as wrong


def test_per_class_and_confusion():
    rows = [row("a", "known_signal", "known_signal"), row("b", "known_signal", "no_signal"),
            row("c", "no_signal", "no_signal")]
    pc = M.per_class(rows)
    assert pc["known_signal"]["recall"] == 0.5 and pc["no_signal"]["precision"] == 0.5
    assert M.confusion(rows)[("known_signal", "no_signal")] == 1


def test_mcnemar_exact():
    t = M.mcnemar([(True, False)] * 6 + [(True, True)] * 10)
    assert (t["a_only"], t["b_only"]) == (6, 0) and t["p"] == pytest.approx(0.03125)
    assert M.mcnemar([(True, True)])["p"] == 1.0


def test_cohen_kappa():
    assert M.cohen_kappa(list("aabb"), list("aabb")) == 1.0
    # 20 items, 15 agree; each rater says 'a' half the time: expected 0.5, kappa 0.5
    a = ["a"] * 10 + ["b"] * 10
    b = ["a"] * 8 + ["b"] * 2 + ["a"] * 2 + ["b"] * 8
    assert M.cohen_kappa(a, b) == pytest.approx(0.6)


def test_consistency_across_repeats():
    rows = [row("a", "known_signal", "known_signal", rep=k) for k in range(3)]
    rows += [row("b", "no_signal", c, rep=k) for k, c in enumerate(["no_signal", "possible_new_signal", "no_signal"])]
    c = M.consistency(rows)
    assert c["groups"] == 2 and c["unanimous"]["k"] == 1 and c["signal_flips"]["k"] == 1
    assert c["majority_correct"]["k"] == 2 and c["split_cases"] == ["b/multi"]


# --- Code checks -------------------------------------------------------------------------------


def art(claims, evidence, tool_log=(), label_status="not_listed", **kw):
    return {"case": "K01", "system": "multi", "rep": 0, "set": "dev", "classification": "known_signal",
            "label_status": label_status, "claims": claims, "evidence": evidence, "facts": {},
            "given": {"drug": "Farxiga", "event": "Fournier's gangrene", "synonyms": ["necrotizing fasciitis"]},
            "normalized": {"ingredient": "dapagliflozin", "event_term": "FOURNIER'S GANGRENE"},
            "tool_log": list(tool_log), "literature_papers": [], **kw}


FAERS_EV = {"faers-x": {"tool": "faers_disproportionality", "summary": "ROR 3.21 (95% CI 2.07 to 4.93)",
                        "data": json.dumps({"counts": {"table": {"a": 1234}}, "stats": {"ror": 3.2134},
                                            "co": [{"name": "metformin", "share": 0.452}]})}}


def test_numbers_in_claims_must_match_the_cited_evidence():
    good = {"id": "c1", "text": "1,234 reports, ROR 3.2 (95% CI 2.1 to 4.9); metformin on 45% of reports.",
            "evidence_ids": ["faers-x"]}
    bad = {"id": "c2", "text": "ROR 7.5 with 1,500 reports.", "evidence_ids": ["faers-x"]}
    wrong_source = {"id": "c3", "text": "ROR 3.2.", "evidence_ids": ["label-y"]}
    r = checks.numeric_check(art([good, bad, wrong_source], FAERS_EV))
    assert r["claims_with_numbers"] == 3 and r["claims_with_unsupported"] == 2
    assert {d["claim_id"]: d["unsupported"] for d in r["details"]} == {"c2": ["7.5", "1,500"], "c3": ["3.2"]}


def test_process_checks():
    log = [{"tool": "faers_disproportionality", "substance": "DAPAGLIFLOZIN", "excluded": [], "meets_rule": True},
           {"tool": "faers_disproportionality", "substance": "sitagliptin", "excluded": [], "meets_rule": False},
           {"tool": "faers_co_reported_drugs"},
           {"tool": "check_label_for_event", "status": "listed", "matched": ["necrotising fasciitis"]},
           {"tool": "search_literature"}]
    p = checks.process_checks(art([], {}, log, label_status="listed"))
    assert p["confounding_checked_when_rule_met"] and p["active_comparator_run"]
    assert p["label_match_on_given_terms"]  # British spelling of a given synonym
    assert not p["all_four_sources"]  # no trial search
    broad = log[:3] + [{"tool": "check_label_for_event", "status": "listed", "matched": ["myalgia"]}]
    assert checks.process_checks(art([], {}, broad, label_status="listed"))["label_match_on_given_terms"] is False


def test_judge_prompt_shows_cited_evidence_once():
    claims = [{"id": "c1", "text": "ROR 3.2.", "evidence_ids": ["faers-x"]},
              {"id": "c2", "text": "1,234 reports.", "evidence_ids": ["faers-x"]}]
    prompt = _claims_prompt(art(claims, FAERS_EV))
    assert prompt.count("[faers-x] from faers_disproportionality") == 1 and "c2: 1,234 reports." in prompt


# --- Case sets ---------------------------------------------------------------------------------


def test_case_sets_are_well_formed():
    cases = load_sets("dev,heldout,robustness")
    assert len({c["id"] for c in cases}) == len(cases)
    by_set = {s: [c for c in cases if c["set"] == s] for s in ("dev", "heldout", "robustness")}
    assert len(by_set["dev"]) == 28 and len(by_set["heldout"]) >= 40 and len(by_set["robustness"]) >= 8
    for c in cases:
        assert c["expected"] in c["acceptable"] and set(c["acceptable"]) <= set(CLASSES), c["id"]
    held = by_set["heldout"]
    assert {c["category"] for c in held} == {"positive_control", "negative_control"}
    dev_drugs = {c["drug"].lower() for c in by_set["dev"]} | {"dapagliflozin", "levothyroxine"}
    assert not dev_drugs & {c["drug"] for c in held}, "held-out must not reuse development drugs"
    dev_ids = {c["id"] for c in by_set["dev"]}
    assert all(c["variant_of"] in dev_ids for c in by_set["robustness"])


# --- Report ------------------------------------------------------------------------------------


def test_report_from_a_results_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_JUDGE", "judge/a")
    rows = []
    for s in ("single", "multi"):
        rows += [row("K01", "known_signal", "known_signal", s), row("N01", "no_signal", "possible_new_signal" if s == "single" else "no_signal", s),
                 row("H01", "known_signal", "known_signal", s, set_name="heldout",
                     acceptable=["known_signal", "possible_new_signal"])]
    rows += [row("H01", "known_signal", "no_signal", "multi", rep=1, set_name="heldout",
                 acceptable=["known_signal", "possible_new_signal"])]
    rows += [row("R01", "known_signal", "known_signal", "multi", set_name="robustness", variant_of="K01")]
    (tmp_path / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    claims = [{"id": "c1", "text": "ROR 3.2.", "evidence_ids": ["faers-x"]}]
    for s in ("single", "multi"):
        artifact.save(tmp_path, art(claims, FAERS_EV, system=s) | {"system": s})
    judgments = [{"kind": "claims", "case": "K01", "system": s, "rep": 0, "judge": j, "cost_usd": 0.001,
                  "verdicts": [{"claim_id": "c1", "verdict": "supported", "reason": "ok"}]}
                 for s in ("single", "multi") for j in ("judge/a", "judge/b")]
    (tmp_path / "judgments.jsonl").write_text("".join(json.dumps(j) + "\n" for j in judgments), encoding="utf-8")
    with (tmp_path / HUMAN_FILE).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "case", "system", "claim_id", "claim", "cited_evidence", "your_verdict", "comment"])
        w.writerow([1, "K01", "multi", "c1", "ROR 3.2.", "...", "supported", ""])

    md, data = build(tmp_path)
    for heading in ("## 1. Correctness", "## 2. Are the differences real?", "## 3. Stability", "## 4. Robustness",
                    "## 5. Faithfulness", "## 8. Can the judge be trusted?", "## 9. Cost"):
        assert heading in md
    assert data["correctness"]["dev"]["multi"]["accuracy"]["k"] == 2
    assert data["correctness"]["dev"]["single"]["specificity"]["value"] == 0.0
    assert data["stability"]["heldout:multi"]["signal_flips"]["k"] == 1
    assert data["robustness"]["same_answer"]["k"] == 1
    assert data["judge"]["multi"]["supported"] == 1 and data["numeric"]["multi"]["unsupported"] == 0
    assert data["judge_vs_human"]["claims"] == 1 and "judge/b" in data["judge_agreement"]
