"""pv-signal-agents: Streamlit app.

    pv-ui                      (or: streamlit run src/pv_agents/ui/app.py)

Pages: assess a drug-event pair and watch the agents work; browse saved runs
(no model cost); the evaluation results across versions; how the system works.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import anyio
import streamlit as st

from pv_agents import config
from pv_agents.agents.report import evidence_sections, save_run
from pv_agents.ui import data as D

DISCLAIMER = ("Screening aid for a human safety reviewer. FAERS disproportionality, case reports and trial counts "
              "do not establish causation.")

st.set_page_config(page_title="PV signal agents", page_icon="💊", layout="wide")


# --- Showing one run --------------------------------------------------------------------------


def show_run(record: dict[str, Any], events: list[dict[str, Any]], report_md: str) -> None:
    case, a, totals = record["case"], record.get("assessment"), record.get("totals") or {}
    st.subheader(f"{case.get('ingredient') or case['drug']} + {case['event']}")
    if record.get("stop_reason"):
        st.error(f"The run stopped: {record['stop_reason']}")

    label, colour, meaning = D.classification_badge(a["classification"] if a else None)
    st.markdown(f"### :{colour}-background[{label}]")
    st.caption(meaning)

    cols = st.columns(5)
    cols[0].metric("Label status", (a or {}).get("label_status", "n/a").replace("_", " "))
    cols[1].metric("Cost", f"${totals.get('cost_usd', 0):.3f}")
    cols[2].metric("Time", f"{totals.get('seconds', 0):.0f} s")
    cols[3].metric("Model calls", totals.get("llm_calls", 0))
    cols[4].metric("Tool calls", totals.get("tool_calls", 0))
    if record.get("rationale"):
        st.info(record["rationale"])

    claims_tab, evidence_tab, trace_tab, report_tab = st.tabs(
        ["Claims and their evidence", "Evidence by source", "What the agents did", "Report and downloads"])
    with claims_tab:
        show_claims(record)
    with evidence_tab:
        show_evidence(record)
    with trace_tab:
        show_trace(record, events)
    with report_tab:
        if report_md:
            st.markdown(report_md)
        stem = f"{case.get('ingredient') or case['drug']}-{case['event']}".replace(" ", "-").lower()
        c1, c2 = st.columns(2)
        c1.download_button("Download report (.md)", report_md or "", file_name=f"{stem}.md", disabled=not report_md)
        c2.download_button("Download record (.json)", json.dumps(record, indent=2), file_name=f"{stem}.json")


def show_claims(record: dict[str, Any]) -> None:
    a = record.get("assessment")
    if not a:
        st.write("No claims: the report writer did not finish.")
        return
    index = record.get("evidence", {})
    st.caption("Every claim cites evidence a tool returned in this run; code rejects a citation to anything else.")
    for i, claim in enumerate(a["claims"], 1):
        with st.expander(f"{i}. {claim['text']}"):
            for eid in claim["evidence_ids"]:
                ev = index.get(eid)
                if not ev:
                    st.markdown(f"`{eid}`")
                    continue
                title = f" {ev['title']}" if ev.get("title") else ""
                link = f" [open]({ev['url']})" if ev.get("url") else ""
                st.markdown(f"`{eid}` ({ev['tool']}){title}{link}  \n{ev['summary']}")
    if a.get("limitations"):
        st.markdown("**Limitations**\n" + "\n".join(f"- {x}" for x in a["limitations"]))
    if a.get("recommended_next_step"):
        st.markdown(f"**Recommended next step:** {a['recommended_next_step']}")
    if record.get("reviews"):
        last = record["reviews"][-1]
        st.markdown(f"**Critic review:** {last['verdict']} after {len(record.get('drafts', [])) - 1} revision(s). "
                    f"{last.get('summary', '')}")


def show_evidence(record: dict[str, Any]) -> None:
    facts, errors = record.get("facts", {}), record.get("errors", {})
    rows = D.faers_rows(facts)
    if rows:
        st.markdown("**FAERS (FDA adverse event reports)**")
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption("ROR: reporting odds ratio. The screening rule (Evans) is at least 3 reports, PRR at least 2 "
                   "and chi-square at least 4. Exclusions remove reports that also name a co-reported drug.")
    sections = evidence_sections(facts, errors)
    if rows:  # the table has the counts; keep the co-reported drugs and confounding lines
        sections["faers"] = [x for x in sections["faers"] if "ROR" not in x]
    for lines in sections.values():
        st.markdown("\n".join(lines))
    if record.get("notes"):
        st.markdown("**Notes**\n" + "\n".join(f"- {n}" for n in record["notes"]))


def show_trace(record: dict[str, Any], events: list[dict[str, Any]]) -> None:
    agents = D.agent_rows(record.get("totals"))
    if agents:
        st.markdown("**Work and cost by agent**")
        st.dataframe(agents, hide_index=True, width="stretch")
    if events:
        st.markdown("**Every step, in order**")
        st.dataframe(D.trace_rows(events), hide_index=True, width="stretch")
    else:
        st.write("No trace saved for this run.")


# --- Pages ------------------------------------------------------------------------------------------


def page_assess() -> None:
    st.title("Assess a drug and an adverse event")
    st.caption("Specialist agents check FAERS, the FDA label, PubMed and ClinicalTrials.gov in parallel, then a "
               "writer drafts a report in which every claim cites its evidence.")
    has_key = bool(config.openrouter_api_key())
    if not has_key:
        st.warning("No OPENROUTER_API_KEY in `.env`, so new runs are off. Saved runs and evaluation results "
                   "still work.")

    example = st.selectbox("Start from an example", D.EXAMPLES, format_func=lambda x: x["name"])
    with st.form("assess"):
        c1, c2 = st.columns(2)
        drug = c1.text_input("Drug (brand or generic)", example["drug"], placeholder="e.g. Farxiga")
        event = c2.text_input("Adverse event", example["event"], placeholder="e.g. Fournier's gangrene")
        synonyms = st.text_input("Other names for the event (optional, comma-separated)", example["synonyms"])
        c3, c4 = st.columns(2)
        system = c3.radio("System", list(D.SYSTEMS), format_func=D.SYSTEMS.get, horizontal=False)
        max_cost = c4.slider("Stop if this run costs more than ($)", 0.02, 0.10, 0.05, 0.01,
                             help="Typical cost: single $0.006, multi-agent $0.011, with critic $0.017.")
        go = st.form_submit_button("Run assessment", type="primary", disabled=not has_key)

    if go:
        if not drug.strip() or not event.strip():
            st.error("Enter a drug and an event.")
        else:
            st.session_state["live"] = run_live(drug.strip(), event.strip(), synonyms, system, max_cost)

    if st.session_state.get("live"):
        st.divider()
        show_run(*st.session_state["live"])


def run_live(drug: str, event: str, synonyms: str, system: str, max_cost: float):
    from pv_agents.agents.base import Case
    from pv_agents.agents.trace import RunTrace

    case = Case(drug=drug, event=event, synonyms=[s.strip() for s in synonyms.split(",") if s.strip()])
    trace = RunTrace(drug, event, max_cost_usd=max_cost)
    out: dict[str, Any] = {}

    def work() -> None:
        try:
            out["result"] = anyio.run(D.run_assessment, case, trace, system)
        except Exception as e:  # shown to the user below
            out["error"] = e

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    shown = 0
    with st.status("Agents at work…", expanded=True) as status:
        cost = st.empty()
        while worker.is_alive() or shown < len(trace.events):
            new = trace.events[shown:]
            shown += len(new)
            for e in new:
                line = D.event_line(e)
                if line:
                    st.markdown(line)
            cost.caption(f"Cost so far: ${trace.cost_usd:.4f} of ${max_cost:.2f}")
            time.sleep(0.4)
        if "error" in out:
            status.update(label="The run failed", state="error")
            st.error(f"{type(out['error']).__name__}: {out['error']}")
            return None
        status.update(label=f"Done in {trace.totals()['seconds']:.0f} s, ${trace.cost_usd:.4f}", state="complete",
                      expanded=False)
    path = save_run(out["result"], trace)
    st.toast(f"Saved to runs/{path.name}")
    return D.load_run(path)


def page_runs() -> None:
    st.title("Saved runs")
    st.caption("Every run from this app or `pv-assess` is saved under `runs/` (kept out of git). Opening one "
               "costs nothing.")
    runs = D.list_runs()
    if not runs:
        st.write("No saved runs yet. Run an assessment first.")
        return
    path = st.selectbox("Run", runs, format_func=D.run_label)
    show_run(*D.load_run(Path(path)))


def page_eval() -> None:
    st.title("How well does it work?")
    st.markdown(
        "Scored against reference answers. **Sensitivity** is the safety metric: the share of real signals "
        "flagged. The **fresh test set** (42 OMOP / EU-ADR pairs drawn after all fixing) is the honest score; "
        "the held-out set became a validation set once its errors were studied.")
    c = st.columns(4)
    c[0].metric("Test set: correct", "93%", "+10 pts vs single agent")
    c[1].metric("Test set: sensitivity", "90%", "+5 pts vs single agent")
    c[2].metric("Validation sensitivity", "95%", "+24 pts vs version 2")
    c[3].metric("Sent to human review", "38%", "+21 pts vs version 2", delta_color="inverse")
    rows = D.eval_table()
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("Rates show (right/total). With 42 cases, differences under about 15 points are within noise; "
               "full reports give 95% intervals and McNemar tests.")
    choice = st.selectbox("Full report", [r for r in D.EVAL_RUNS if D.report_path(r[1]).exists()],
                          format_func=lambda r: r[0])
    if choice:
        with st.expander(f"evals/results/{choice[1]}/report.md"):
            st.markdown(D.report_path(choice[1]).read_text(encoding="utf-8"))


def page_about() -> None:
    st.title("How it works")
    st.markdown("""
