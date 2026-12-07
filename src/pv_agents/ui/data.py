"""Data helpers for the Streamlit app: run an assessment, load saved runs and evaluation results.

Plain Python with no Streamlit import, so it can be tested offline.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pv_agents import config
from pv_agents.evalkit import metrics as M

RUNS_DIR = config.PROJECT_ROOT / "runs"
RESULTS_DIR = config.PROJECT_ROOT / "evals" / "results"

SYSTEMS = {
    "multi": "Multi-agent (recommended)",
    "critic": "Multi-agent + critic review",
    "single": "Single agent (baseline)",
}

# What each classification means for the reviewer, and the colour Streamlit shows it in
CLASSES = {
    "known_signal": ("KNOWN SIGNAL", "red", "The event is on the label: a recognised risk of this drug."),
    "possible_new_signal": ("POSSIBLE NEW SIGNAL", "orange",
                            "Not on the label, but the data point to a possible association. Investigate."),
    "no_signal": ("NO SIGNAL", "green", "Not on the label, and the evidence does not suggest an association."),
    "insufficient_evidence": ("NEEDS HUMAN REVIEW", "blue",
                              "The evidence is too thin or mixed to decide. A safety reviewer should look at it."),
}

EXAMPLES = [
    {"name": "Farxiga + Fournier's gangrene (known signal)", "drug": "Farxiga", "event": "Fournier's gangrene",
     "synonyms": "necrotizing fasciitis"},
    {"name": "Atorvastatin + rhabdomyolysis (known signal)", "drug": "atorvastatin", "event": "rhabdomyolysis",
     "synonyms": ""},
    {"name": "Levothyroxine + Stevens-Johnson syndrome (negative control)", "drug": "levothyroxine",
     "event": "Stevens-Johnson syndrome", "synonyms": ""},
    {"name": "Your own question", "drug": "", "event": "", "synonyms": ""},
]


def classification_badge(classification: str | None) -> tuple[str, str, str]:
    if classification is None:
        return ("NO ANSWER", "gray", "The run stopped before the report writer gave an answer.")
    return CLASSES.get(classification, (classification.replace("_", " ").upper(), "gray", ""))


# --- Running one assessment ----------------------------------------------------------------


async def run_assessment(case: Any, trace: Any, system: str) -> Any:
    """Run one drug-event pair with the chosen system; the trace records every step as it happens."""
    from pv_agents.agents.base import AgentContext
    from pv_agents.agents.graph import assess
    from pv_agents.agents.single_agent import assess_single
    from pv_agents.agents.toolbox import Toolbox
    from pv_agents.llm import model_factory

    toolbox = Toolbox()
    async with toolbox:
        ctx = AgentContext(toolbox=toolbox, trace=trace, model_for=model_factory(None))
        if system == "single":
            return await assess_single(case, ctx)
        return await assess(case, ctx, use_critic=system == "critic")


def event_line(e: dict[str, Any]) -> str | None:
    """One readable progress line for a trace event (None for events not worth showing)."""
    agent = e.get("agent", "")
    if e["kind"] == "step":
        return f"**{agent}**: {e['message']}"
    if e["kind"] == "tool":
        mark = {"ok": "✓", "partial": "◐", "empty": "○", "error": "✗"}.get(e.get("status"), "·")
        cached = " (cached)" if e.get("from_cache") else ""
        return f"{mark} **{agent}** used `{e['tool']}`{cached}: {(e.get('summary') or '')[:140]}"
    return None


# --- Saved runs ---------------------------------------------------------------------------------


def list_runs(folder: Path | None = None) -> list[Path]:
    """Saved run records (.json), newest first."""
    folder = folder or RUNS_DIR
    if not folder.exists():
        return []
    return sorted(folder.glob("*.json"), reverse=True)


def run_label(path: Path) -> str:
    stamp, _, _ = path.stem.partition("-")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        case = record["case"]
        cls = (record.get("assessment") or {}).get("classification")
        badge = classification_badge(cls)[0].title()
        when = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
        return f"{case.get('ingredient') or case['drug']} + {case['event']}: {badge} ({when}, {record.get('system', '')})"
    except (OSError, ValueError, KeyError):
        return path.name


def load_run(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """The run record, its trace events and its Markdown report (empty when a file is missing)."""
    record = json.loads(path.read_text(encoding="utf-8"))
    trace_path, md_path = path.with_suffix(".jsonl"), path.with_suffix(".md")
    events = []
    if trace_path.exists():
        lines = [json.loads(x) for x in trace_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        events = [e for e in lines if e.get("kind") in ("step", "tool", "llm")]
    report = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
    return record, events, report


def trace_rows(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The trace as table rows: what each agent did, when, and what it cost."""
    rows = []
    for e in events:
        if e["kind"] == "tool":
            what, detail = e["tool"], (e.get("summary") or "")[:160]
        elif e["kind"] == "llm":
            what = "model call"
            detail = ("asked for " + ", ".join(e["tool_calls"])) if e.get("tool_calls") else "answered"
        else:
            what, detail = "step", e.get("message", "")
        rows.append({"time (s)": e.get("t"), "agent": e.get("agent", ""), "action": what,
                     "status": e.get("status", ""), "detail": detail, "cost ($)": round(e.get("cost_usd", 0.0), 5)})
    return rows


