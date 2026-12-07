"""pv-eval-report: every metric for one results folder, as report.md and metrics.json.

Reads what pv-eval and pv-judge saved; calls no model.

    pv-eval-report evals/results/20261206-120000
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from pv_agents import config
from pv_agents.evalkit import artifact, checks, metrics as M
from pv_agents.evalkit.judge import HUMAN_FILE, load_judgments

SYSTEMS = ("single", "multi", "critic")
NAMES = {"single": "Single agent", "multi": "Multi-agent", "critic": "Multi-agent + critic"}
SET_NAMES = {"dev": "Development set (designed on)",
             "heldout": "Held-out set (OMOP / EU-ADR; used for error analysis after version 2, so now a validation set)",
             "test": "Fresh test set (OMOP / EU-ADR, new draw, never looked at)"}
SCORED_SETS = ("dev", "heldout", "test")
VERDICTS = ("supported", "partially_supported", "not_supported")


def _pct(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.0f}%"


def _num(x: float, d: int = 2) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{d}f}"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(r) + " |" for r in rows]


def load_rows(folder: Path) -> list[dict[str, Any]]:
    p = folder / "results.jsonl"
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    for r in rows:
        r.setdefault("rep", 0)
        r.setdefault("set", "dev")
    return rows


def load_human(folder: Path) -> list[dict[str, str]]:
    p = folder / HUMAN_FILE
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return []
    out = []
    for r in rows[1:]:
        verdict = (r[6] if len(r) > 6 else "").strip().lower().replace(" ", "_")
        if verdict in VERDICTS:
            out.append({"case": r[1], "system": r[2], "claim_id": r[3], "human": verdict})
    return out


# --- Sections ----------------------------------------------------------------------------


def correctness(rows: list[dict[str, Any]], systems: list[str], out: list[str], data: dict[str, Any]) -> None:
    for set_name in [s for s in SCORED_SETS if any(r["set"] == s for r in rows)]:
        rs = {s: [r for r in rows if r["set"] == set_name and r["system"] == s and r["rep"] == 0] for s in systems}
        n = max(len(v) for v in rs.values())
        out += ["", f"### {SET_NAMES[set_name]}: {n} cases", ""]
        b = {s: M.binary(v) for s, v in rs.items()}
        tri = {s: M.triage(v) for s, v in rs.items()}
        acc = {s: M.accuracy(v) for s, v in rs.items()}
        data.setdefault("correctness", {})[set_name] = {s: {"accuracy": acc[s], **{k: b[s][k] for k in (
            "sensitivity", "specificity", "ppv", "npv", "f1", "mcc", "balanced_accuracy", "coverage")}} for s in systems}
        table = [
            ["**Correct (acceptable answer)**", *[M.fmt_rate(acc[s]) for s in systems]],
            ["Signal sensitivity (recall)", *[M.fmt_rate(b[s]["sensitivity"]) for s in systems]],
            ["Specificity", *[M.fmt_rate(b[s]["specificity"]) for s in systems]],
            ["Precision (PPV)", *[M.fmt_rate(b[s]["ppv"]) for s in systems]],
            ["NPV", *[M.fmt_rate(b[s]["npv"]) for s in systems]],
            ["F1 (signal)", *[_num(b[s]["f1"]) for s in systems]],
            ["MCC", *[_num(b[s]["mcc"]) for s in systems]],
            ["Balanced accuracy", *[_pct(b[s]["balanced_accuracy"]) for s in systems]],
            ["Answered (coverage)", *[M.fmt_rate(b[s]["coverage"], ci=False) for s in systems]],
            ["Triage sensitivity (signal or needs review)", *[M.fmt_rate(tri[s]["sensitivity"]) for s in systems]],
            ["Triage specificity (closed as no signal)", *[M.fmt_rate(tri[s]["specificity"]) for s in systems]],
            ["Sent to human review (insufficient evidence)", *[M.fmt_rate(tri[s]["review_rate"], ci=False)
                                                              for s in systems]],
        ]
        for s in systems:
            data["correctness"][set_name][s]["triage"] = tri[s]
        if set_name == "dev":
            table.insert(1, ["Exactly the expected class", *[M.fmt_rate(M.rate(sum(r["exact"] for r in rs[s]),
                                                                                len(rs[s]))) for s in systems]])
        if any(r.get("label_correct") is not None for v in rs.values() for r in v):
            table.append(["Label status correct", *[M.fmt_rate(M.rate(
                sum(bool(r["label_correct"]) for r in rs[s]), sum(r.get("label_correct") is not None for r in rs[s])))
                for s in systems]])
        for cat in sorted({r["category"] for v in rs.values() for r in v}):
            table.append([f"  {cat.replace('_', ' ')}", *[M.fmt_rate(M.accuracy([r for r in rs[s] if r["category"] == cat]),
                                                                    ci=False) for s in systems]])
        out += _table(["Measure (95% CI)", *[NAMES[s] for s in systems]], table)

        out += ["", "Confusion matrices (rows: expected, columns: answered):", ""]
        cols = [*M.CLASSES, "failed"]
        for s in systems:
            grid = M.confusion(rs[s])
            expected = [c for c in M.CLASSES if any(e == c for e, _ in grid)]
            out += [f"**{NAMES[s]}**", ""] + _table(
                ["expected \\ answered", *[c.replace("_", " ") for c in cols]],
                [[e.replace("_", " "), *[str(grid.get((e, c), "")) for c in cols]] for e in expected]) + [""]
        if set_name == "dev":
            out += ["Per-class F1 against the expected class (macro F1 is the mean over classes present):", ""]
            pc = {s: M.per_class(rs[s]) for s in systems}
            present = [c for c in M.CLASSES if any(pc[s][c]["support"] for s in systems)]
            out += _table(["Class", *[NAMES[s] for s in systems]],
                          [[c.replace("_", " "), *[f"P {_num(pc[s][c]['precision'])} / R {_num(pc[s][c]['recall'])}"
                                                   f" / F1 {_num(pc[s][c]['f1'])}" for s in systems]] for c in present]
                          + [["**macro F1**", *[_num(pc[s]["macro"]["f1"]) for s in systems]]])


def significance(rows: list[dict[str, Any]], systems: list[str], out: list[str], data: dict[str, Any]) -> None:
    pairs = [(a, b) for a, b in (("single", "multi"), ("multi", "critic"), ("single", "critic"))
             if a in systems and b in systems]
    table = []
    for set_name in SCORED_SETS:
        set_rows = [r for r in rows if r["set"] == set_name]
        for a, b in pairs:
            t = M.mcnemar(M.paired(set_rows, a, b))
            if t["n"]:
                data.setdefault("mcnemar", {})[f"{set_name}:{a}-vs-{b}"] = t
                table.append([set_name, f"{NAMES[a]} vs {NAMES[b]}", str(t["n"]), str(t["a_only"]), str(t["b_only"]),
                              f"{t['p']:.3f}" + (" *" if t["p"] < 0.05 else "")])
    out += _table(["Set", "Comparison", "Cases", "Only first right", "Only second right", "p (exact)"], table)
    out += ["", "\\* p < 0.05. McNemar's exact test uses only the cases where the two systems disagree."]


def stability(rows: list[dict[str, Any]], systems: list[str], out: list[str], data: dict[str, Any]) -> None:
    table = []
    for set_name in SCORED_SETS:
        for s in systems:
            c = M.consistency([r for r in rows if r["set"] == set_name and r["system"] == s])
            if not c["groups"]:
                continue
            reps = max(r["rep"] for r in rows if r["set"] == set_name and r["system"] == s) + 1
            data.setdefault("stability", {})[f"{set_name}:{s}"] = c
            table.append([set_name, NAMES[s], str(reps), M.fmt_rate(c["unanimous"]), M.fmt_rate(c["signal_flips"], ci=False),
                          M.fmt_rate(c["majority_correct"], ci=False), M.fmt_rate(c["accuracy_when_unanimous"], ci=False),
                          M.fmt_rate(c["accuracy_when_split"], ci=False)])
            if c["split_cases"]:
                table.append(["", "  split cases", "", ", ".join(x.split("/")[0] for x in c["split_cases"]), "", "", "", ""])
    if not table:
        out.append("No repeated runs in this folder (use pv-eval --repeats 3).")
        return
    out += _table(["Set", "System", "Runs per case", "Same answer every run", "Signal decision flipped",
                   "Majority answer correct", "Correct when unanimous", "Correct when split"], table)


def robustness(rows: list[dict[str, Any]], out: list[str], data: dict[str, Any]) -> None:
    variants = [r for r in rows if r["set"] == "robustness" and r["rep"] == 0]
    if not variants:
        out.append("No robustness runs in this folder (pv-eval --cases robustness).")
        return
    base = {(r["case"], r["system"]): r for r in rows if r["set"] == "dev" and r["rep"] == 0}
    table, same, same_signal, correct, n = [], 0, 0, 0, 0
    for v in sorted(variants, key=lambda r: (r["case"], r["system"])):
        b = base.get((v["variant_of"], v["system"]))
        if not b:
            continue
        n += 1
        same += v["classification"] == b["classification"]
        same_signal += M.is_signal(v["classification"]) == M.is_signal(b["classification"]) and v["classification"] is not None
        correct += bool(v["correct"])
        table.append([v["case"], f"{v['variant_of']}", NAMES[v["system"]], f"{v['drug']} + {v['event']}",
                      b["classification"] or "failed", v["classification"] or "failed",
                      "yes" if v["classification"] == b["classification"] else "**no**"])
    data["robustness"] = {"same_answer": M.rate(same, n), "same_signal_decision": M.rate(same_signal, n),
                          "correct": M.rate(correct, n)}
    out += [f"Same answer as the original wording: **{M.fmt_rate(M.rate(same, n))}**; same signal decision: "
            f"{M.fmt_rate(M.rate(same_signal, n), ci=False)}; correct: {M.fmt_rate(M.rate(correct, n), ci=False)}.", ""]
    out += _table(["Case", "Variant of", "System", "Asked as", "Original answer", "Variant answer", "Same"], table)


def faithfulness(arts: list[dict[str, Any]], judgments: list[dict[str, Any]], systems: list[str],
                 out: list[str], data: dict[str, Any]) -> None:
    main_judge = config.model_for("judge")
    arts0 = [a for a in arts if a["rep"] == 0 and a["claims"]]
    out += ["Every cited evidence ID is checked by code during the run, so citations to evidence that does not "
            "exist are 0% by construction. The checks below ask the harder question: does the cited evidence "
            "say what the claim says?", "", "**Numbers (code check):** every number in a claim must appear in the "
            "evidence it cites, or in the figures code computed from that evidence, allowing for rounding.", ""]
    table = []
    for s in systems:
        nc = [checks.numeric_check(a) for a in arts0 if a["system"] == s]
        claims_with = sum(x["claims_with_numbers"] for x in nc)
        bad_claims = sum(x["claims_with_unsupported"] for x in nc)
        data.setdefault("numeric", {})[s] = {"numbers": sum(x["numbers"] for x in nc),
                                             "unsupported": sum(x["unsupported_numbers"] for x in nc),
                                             "claims_with_numbers": claims_with, "claims_with_unsupported": bad_claims}
        table.append([NAMES[s], str(sum(x["claims"] for x in nc)), str(claims_with), str(sum(x["numbers"] for x in nc)),
                      M.fmt_rate(M.rate(claims_with - bad_claims, claims_with))])
    out += _table(["System", "Claims", "Claims with numbers", "Numbers", "Claims whose numbers all match"], table)
    examples = [(a["case"], a["system"], d) for a in arts0 for d in checks.numeric_check(a)["details"]][:8]
    if examples:
        out += ["", "Examples of numbers not found in the cited evidence:", ""]
        for case, s, d in examples:
            claim = next(c for a in arts0 if a["case"] == case and a["system"] == s for c in a["claims"]
                         if c["id"] == d["claim_id"])
            out.append(f"- {case} / {NAMES[s]} / {d['claim_id']}: {', '.join(d['unsupported'])} in \"{claim['text'][:160]}\"")

    judged = [j for j in judgments if j["kind"] == "claims" and j["judge"] == main_judge]
    out += ["", f"**Claims (LLM judge, {main_judge}):** each claim against the evidence it cites.", ""]
    if not judged:
        out.append(f"Not judged yet: run pv-judge on this folder.")
        return
    table = []
    for s in systems:
        js = [j for j in judged if j["system"] == s]
        verdicts = [v["verdict"] for j in js for v in j["verdicts"]]
        n = len(verdicts)
        runs_bad = sum(any(v["verdict"] == "not_supported" for v in j["verdicts"]) for j in js)
        data.setdefault("judge", {})[s] = {"claims": n, **{k: verdicts.count(k) for k in VERDICTS},
                                           "runs": len(js), "runs_with_unsupported": runs_bad}
        table.append([NAMES[s], str(n), M.fmt_rate(M.rate(verdicts.count("supported"), n)),
                      _pct(verdicts.count("partially_supported") / n if n else math.nan),
                      _pct(verdicts.count("not_supported") / n if n else math.nan),
                      M.fmt_rate(M.rate(len(js) - runs_bad, len(js)), ci=False)])
    out += _table(["System", "Claims judged", "Supported", "Partly", "Not supported",
                   "Reports with no unsupported claim"], table)
    claim_text = {(a["case"], a["system"], c["id"]): c["text"] for a in arts0 for c in a["claims"]}
    bad = [(j["case"], j["system"], v) for j in judged for v in j["verdicts"] if v["verdict"] == "not_supported"]
    if bad:
        out += ["", "Claims the judge found not supported:", ""]
        for case, s, v in bad[:15]:
            out.append(f"- {case} / {NAMES[s]} / {v['claim_id']}: \"{claim_text.get((case, s, v['claim_id']), '')[:150]}\""
                       f" — {v['reason']}")


def relevancy(arts: list[dict[str, Any]], judgments: list[dict[str, Any]], out: list[str], data: dict[str, Any]) -> None:
    main_judge = config.model_for("judge")
    judged = [j for j in judgments if j["kind"] == "relevance" and j["judge"] == main_judge]
    if not judged:
        out.append("Not judged yet: run pv-judge on this folder.")
        return
    agent = {(a["case"], a["system"], p["evidence_id"]): p["relevance"] for a in arts if a["rep"] == 0
             for p in a.get("literature_papers", [])}
    pairs = [(agent[(j["case"], j["system"], p["evidence_id"])], p["relevance"]) for j in judged for p in j["papers"]
             if (j["case"], j["system"], p["evidence_id"]) in agent]
    judge_labels = [p["relevance"] for j in judged for p in j["papers"]]
    n = len(judge_labels)
    relevant = sum(x != "not_relevant" for x in judge_labels)
    direct = judge_labels.count("direct")
    per_run = [sum(p["relevance"] != "not_relevant" for p in j["papers"]) / len(j["papers"]) for j in judged if j["papers"]]
    k3 = M.cohen_kappa([a for a, _ in pairs], [b for _, b in pairs])
    k2 = M.cohen_kappa([a != "not_relevant" for a, _ in pairs], [b != "not_relevant" for _, b in pairs])
    agree = sum(a == b for a, b in pairs)
    data["relevancy"] = {"papers": n, "relevant": relevant, "direct": direct, "kappa_3": k3, "kappa_2": k2,
                         "agent_judge_agreement": M.rate(agree, len(pairs))}
    out += _table(["Measure", "Value"], [
        ["Searches judged (one per case)", str(len(judged))],
        ["Papers retrieved and judged", str(n)],
        ["Retrieval precision: relevant (direct or related)", M.fmt_rate(M.rate(relevant, n))],
        ["Directly about this drug and event", M.fmt_rate(M.rate(direct, n))],
        ["Mean precision per search", _pct(sum(per_run) / len(per_run) if per_run else math.nan)],
        ["Agent's relevance label = judge's (3 levels)", M.fmt_rate(M.rate(agree, len(pairs)))],
        ["Cohen's kappa, agent vs judge (3 levels / relevant or not)", f"{_num(k3)} / {_num(k2)}"],
    ])


def process(arts: list[dict[str, Any]], systems: list[str], out: list[str], data: dict[str, Any]) -> None:
    names = {"all_four_sources": "Consulted all four sources",
             "confounding_checked_when_rule_met": "Checked confounding when FAERS met the screening rule",
             "active_comparator_run": "Ran an active comparator when the rule was met",
             "label_match_on_given_terms": "\"On the label\" rests on the event or a given synonym"}
    results = {s: [checks.process_checks(a) for a in arts if a["system"] == s and a["rep"] == 0] for s in systems}
    table = []
    for key, label in names.items():
        cells = []
        for s in systems:
            vals = [r[key] for r in results[s] if r.get(key) is not None]
            data.setdefault("process", {}).setdefault(s, {})[key] = M.rate(sum(vals), len(vals))
            cells.append(M.fmt_rate(M.rate(sum(vals), len(vals)), ci=False))
        table.append([label, *cells])
    out += _table(["Check", *[NAMES[s] for s in systems]], table)
    broad = sorted({a["case"] for a in arts if a["rep"] == 0
                    and checks.process_checks(a).get("label_match_on_given_terms") is False})
    if broad:
        out += ["", f"Label matched only on terms the agent added itself (review these): {', '.join(broad)}"]
    out += ["", "The active comparator is needed only when the disease could explain the event, so it is not "
                "expected on every run; it shows how often the design's extra check was used."]


def judge_reliability(arts: list[dict[str, Any]], judgments: list[dict[str, Any]], human: list[dict[str, str]],
                      out: list[str], data: dict[str, Any]) -> None:
    main_judge = config.model_for("judge")
    main = {(j["case"], j["system"], v["claim_id"]): v["verdict"] for j in judgments
            if j["kind"] == "claims" and j["judge"] == main_judge for v in j["verdicts"]}
    others = sorted({j["judge"] for j in judgments if j["kind"] == "claims" and j["judge"] != main_judge})
    table = []
    for other in others:
        o = {(j["case"], j["system"], v["claim_id"]): v["verdict"] for j in judgments
             if j["kind"] == "claims" and j["judge"] == other for v in j["verdicts"]}
        keys = sorted(set(o) & set(main))
        a, b = [main[k] for k in keys], [o[k] for k in keys]
        k3 = M.cohen_kappa(a, b)
        k2 = M.cohen_kappa([x == "supported" for x in a], [x == "supported" for x in b])
        data.setdefault("judge_agreement", {})[other] = {"claims": len(keys), "kappa_3": k3, "kappa_2": k2}
        table.append([f"Second judge ({other})", str(len(keys)),
                      M.fmt_rate(M.rate(sum(x == y for x, y in zip(a, b)), len(keys)), ci=False), _num(k3), _num(k2)])
    keys = [(h["case"], h["system"], h["claim_id"]) for h in human if (h["case"], h["system"], h["claim_id"]) in main]
    if keys:
        hv = {(h["case"], h["system"], h["claim_id"]): h["human"] for h in human}
        a, b = [main[k] for k in keys], [hv[k] for k in keys]
        k3 = M.cohen_kappa(a, b)
        k2 = M.cohen_kappa([x == "supported" for x in a], [x == "supported" for x in b])
        data["judge_vs_human"] = {"claims": len(keys), "kappa_3": k3, "kappa_2": k2}
        table.append(["Human reviewer", str(len(keys)),
                      M.fmt_rate(M.rate(sum(x == y for x, y in zip(a, b)), len(keys)), ci=False), _num(k3), _num(k2)])
    if table:
        out += _table(["Compared with the main judge", "Claims", "Same verdict", "Kappa (3 levels)",
                       "Kappa (supported or not)"], table)
    else:
        out.append("No second judge or human labels yet.")
    if not keys:
        out += ["", f"Human check pending: label the claims in `{HUMAN_FILE}` (column 'your_verdict') and run "
                    f"pv-eval-report again. Until then the judge's verdicts are unvalidated against a person."]


def cost(rows: list[dict[str, Any]], judgments: list[dict[str, Any]], systems: list[str], out: list[str],
         data: dict[str, Any]) -> None:
    table = []
    for s in systems:
        rs = [r for r in rows if r["system"] == s]
        c, t = [r["cost_usd"] for r in rs], [r["seconds"] for r in rs]
        data.setdefault("cost", {})[s] = {"mean": sum(c) / len(c), "p95": M.percentile(c, 0.95),
                                          "mean_s": sum(t) / len(t), "p95_s": M.percentile(t, 0.95)}
        table.append([NAMES[s], str(len(rs)), f"${sum(c) / len(c):.4f}", f"${M.percentile(c, 0.95):.4f}",
                      f"{sum(t) / len(t):.0f} s", f"{M.percentile(t, 0.95):.0f} s",
                      f"{sum(r['llm_calls'] for r in rs) / len(rs):.1f}", f"{sum(r['tool_calls'] for r in rs) / len(rs):.1f}",
                      f"${sum(c):.2f}"])
    out += _table(["System", "Runs", "Mean cost", "p95 cost", "Mean time", "p95 time", "Model calls", "Tool calls",
                   "Total"], table)
    judge_cost = sum(j.get("cost_usd", 0) for j in judgments)
    out += ["", f"Judge cost: ${judge_cost:.2f}. Everything: ${sum(r['cost_usd'] for r in rows) + judge_cost:.2f}."]


def build(folder: Path) -> tuple[str, dict[str, Any]]:
    rows, arts = load_rows(folder), artifact.load_all(folder)
    judgments, human = load_judgments(folder), load_human(folder)
    systems = [s for s in SYSTEMS if any(r["system"] == s for r in rows)]
    data: dict[str, Any] = {"folder": folder.name}
    sets = defaultdict(set)
    for r in rows:
        sets[r["set"]].add(r["case"])
    models = sorted({m for r in rows for m in r.get("models", [])})
    judges = sorted({j["judge"] for j in judgments})
    out = [f"# Evaluation report: {folder.name}", "",
           f"- Case sets: " + ", ".join(f"{k} ({len(v)} cases)" for k, v in sets.items()),
           f"- Systems: {', '.join(NAMES[s] for s in systems)}; {len(rows)} runs in all",
           f"- Agent models: {', '.join(models) or 'n/a'}",
           f"- Judge models: {', '.join(judges) or 'not judged yet'}",
           "- Rates show 95% Wilson intervals in brackets: (correct/total; low–high).",
           "", "## 1. Correctness", "",
           "A positive control is right when a signal is flagged (known or possible new); a negative or "
           "confounded control when it is not. Sensitivity is the safety metric: a missed signal costs more "
           "than a false alarm. Failed runs count as wrong in 'Correct' and are left out of the signal metrics."]
    correctness(rows, systems, out, data)
    out += ["", "## 2. Are the differences real?", ""]
    significance(rows, systems, out, data)
    out += ["", "## 3. Stability across repeated runs (confidence)", "",
            "The same case run several times. Agreement between runs is used as the confidence score: "
            "if unanimous cases are right more often than split ones, split cases can be sent to a person first.", ""]
    stability(rows, systems, out, data)
    out += ["", "## 4. Robustness to how the question is asked", ""]
    robustness(rows, out, data)
    out += ["", "## 5. Faithfulness of claims", ""]
    faithfulness(arts, judgments, systems, out, data)
    out += ["", "## 6. Relevancy of the literature read", ""]
    relevancy(arts, judgments, out, data)
    out += ["", "## 7. Process: did the agents do the expected steps?", ""]
    process(arts, systems, out, data)
    out += ["", "## 8. Can the judge be trusted?", ""]
    judge_reliability(arts, judgments, human, out, data)
    out += ["", "## 9. Cost and latency", ""]
    cost(rows, judgments, systems, out, data)
    misses = [r for r in rows if r["rep"] == 0 and r["set"] in SCORED_SETS and not r["correct"]]
    if misses:
        out += ["", "## 10. Misses", ""] + _table(
            ["Case", "System", "Pair", "Expected", "Answered"],
            [[r["case"], NAMES[r["system"]], f"{r['drug']} + {r['event']}", r["expected"],
              r["classification"] or "failed: " + "; ".join(r["errors"].values())[:60]]
             for r in sorted(misses, key=lambda r: (r["case"], SYSTEMS.index(r["system"])))])
    return "\n".join(out) + "\n", data


def write_report(folder: Path) -> Path:
    md, data = build(folder)
    (folder / "report.md").write_text(md, encoding="utf-8")
    (folder / "metrics.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    return folder / "report.md"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pv-eval-report", description="Compute every metric for a results folder.")
    parser.add_argument("folder")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(f"Written: {write_report(Path(args.folder))}")


if __name__ == "__main__":
    main()
