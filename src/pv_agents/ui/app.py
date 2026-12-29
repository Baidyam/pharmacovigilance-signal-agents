"""pv-signal-agents: Streamlit app.

    pv-ui                      (or, from the project folder: streamlit run src/pv_agents/ui/app.py)

Pages: assess a drug-event pair and watch the agents work; browse saved runs
(no model cost); the evaluation results across versions; how the system works.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import altair as alt
import anyio
import streamlit as st

from pv_agents import config, telemetry
from pv_agents.agents.report import evidence_sections, save_run
from pv_agents.ui import data as D
from pv_agents.ui import style as S

DISCLAIMER = ("Screening aid for a human safety reviewer. FAERS disproportionality, case reports and trial counts "
              "do not establish causation.")

st.set_page_config(page_title="PV signal agents", page_icon="💊", layout="wide")
telemetry.setup("ui")  # once per process; metrics only when PV_OTLP_ENDPOINT is set
st.html(S.CSS)


# --- One run: verdict, sources, claims, timeline, report ---------------------------------------------


def source_tiles(facts: dict[str, Any], errors: dict[str, str]) -> list[tuple[str, str, str]]:
    out = []
    f = facts.get("faers")
    if f:
        m = f["main"]
        ror = f"ROR {m['ror']:.1f}" if m.get("ror") is not None else "ROR undefined"
        out.append(("FAERS", f"{m['reports']:,} reports",
                    f"{ror} · screening rule {'met' if m['meets_screening_rule'] else 'not met'}"))
    lab = facts.get("label")
    if lab:
        listed = lab["how_listed"] not in ("not_mentioned", "label_not_found")
        out.append(("Label", "On the label" if listed else "Not on the label",
                    lab["how_listed"].replace("_", " ") + (f" · {lab['match_type'].replace('_', ' ')}"
                                                           if listed and lab.get("match_type") else "")))
    lit = facts.get("literature")
    if lit:
        out.append(("Literature", f"{lit['relevant']} of {lit['papers_assessed']} relevant",
                    f"overall: {lit['overall'].replace('_', ' ')}"))
    tr = facts.get("trials")
    if tr:
        out.append(("Trials", f"{len(tr.get('trials', []))} trials checked",
                    f"overall: {tr['overall'].replace('_', ' ')}"))
    for name in ("faers", "label", "literature", "trials"):
        if name in errors and name not in facts:
            out.append((name.title(), "Not available", errors[name][:60]))
    return out


def show_run(record: dict[str, Any], events: list[dict[str, Any]], report_md: str) -> None:
    case, a, totals = record["case"], record.get("assessment"), record.get("totals") or {}
    pair = f"{case.get('ingredient') or case['drug']} + {case['event']}"
    if record.get("stop_reason"):
        st.error(f"The run stopped: {record['stop_reason']}")
    label, colour, meaning = D.classification_badge(a["classification"] if a else None)
    st.html(S.verdict(label, colour, meaning, pair, record.get("rationale") or ""))

    st.html(S.tiles([
        ("Label status", (a or {}).get("label_status", "n/a").replace("_", " ").capitalize(), "from the FDA label"),
        ("Cost", f"${totals.get('cost_usd', 0):.3f}", ", ".join(m.split("/")[-1] for m in totals.get("models", []))),
        ("Time", f"{totals.get('seconds', 0):.0f} s", "end to end"),
        ("Work", f"{totals.get('llm_calls', 0)} + {totals.get('tool_calls', 0)}", "model calls + tool calls"),
    ]))
    tiles = source_tiles(record.get("facts", {}), record.get("errors", {}))
    if tiles:
        st.markdown("#### What each source found")
        st.html(S.tiles(tiles, columns=min(4, len(tiles))))

    claims_tab, evidence_tab, timeline_tab, report_tab = st.tabs(
        ["Claims", "Evidence", "Agent timeline", "Report"])
    with claims_tab:
        show_claims(record)
    with evidence_tab:
        show_evidence(record)
    with timeline_tab:
        show_timeline(record, events)
    with report_tab:
        stem = pair.replace(" ", "-").replace("+", "").lower()
        c1, c2, _ = st.columns([1, 1, 3])
        c1.download_button("Download report", report_md or "", file_name=f"{stem}.md", disabled=not report_md,
                           icon=":material/description:")
        c2.download_button("Download JSON", json.dumps(record, indent=2), file_name=f"{stem}.json",
                           icon=":material/data_object:")
        with st.container(border=True):
            st.markdown(report_md or "No report saved for this run.")


def show_claims(record: dict[str, Any]) -> None:
    a = record.get("assessment")
    if not a:
        st.info("No claims: the report writer did not finish.")
        return
    index = record.get("evidence", {})
    sources = ["FAERS", "Label", "Literature", "Trials"]
    picked = st.pills("Show claims citing", sources, selection_mode="multi", default=sources,
                      key=f"claims-{record['case']['drug']}-{record['case']['event']}")
    st.caption("Every claim cites evidence a tool returned in this run; code rejects a citation to anything else.")
    shown = 0
    for i, claim in enumerate(a["claims"], 1):
        srcs = [D.claim_source(e) for e in claim["evidence_ids"]]
        if not set(srcs) & set(picked or []) and "Other" not in srcs:
            continue
        shown += 1
        with st.container(border=True):
            left, right = st.columns([6, 1.3], vertical_alignment="center")
            left.markdown(f"**{i}.** {claim['text']}")
            with left:
                st.html(S.chips(claim["evidence_ids"], srcs))
            with right.popover("View", icon=":material/link:", width="stretch",
                                                help="The evidence this claim cites"):
                for eid in claim["evidence_ids"]:
                    ev = index.get(eid)
                    st.markdown(f"**`{eid}`**")
                    if ev:
                        if ev.get("title"):
                            st.markdown(f"*{ev['title']}*")
                        st.caption(f"{ev['tool']} · {ev['source']}" + (f" · data as of {ev['data_as_of']}"
                                                                        if ev.get("data_as_of") else ""))
                        st.write(ev["summary"])
                        if ev.get("url"):
                            st.link_button("Open source", ev["url"], icon=":material/open_in_new:")
    if not shown:
        st.write("No claims cite the selected sources.")
    c1, c2 = st.columns(2)
    if a.get("limitations"):
        with c1.container(border=True):
            st.markdown("**Limitations**\n" + "\n".join(f"- {x}" for x in a["limitations"]))
    if a.get("recommended_next_step"):
        with c2.container(border=True):
            st.markdown(f"**Recommended next step**\n\n{a['recommended_next_step']}")
    if record.get("reviews"):
        last = record["reviews"][-1]
        st.info(f"**Critic review:** {last['verdict']} after {len(record.get('drafts', [])) - 1} revision(s). "
                f"{last.get('summary', '')}", icon=":material/rate_review:")


def show_evidence(record: dict[str, Any]) -> None:
    facts, errors = record.get("facts", {}), record.get("errors", {})
    rows = D.faers_rows(facts)
    sections = evidence_sections(facts, errors)
    if rows:
        with st.container(border=True):
            st.markdown("**FAERS: FDA adverse event reports**")
            st.dataframe(rows, hide_index=True, width="stretch", column_config={
                "reports": st.column_config.NumberColumn(format="%d"),
                "ROR": st.column_config.NumberColumn(help="Reporting odds ratio: above 1 means the event is "
                                                          "reported more often with this drug than with others")})
            st.markdown("\n".join(x for x in sections.get("faers", []) if "ROR" not in x))
            st.caption("Screening rule (Evans): at least 3 reports, PRR at least 2, chi-square at least 4. "
                       "Exclusions remove reports that also name a co-reported drug.")
    for name in ("label", "literature", "trials"):
        if name in sections:
            with st.container(border=True):
                st.markdown("\n".join(sections[name]))
    if record.get("notes"):
        with st.expander("Notes from normalising the question"):
            st.markdown("\n".join(f"- {n}" for n in record["notes"]))


AXIS = {"domainColor": "#d6d2c4", "tickColor": "#d6d2c4", "labelColor": S.INK_2, "titleColor": S.MUTED}


def show_timeline(record: dict[str, Any], events: list[dict[str, Any]]) -> None:
    spans, marks = D.timeline_spans(events)
    if not spans and not marks:
        st.write("No trace saved for this run.")
        return
    st.caption("Bars: when each agent was working. Dots: each tool call. Hover for details. The specialists run "
               "in parallel, then the writer.")
    order = [D.STAGE_NAMES[k] for k in ("normalize", "faers", "label", "literature", "trials", "writer", "critic",
                                         "single")]
    y = alt.Y("agent:N", sort=order, title=None, axis=alt.Axis(labelFontSize=12, labelPadding=8))
    bars = alt.Chart(alt.Data(values=spans)).mark_bar(cornerRadius=4, height=18, color="#efc7b7").encode(
        x=alt.X("start:Q", title="seconds from start", axis=alt.Axis(grid=True, gridColor="#efede6")),
        x2="end:Q", y=y,
        tooltip=[alt.Tooltip("agent:N"), alt.Tooltip("seconds:Q", title="working (s)")])
    dots = alt.Chart(alt.Data(values=marks)).mark_circle(size=90, color=S.ACCENT, stroke="white",
                                                          strokeWidth=2, opacity=1).encode(
        x="t:Q", y=y,
        tooltip=[alt.Tooltip("agent:N"), alt.Tooltip("tool:N"), alt.Tooltip("status:N"),
                 alt.Tooltip("t:Q", title="at (s)"), alt.Tooltip("summary:N")])
    lanes = len({s["agent"] for s in spans} | {m["agent"] for m in marks})
    chart = (bars + dots).properties(height=48 * max(2, lanes))
    st.altair_chart(chart.configure_view(stroke=None).configure_axis(**AXIS), width="stretch")
    agents = D.agent_rows(record.get("totals"))
    if agents:
        top = max(r["cost ($)"] for r in agents) or 1
        st.dataframe(agents, hide_index=True, width="stretch", column_config={
            "cost ($)": st.column_config.ProgressColumn("cost ($)", format="$%.4f", min_value=0, max_value=top)})
    with st.expander("Every step, in order"):
        st.dataframe(D.trace_rows(events), hide_index=True, width="stretch")


# --- Pages ------------------------------------------------------------------------------------------------


def page_assess() -> None:
    st.html(S.hero("Signal assessment", "Is there a safety signal?",
                   "Name a drug and an adverse event. Four specialist agents check FAERS, the FDA label, PubMed and "
                   "ClinicalTrials.gov in parallel; a writer turns their findings into a report where every claim "
                   "cites its evidence."))
    has_key = bool(config.openrouter_api_key())
    if not has_key:
        st.warning("No OPENROUTER_API_KEY in `.env`, so new runs are off. Saved runs and evaluation results "
                   "still work.", icon=":material/key_off:")

    names = [e["name"] for e in D.EXAMPLES]
    choice = st.pills("Try an example", names, default=names[0]) or names[-1]
    example = next(e for e in D.EXAMPLES if e["name"] == choice)
    with st.form("assess", border=True):
        c1, c2 = st.columns(2)
        drug = c1.text_input("Drug", example["drug"], placeholder="Brand or generic, e.g. Farxiga")
        event = c2.text_input("Adverse event", example["event"], placeholder="e.g. Fournier's gangrene")
        synonyms = st.text_input("Other names for the event", example["synonyms"],
                                 placeholder="Optional, comma-separated")
        c3, c4 = st.columns([1.3, 1])
        short = {"multi": "Multi-agent", "critic": "+ Critic", "single": "Single agent"}
        system = c3.segmented_control("System", list(D.SYSTEMS), default="multi", format_func=short.get,
                                      help="Multi-agent is recommended. + Critic adds a review step; "
                                           "Single agent is the one-agent baseline.") or "multi"
        max_cost = c4.slider("Cost limit for this run ($)", 0.02, 0.10, 0.05, 0.01,
                             help="Typical cost: single $0.006, multi-agent $0.011, with critic $0.017.")
        go = st.form_submit_button("Assess", type="primary", disabled=not has_key, icon=":material/play_arrow:")

    if go:
        if not drug.strip() or not event.strip():
            st.error("Enter a drug and an event.")
        else:
            st.session_state["live"] = run_live(drug.strip(), event.strip(), synonyms, system, max_cost)

    if st.session_state.get("live"):
        show_run(*st.session_state["live"])
    elif not go:
        st.markdown("#### How a run works")
        idle = {k: {"state": "waiting", "tools": 0, "detail": ""} for k in D.STAGES[system]}
        st.html(S.pipeline(idle, D.STAGE_NAMES, D.STAGE_JOBS))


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
    st.markdown("#### Agents at work")
    flow = st.empty()
    left, right = st.columns([1, 2])
    cost, activity = left.empty(), right.empty()
    started = time.perf_counter()
    while True:
        alive = worker.is_alive()
        events = list(trace.events)
        flow.html(S.pipeline(D.pipeline_state(events, system), D.STAGE_NAMES, D.STAGE_JOBS))
        cost.html(S.meter(trace.cost_usd, max_cost, time.perf_counter() - started))
        recent = [(D.STAGE_NAMES.get(e["agent"], e["agent"]), (e.get("summary") or e["tool"])[:120])
                  for e in events if e["kind"] == "tool"][-4:]
        activity.html(S.feed(list(reversed(recent))))
        if not alive:
            break
        time.sleep(0.35)
    cost.empty()
    activity.empty()
    if "error" in out:
        st.error(f"The run failed: {type(out['error']).__name__}: {out['error']}")
        return None
    path = save_run(out["result"], trace)
    st.toast(f"Saved to runs/{path.name}", icon=":material/check_circle:")
    return D.load_run(path)


def page_runs() -> None:
    st.html(S.hero("Saved runs", "Earlier assessments",
                   "Every run from this app or pv-assess is kept under runs/ (not in git). Opening one costs nothing."))
    runs = D.list_runs()
    if not runs:
        st.info("No saved runs yet. Run an assessment first.")
        return
    path = st.selectbox("Run", runs, format_func=D.run_label)
    show_run(*D.load_run(Path(path)))


def page_eval() -> None:
    st.html(S.hero("Evaluation", "How well does it work?",
                   "Scored against reference answers from published pharmacovigilance benchmarks. Sensitivity is the "
                   "safety metric: the share of real signals flagged. The fresh test set, drawn after all fixing, "
                   "gives the honest score."))
    points = D.eval_points()
    if not points:
        st.info("No evaluation results found under evals/results/.")
        return

    def val(version: str, set_label: str, system: str, measure: str) -> float | None:
        return next((p["value"] for p in points if p["version"] == version and p["set"] == set_label
                     and p["system"] == system and p["measure"] == measure), None)

    test, fresh, held = "Version 3 (fresh test)", "Fresh test (42)", "Held-out (42)"
    numbers = {"correct": val(test, fresh, "Multi-agent", "Correct"),
               "single": val(test, fresh, "Single agent", "Correct"),
               "sens": val(test, fresh, "Multi-agent", "Sensitivity"),
               "v2": val("Version 2", held, "Multi-agent", "Sensitivity"),
               "v3": val("Version 3 (validation)", held, "Multi-agent", "Sensitivity"),
               "review": val(test, fresh, "Multi-agent", "Sent to review")}
    if None not in numbers.values():
        n = numbers
        st.html(S.tiles([
            ("Fresh test: correct", f"{n['correct']:.0%}", f"single agent {n['single']:.0%}"),
            ("Fresh test: sensitivity", f"{n['sens']:.0%}", "real signals flagged"),
            ("Held-out sensitivity", f"{n['v2']:.0%} → {n['v3']:.0%}", "version 2 → version 3"),
            ("Sent to human review", f"{n['review']:.0%}", "the price of caution"),
        ]))

    st.markdown("#### Compare systems and versions")
    measure = st.segmented_control("Measure", ["Correct", "Sensitivity", "Specificity", "Sent to review"],
                                   default="Sensitivity") or "Sensitivity"
    systems = st.pills("Systems", list(S.SERIES), selection_mode="multi", default=list(S.SERIES)) or list(S.SERIES)
    rows = [dict(p, row=f"{p['version']} · {p['set']}", label=f"{p['value']:.0%}")
            for p in points if p["measure"] == measure and p["system"] in systems]
    order = list(dict.fromkeys(r["row"] for r in rows))
    colour = alt.Color("system:N", scale=alt.Scale(domain=list(S.SERIES), range=list(S.SERIES.values())),
                       legend=alt.Legend(orient="top", title=None, labelFontSize=12, symbolSize=120))
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("row:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, labelFontSize=12, labelPadding=8)),
        yOffset=alt.YOffset("system:N", sort=list(S.SERIES)), color=colour)
    tip = [alt.Tooltip("system:N"), alt.Tooltip("row:N", title="run"), alt.Tooltip("label:N", title=measure),
           alt.Tooltip("k:Q", title="count"), alt.Tooltip("n:Q", title="of"),
           alt.Tooltip("lo:Q", format=".0%", title="95% CI low"), alt.Tooltip("hi:Q", format=".0%", title="95% CI high")]
    whiskers = base.mark_rule(strokeWidth=2, opacity=.5).encode(
        x=alt.X("lo:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%", grid=True, gridColor="#efede6"),
                title=f"{measure}: dot, with 95% interval as a line"), x2="hi:Q", tooltip=tip)
    hover = alt.selection_point(on="pointerover", fields=["system"], empty=True)
    dots = base.mark_circle(size=110, stroke="white", strokeWidth=2).encode(
        x="value:Q", tooltip=tip, opacity=alt.condition(hover, alt.value(1), alt.value(.3))).add_params(hover)
    labels = base.mark_text(align="left", dx=9, fontSize=11).encode(x="hi:Q", text="label:N",
                                                                    color=alt.value(S.INK_2))
    chart = (whiskers + dots + labels).properties(height=max(220, 30 * len(rows)))
    st.altair_chart(chart.configure_view(stroke=None).configure_axis(**AXIS), width="stretch")
    st.caption("With 28 to 42 cases per set the intervals are wide: overlapping lines mean the difference may be "
               "noise. Hover a dot for counts; untick a system above to hide it.")

    with st.expander("Table view"):
        st.dataframe(D.eval_table(), hide_index=True, width="stretch")
    reports = [r for r in D.EVAL_RUNS if D.report_path(r[1]).exists()]
    if reports:
        choice = st.selectbox("Full evaluation report", reports, format_func=lambda r: r[0],
                              index=len(reports) - 1)
        with st.expander(f"evals/results/{choice[1]}/report.md"):
            st.markdown(D.report_path(choice[1]).read_text(encoding="utf-8"))


def page_about() -> None:
    st.html(S.hero("Design", "How it works",
                   "A fixed flow in code, with the model's judgment inside each step and code checks on every answer."))
    done = {k: {"state": "done", "tools": 0, "detail": ""} for k in D.STAGES["critic"]}
    st.html(S.pipeline(done, D.STAGE_NAMES, D.STAGE_JOBS))
    st.html(S.tiles([
        ("Numbers by code", "Statistics", "ROR, PRR and intervals are computed by code, never by a model"),
        ("Checked answers", "Every claim", "cites evidence a tool returned; code rejects anything else"),
        ("Rules in code", "Classification", "for example, an event on the label is a known signal"),
        ("Limits", "≈ 1 cent a run", "each run has a cost limit and a tool-call limit"),
    ], columns=4))
    st.markdown("""
#### The steps
1. **Normalise**: RxNorm turns the drug into its ingredient; the event is matched to FAERS terms, with
   equivalent terms grouped (code, no model).
2. **Four specialist agents in parallel**, each with only its own tools through an MCP server.
3. **Writer** drafts the classification and claims; code checks citations and the classification rules.
4. **Critic** (optional) reviews the draft and can send it back for revision.

All agents use Claude Haiku 5.5 through OpenRouter. The tools are also an MCP server any MCP client can use.
""")


PAGES = {"Assess a pair": (page_assess, ":material/science:"), "Saved runs": (page_runs, ":material/history:"),
         "Evaluation results": (page_eval, ":material/insights:"), "How it works": (page_about, ":material/schema:")}

with st.sidebar:
    st.markdown("## PV signal agents")
    st.caption("Multi-agent pharmacovigilance screening")
    page = st.radio("Page", list(PAGES), label_visibility="collapsed",
                    format_func=lambda p: f"{PAGES[p][1]} {p}")
    st.divider()
    st.caption(DISCLAIMER)

PAGES[page][0]()
