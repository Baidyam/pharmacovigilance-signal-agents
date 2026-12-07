"""Turn a run into a Markdown report for a person and a JSON record for programs.

The evidence table is filled by code from the numbers copied out of the tool
results; the narrative and claims come from the writer and were checked.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pv_agents.agents.graph import RunResult
from pv_agents.agents.trace import RunTrace

DISCLAIMER = ("Screening aid for a human safety reviewer. Disproportionality, case reports and trial counts "
              "do not establish causation.")


def _ci(ci: Any) -> str:
    return f"{ci[0]:.1f} to {ci[1]:.1f}" if ci else "n/a"


def _faers(f: dict[str, Any]) -> list[str]:
    m = f["main"]
    rule = "met" if m["meets_screening_rule"] else "not met"
    ror = f"{m['ror']:.1f} (95% CI {_ci(m['ror_ci95'])})" if m["ror"] is not None else "undefined"
    lines = [f"**FAERS**: {m['reports']:,} reports, ROR {ror}, screening rule {rule}. `{m['evidence_id']}`"]
    for adj in f["adjusted"]:
        a_ror = f"{adj['ror']:.1f} ({_ci(adj['ror_ci95'])})" if adj["ror"] is not None else "undefined"
        rule = "met" if adj["meets_screening_rule"] else "not met"
        lines.append(f"  - Excluding reports with {', '.join(adj['excluded_drugs'])}: {adj['reports']:,} reports, "
                     f"ROR {a_ror}, rule {rule}. `{adj['evidence_id']}`")
    if f["top_co_reported"]:
        lines.append("  - Most co-reported: " + ", ".join(f"{n.title()} {s:.0%}" for n, s in f["top_co_reported"][:4]))
    for comp in f.get("comparators", []):
        c_ror = f"{comp['ror']:.1f} ({_ci(comp['ror_ci95'])})" if comp["ror"] is not None else "undefined"
        lines.append(f"  - Active comparator {comp['drug']}: {comp['reports']:,} reports, ROR {c_ror}. "
                     f"`{comp['evidence_id']}`")
    if f.get("confounding_by_indication", "not_applicable") != "not_applicable":
        lines.append(f"  - Confounding by indication: {f['confounding_by_indication']}")
    lines.append(f"  - Confounding by co-reported drugs: {f['confounding']}"
                 + (f" (suspected: {', '.join(f['suspected_confounders'])})" if f["suspected_confounders"] else ""))
    return lines


def _label(f: dict[str, Any]) -> list[str]:
    where = f["how_listed"].replace("_", " ")
    if f.get("match_type") not in (None, "none", "exact"):
        where += f" (label term: {', '.join(f.get('terms_matched') or [])}; {f['match_type'].replace('_', ' ')})"
    sections = f" ({', '.join(s.replace('_', ' ') for s in f['sections'])})" if f["sections"] else ""
    return [f"**Label**: {where}{sections}; label version {f['label_date'] or 'unknown'}. `{f['evidence_id']}`"]


def _literature(f: dict[str, Any]) -> list[str]:
    types = ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in sorted(f["by_type"].items(), key=lambda x: -x[1]))
    years = f" ({f['years'][0]}-{f['years'][-1]})" if f["years"] else ""
    return [f"**Literature**: {f['relevant']} relevant of {f['papers_assessed']} papers read "
            f"({f.get('pubmed_matches', 0)} PubMed matches){years}"
            + (f": {types}" if types else "") + f". Overall: {f['overall'].replace('_', ' ')}."]


def _trials(f: dict[str, Any]) -> list[str]:
    lines = [f"**Trials**: overall {f['overall'].replace('_', ' ')}."]
    for t in f["trials"]:
        if not t["matches"]:
            lines.append(f"  - {t['title'][:70]}: event not reported. `{t['evidence_id']}`")
        for m in t["matches"][:2]:
            arms = ", ".join(f"{arm[:25]} {aff}/{risk:,}" if risk else f"{arm[:25]} {aff}/?" for arm, aff, risk in m["arms"])
            lines.append(f"  - {t['title'][:60]}: {m['term']}: {arms}. `{t['evidence_id']}`")
    return lines


def evidence_sections(facts: dict[str, Any], errors: dict[str, str]) -> dict[str, list[str]]:
    """Markdown lines per source (faers, label, literature, trials), from the code-computed facts."""
    sections = {"faers": _faers, "label": _label, "literature": _literature, "trials": _trials}
    out: dict[str, list[str]] = {}
    for name, render in sections.items():
        if name in facts:
            out[name] = render(facts[name])
        elif name in errors:
            out[name] = [f"**{name.title()}**: not available ({errors[name]})"]
    return out


def evidence_index(run: RunResult) -> dict[str, dict[str, Any]]:
    """What each evidence ID is, so a reader can see what a claim rests on."""
    out: dict[str, dict[str, Any]] = {}
    for eid, records in run.evidence.items.items():
        e = records[-1]
        data = e.data if isinstance(e.data, dict) else {}
        url = (f"https://pubmed.ncbi.nlm.nih.gov/{data['pmid']}/" if data.get("pmid")
               else f"https://clinicaltrials.gov/study/{data['nct_id']}" if data.get("nct_id") else "")
        out[eid] = {"tool": e.tool, "summary": e.summary, "source": e.source, "data_as_of": e.data_as_of,
                    "title": data.get("title") or "", "url": url}
    return out


def save_run(run: RunResult, trace: RunTrace, folder: Path | None = None) -> Path:
    """Save the trace (.jsonl), the report (.md) and the record (.json); returns the .json path."""
    totals = trace.totals()
    path = trace.save(folder)
    path.with_suffix(".md").write_text(to_markdown(run, totals), encoding="utf-8")
    path.with_suffix(".json").write_text(to_json(run, totals), encoding="utf-8")
    return path.with_suffix(".json")


def to_markdown(run: RunResult, totals: dict[str, Any] | None = None) -> str:
    case = run.case
    out = [f"# Signal assessment: {case.ingredient or case.drug} + {case.event}", ""]
    if run.stop_reason:
        return "\n".join(out + [f"**Stopped:** {run.stop_reason}", ""])

    a = run.assessment
    if a:
        shown = a.classification.replace("_", " ").upper()
        if a.classification == "insufficient_evidence":
            shown += ": NEEDS HUMAN REVIEW"
        out += [f"**Classification: {shown}**  ",
                f"Label status: {a.label_status.replace('_', ' ')}", "", run.draft.rationale if run.draft else "", ""]
    else:
        out += ["**No assessment:** the report writer did not finish. Evidence gathered so far is below.", ""]

    out += ["## Evidence", ""]
    for lines in evidence_sections(run.facts, run.errors).values():
        out += lines
    out.append("")

    if a:
        out += ["## Claims", ""]
        out += [f"{i}. {c.text} " + " ".join(f"`{e}`" for e in c.evidence_ids) for i, c in enumerate(a.claims, 1)]
        out += ["", "## Limitations", ""] + [f"- {x}" for x in a.limitations]
        out += ["", "## Recommended next step", "", a.recommended_next_step]
    if run.reviews:
        last = run.reviews[-1]
        rounds = len(run.drafts) - 1
        out += ["", "## Critic review", "",
                f"Final verdict: **{last['verdict']}** after {rounds} revision(s). {last.get('summary', '')}"]
        open_issues = [i for i in last.get("issues", []) if last["verdict"] == "revise" and i["severity"] == "must_fix"]
        if open_issues:
            out += ["", "Unresolved issues (revision limit reached):"]
            out += [f"- {i['claim_id'] or 'overall'} ({i['kind']}): {i['problem']}" for i in open_issues]
        minor = [i for i in last.get("issues", []) if i.get("severity") == "minor"]
        if minor:
            out += ["", "Minor points:"] + [f"- {i['claim_id'] or 'overall'}: {i['problem']}" for i in minor]
        fixed = [i for r in run.reviews[:-1] for i in r.get("issues", []) if i.get("severity") == "must_fix"]
        if fixed:
            out += ["", "Fixed after review:"] + [f"- {i['claim_id'] or 'overall'} ({i['kind']}): {i['problem']}"
                                                 for i in fixed]
    if run.notes:
        out += ["", "## Notes", ""] + [f"- {n}" for n in run.notes]
    if run.errors:
        out += ["", "## Incomplete", ""] + [f"- {k}: {v}" for k, v in run.errors.items()]
    if totals:
        out += ["", f"_Run: {totals['seconds']}s, {totals['llm_calls']} model calls, {totals['tool_calls']} tool calls, "
                    f"{totals['input_tokens'] + totals['output_tokens']:,} tokens, ${totals['cost_usd']:.4f}; "
                    f"models: {', '.join(totals['models'])}._"]
    out += ["", f"_{DISCLAIMER}_", ""]
    return "\n".join(out)


def to_json(run: RunResult, totals: dict[str, Any] | None = None) -> str:
    return json.dumps({
        "case": run.case.model_dump(),
        "stop_reason": run.stop_reason,
        "assessment": run.assessment.model_dump() if run.assessment else None,
        "rationale": run.draft.rationale if run.draft else None,
        "findings": run.findings,
        "facts": run.facts,
        "errors": run.errors,
        "notes": run.notes,
        "system": run.system,
        "drafts": run.drafts,
        "reviews": run.reviews,
        "evidence_ids": sorted(run.evidence.ids()),
        "evidence": evidence_index(run),
        "totals": totals,
    }, indent=2, default=str)
