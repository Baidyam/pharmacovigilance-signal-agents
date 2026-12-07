"""Offline tests of the Streamlit app: data helpers, and every page that needs no model."""

import json
from pathlib import Path

import pytest

from pv_agents.ui import data as D

APP = Path(__file__).resolve().parents[1] / "src" / "pv_agents" / "ui" / "app.py"

RECORD = {
    "case": {"drug": "Farxiga", "event": "Fournier's gangrene", "synonyms": [], "ingredient": "dapagliflozin",
             "brand": None, "event_term": "FOURNIER^S GANGRENE"},
    "stop_reason": None,
    "assessment": {"drug": "dapagliflozin", "event": "Fournier's gangrene", "classification": "known_signal",
                   "label_status": "listed",
                   "claims": [{"id": "c1", "text": "The label warns of it.", "evidence_ids": ["label-1"]}],
                   "limitations": ["FAERS is spontaneous reporting."], "recommended_next_step": "Routine monitoring."},
    "rationale": "On the label.",
    "facts": {"faers": {"main": {"evidence_id": "faers-1", "reports": 120, "ror": 30.5, "ror_ci95": [25.0, 37.2],
                                 "meets_screening_rule": True},
                        "adjusted": [{"evidence_id": "faers-2", "excluded_drugs": ["metformin"], "reports": 60,
                                      "ror": 28.0, "ror_ci95": [20.0, 39.0], "meets_screening_rule": True}],
                        "top_co_reported": [["metformin", 0.4]], "confounding": "unlikely",
                        "suspected_confounders": [], "confounding_by_indication": "not_applicable",
                        "comparators": []},
              "label": {"evidence_id": "label-1", "how_listed": "warning_or_precaution", "match_type": "exact",
                        "terms_matched": ["Fournier's gangrene"], "sections": ["warnings"], "label_date": "20260101"}},
    "errors": {}, "notes": [], "system": "multi_agent", "drafts": [{}], "reviews": [],
    "evidence_ids": ["faers-1", "faers-2", "label-1"],
    "evidence": {"label-1": {"tool": "check_label_for_event", "summary": "Listed in warnings.", "source": "openFDA",
                             "data_as_of": None, "title": "", "url": ""}},
    "totals": {"seconds": 18.2, "llm_calls": 12, "tool_calls": 14, "input_tokens": 1000, "output_tokens": 200,
               "cost_usd": 0.011, "models": ["anthropic/claude-haiku-5.5"],
               "per_agent": {"faers": {"llm_calls": 3, "tool_calls": 5, "cost_usd": 0.004},
                             "writer": {"llm_calls": 2, "tool_calls": 0, "cost_usd": 0.005}}},
}
EVENTS = [
    {"kind": "step", "agent": "graph", "message": "normalised", "t": 0.1},
    {"kind": "tool", "agent": "faers", "tool": "faers_disproportionality", "status": "ok", "summary": "120 reports",
     "from_cache": True, "evidence_ids": ["faers-1"], "t": 1.0},
    {"kind": "llm", "agent": "faers", "cost_usd": 0.001, "tool_calls": ["faers_disproportionality"], "t": 0.5},
]


@pytest.fixture
def runs_dir(tmp_path, monkeypatch):
    path = tmp_path / "20261207-120000-farxiga-fournier-s-gangrene.json"
    path.write_text(json.dumps(RECORD), encoding="utf-8")
    path.with_suffix(".jsonl").write_text("\n".join(json.dumps(e) for e in [{"kind": "run"}, *EVENTS]),
                                          encoding="utf-8")
    path.with_suffix(".md").write_text("# Signal assessment", encoding="utf-8")
    monkeypatch.setattr(D, "RUNS_DIR", tmp_path)
    return tmp_path


def test_saved_runs_load_with_trace_and_report(runs_dir):
    [path] = D.list_runs()
    assert D.run_label(path).startswith("dapagliflozin + Fournier's gangrene: Known Signal (2026-12-07")
    record, events, report = D.load_run(path)
    assert record["assessment"]["classification"] == "known_signal"
    assert [e["kind"] for e in events] == ["step", "tool", "llm"] and report == "# Signal assessment"


def test_tables_for_the_app():
    rows = D.faers_rows(RECORD["facts"])
    assert [r["analysis"] for r in rows] == ["All reports", "Without metformin"] and rows[0]["ROR"] == 30.5
    assert D.agent_rows(RECORD["totals"])[0]["agent"] == "writer"
    trace = D.trace_rows(EVENTS)
    assert trace[1]["action"] == "faers_disproportionality" and "asked for" in trace[2]["detail"]
    assert D.event_line(EVENTS[1]).startswith("✓ **faers** used `faers_disproportionality` (cached)")
    assert D.event_line(EVENTS[2]) is None
    assert D.classification_badge("insufficient_evidence")[0] == "NEEDS HUMAN REVIEW"
    assert D.classification_badge(None)[1] == "gray"


def test_evaluation_table_covers_every_version():
    rows = D.eval_table()
    assert {r["version"] for r in rows} >= {"Version 2", "Version 3 (validation)", "Version 3 (fresh test)"}
    test_multi = next(r for r in rows if r["version"] == "Version 3 (fresh test)" and r["system"] == "Multi-agent")
    assert test_multi["correct"].startswith("93%") and test_multi["sensitivity"].startswith("90%")


@pytest.mark.parametrize("page", ["Saved runs", "Evaluation results", "How it works", "Assess a pair"])
def test_every_page_renders_without_error(runs_dir, page):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception, at.exception
    if page == "Saved runs":
        # The verdict card is HTML (st.html)
        assert any("KNOWN SIGNAL" in h.proto.body for h in at.get("html"))