1. **Normalise**: RxNorm turns the drug into its ingredient; the event is matched to FAERS terms, with
   equivalent terms grouped (code, no model).
2. **Four specialist agents in parallel**, each with only its own tools through an MCP server:
   - **FAERS**: reporting odds ratio and PRR, co-reported drugs, exclusions to test confounding, active comparator.
   - **Label**: the FDA label section where the event appears, and how closely the label term matches.
   - **Literature**: PubMed search, each paper read and labelled for relevance and direction.
   - **Trials**: ClinicalTrials.gov arms with the event and its rate.
3. **Writer**: drafts the classification and claims; every claim must cite evidence a tool returned, and
   code checks the classification against the facts (for example, on the label means known signal).
4. **Critic** (optional): reviews the draft and sends it back once for revision.

Every model answer is checked by code before it is accepted; a rejected answer goes back with the reasons.
Each run has a cost limit and a tool-call limit. All agents use Claude Haiku 5.5 through OpenRouter.
""")


PAGES = {"Assess a pair": page_assess, "Saved runs": page_runs, "Evaluation results": page_eval,
         "How it works": page_about}

with st.sidebar:
    st.header("PV signal agents")
    page = st.radio("Page", list(PAGES), label_visibility="collapsed")
    st.divider()
    st.caption(DISCLAIMER)

PAGES[page]()