def agent_rows(totals: dict[str, Any] | None) -> list[dict[str, Any]]:
    per = (totals or {}).get("per_agent", {})
    return [{"agent": a, "model calls": int(v["llm_calls"]), "tool calls": int(v["tool_calls"]),
             "cost ($)": round(v["cost_usd"], 4)} for a, v in sorted(per.items(), key=lambda x: -x[1]["cost_usd"])]


def _without(drugs: list[str]) -> str:
    if len(drugs) <= 2:
        return "Without " + ", ".join(drugs)
    return f"Without {len(drugs)} drugs: {drugs[0]}, {drugs[1]}, ..."


def faers_rows(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """FAERS results as rows: the main query, each exclusion, each active comparator."""
    f = facts.get("faers")
    if not f:
        return []

    def row(name: str, x: dict[str, Any]) -> dict[str, Any]:
        ci = x.get("ror_ci95")
        return {"analysis": name, "reports": x.get("reports"),
                "ROR": None if x.get("ror") is None else round(x["ror"], 2),
                "95% CI": f"{ci[0]:.2f} to {ci[1]:.2f}" if ci else "n/a",
                "screening rule met": "yes" if x.get("meets_screening_rule") else "no",
                "evidence": x.get("evidence_id", "")}

    rows = [row("All reports", f["main"])]
    rows += [row(_without(a["excluded_drugs"]), a) for a in f.get("adjusted", [])]
    rows += [row(f"Comparator: {c['drug']}", c) for c in f.get("comparators", [])]
    return rows


# --- Evaluation results -------------------------------------------------------------------------


# The runs the README reports, in order
EVAL_RUNS = [
    ("Version 1 (dev set)", "20261204-173622", ("dev",)),
    ("Version 2", "20261207-eval-v2", ("dev", "heldout")),
    ("Version 3 (validation)", "20261207-fix-v3-validation", ("dev", "heldout")),
    ("Version 3 (fresh test)", "20261207-fix-v3-test", ("test",)),
]
SET_LABELS = {"dev": "Development (28)", "heldout": "Held-out (42)", "test": "Fresh test (42)"}
SYSTEM_LABELS = {"single": "Single agent", "multi": "Multi-agent", "critic": "Multi-agent + critic"}


def _pct(r: dict[str, Any]) -> str:
    return f"{r['value']:.0%} ({r['k']}/{r['n']})" if r["n"] else "n/a"


def eval_table(results_dir: Path = RESULTS_DIR) -> list[dict[str, Any]]:
    """One row per version, case set and system, computed from each run's results.jsonl."""
    rows = []
    for version, folder, sets in EVAL_RUNS:
        path = results_dir / folder / "results.jsonl"
        if not path.exists():
            continue
        results = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        for set_name in sets:
            for system in ("single", "multi", "critic"):
                rs = [r for r in results if r.get("set", "dev") == set_name and r["system"] == system
                      and r.get("rep", 0) == 0]
                if not rs:
                    continue
                b, t = M.binary(rs), M.triage(rs)
                costs = [r["cost_usd"] for r in rs if r.get("cost_usd")]
                rows.append({
                    "version": version, "case set": SET_LABELS.get(set_name, set_name),
                    "system": SYSTEM_LABELS.get(system, system),
                    "correct": _pct(M.rate(sum(bool(r["correct"]) for r in rs), len(rs))),
                    "sensitivity": _pct(b["sensitivity"]), "specificity": _pct(b["specificity"]),
                    "sent to review": _pct(t["review_rate"]),
                    "cost per run": f"${sum(costs) / len(costs):.4f}" if costs else "n/a",
                })
    return rows


def report_path(folder: str, results_dir: Path = RESULTS_DIR) -> Path:
    return results_dir / folder / "report.md"


def eval_points(results_dir: Path = RESULTS_DIR) -> list[dict[str, Any]]:
    """Long-form rates for the comparison chart: one row per version, set, system and measure, with its interval."""
    measures = {"Correct": None, "Sensitivity": "sensitivity", "Specificity": "specificity",
                "Sent to review": "review_rate"}
    rows = []
    for version, folder, sets in EVAL_RUNS:
        path = results_dir / folder / "results.jsonl"
        if not path.exists():
            continue
        results = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        for set_name in sets:
            for system in ("single", "multi", "critic"):
                rs = [r for r in results if r.get("set", "dev") == set_name and r["system"] == system
                      and r.get("rep", 0) == 0]
                if not rs:
                    continue
                b, t = M.binary(rs), M.triage(rs)
                for name, key in measures.items():
                    r = (M.rate(sum(bool(x["correct"]) for x in rs), len(rs)) if key is None
                         else t[key] if key == "review_rate" else b[key])
                    if not r["n"]:
                        continue
                    rows.append({"version": version, "set": SET_LABELS.get(set_name, set_name),
                                 "system": SYSTEM_LABELS.get(system, system), "measure": name,
                                 "value": r["value"], "lo": r["lo"], "hi": r["hi"], "k": r["k"], "n": r["n"]})
    return rows


# --- Live pipeline and timeline ------------------------------------------------------------------

STAGES = {
    "multi": ["normalize", "faers", "label", "literature", "trials", "writer"],
    "critic": ["normalize", "faers", "label", "literature", "trials", "writer", "critic"],
    "single": ["normalize", "single"],
}
STAGE_NAMES = {"normalize": "Normalise", "faers": "FAERS analyst", "label": "Label agent",
               "literature": "Literature agent", "trials": "Trials agent", "writer": "Report writer",
               "critic": "Critic", "single": "Single agent"}
STAGE_JOBS = {"normalize": "Drug to ingredient, event to FAERS terms", "faers": "Disproportionality and confounding",
              "label": "Where the label lists the event", "literature": "PubMed papers, read and labelled",
              "trials": "Trial arms with the event", "writer": "Classification and cited claims",
              "critic": "Checks each claim against its evidence", "single": "Every tool, one agent"}


def pipeline_state(events: list[dict[str, Any]], system: str) -> dict[str, dict[str, Any]]:
    """Each stage's state (waiting, working, done, failed), tool calls so far and latest action."""
    stages = STAGES.get(system, STAGES["multi"])
    state = {s: {"state": "waiting", "tools": 0, "detail": ""} for s in stages}
    for e in events:
        agent = "normalize" if e.get("agent") == "orchestrator" else e.get("agent")
        if agent not in state:
            continue
        st = state[agent]
        if e["kind"] == "step":
            msg = e.get("message", "")
            if msg == "started" or agent == "normalize":
                st["state"] = "working"
            elif msg == "finished":
                st["state"] = "done"
            elif msg.startswith(("failed", "gave up")):
                st["state"], st["detail"] = "failed", msg
            elif msg.startswith("answer rejected"):
                st["detail"] = "answer sent back by code checks"
        elif e["kind"] == "tool":
            st["tools"] += 1
            st["detail"] = (e.get("summary") or e["tool"])[:90]
            if agent == "normalize":
                st["state"] = "working"
    # Normalising has no "finished" step: it is done once any later stage has started
    if state["normalize"]["state"] == "working" and any(
            v["state"] != "waiting" for k, v in state.items() if k != "normalize"):
        state["normalize"]["state"] = "done"
    return state


def timeline_spans(events: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Agent working spans (start to finish) and tool-call marks, for the timeline chart."""
    open_at: dict[str, float] = {}
    spans, marks = [], []
    for e in events:
        agent = "normalize" if e.get("agent") == "orchestrator" else e.get("agent", "")
        name = STAGE_NAMES.get(agent, agent)
        if e["kind"] == "step" and e.get("message") == "started":
            open_at[agent] = e["t"]
        elif e["kind"] == "step" and e.get("message", "").startswith(("finished", "failed", "gave up")):
            start = open_at.pop(agent, e["t"])
            spans.append({"agent": name, "start": start, "end": e["t"], "seconds": round(e["t"] - start, 1)})
        elif e["kind"] == "tool":
            marks.append({"agent": name, "t": e["t"], "tool": e["tool"], "status": e.get("status", ""),
                          "summary": (e.get("summary") or "")[:120]})
    return spans, marks


def claim_source(evidence_id: str) -> str:
    """Which source an evidence ID comes from, for filtering claims."""
    prefix = evidence_id.split("-", 1)[0]
    return {"faers": "FAERS", "label": "Label", "pmid": "Literature", "pubmed": "Literature",
            "nct": "Trials", "trials": "Trials"}.get(prefix, "Other")
