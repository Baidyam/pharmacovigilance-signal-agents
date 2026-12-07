"""What each evaluation run leaves behind for the later checks.

The scoring row in results.jsonl says whether the answer was right. The
artifact keeps what the checks need afterwards, without running anything
again: the claims, the evidence each claim cites, the papers the Literature
Agent read, and a compact log of every tool result.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pv_agents.agents.graph import RunResult

EVIDENCE_CHARS = 4000  # enough for the judge to read a FAERS result, a label snippet or an abstract


def _compact(data: Any, limit: int = EVIDENCE_CHARS) -> str:
    text = json.dumps(data, default=str, separators=(",", ":"))
    return text if len(text) <= limit else text[:limit] + " [cut]"


def _tool_log(result: RunResult) -> list[dict[str, Any]]:
    """One small record per tool result: enough to check the process, not the full data."""
    log = []
    for tool, request, data in result.evidence.results:
        d = data if isinstance(data, dict) else {}
        entry: dict[str, Any] = {"tool": tool, "request": request}
        if tool == "faers_disproportionality":
            counts, stats = d.get("counts", {}), d.get("stats", {})
            entry |= {"substance": counts.get("substance"), "excluded": counts.get("excluded_drugs", []),
                      "meets_rule": stats.get("meets_evans_criteria"), "ror": stats.get("ror")}
        elif tool == "check_label_for_event":
            entry |= {"status": d.get("status"), "matched": sorted({m.get("term") for m in d.get("matches", [])})}
        elif tool == "search_literature":
            entry |= {"papers": len(d.get("papers", [])), "total": d.get("total_count")}
        log.append(entry)
    return log


def build(case: dict[str, Any], system: str, rep: int, result: RunResult | None) -> dict[str, Any]:
    art: dict[str, Any] = {"case": case["id"], "system": system, "rep": rep, "set": case.get("set"),
                           "given": {"drug": case["drug"], "event": case["event"], "synonyms": case.get("synonyms", [])}}
    if result is None:
        return art | {"classification": None, "claims": [], "evidence": {}, "tool_log": []}
    a = result.assessment
    claims = [c.model_dump() for c in a.claims] if a else []
    cited = {e for c in claims for e in c["evidence_ids"]}
    papers = {e for e in result.evidence.ids() if e.startswith("pmid-")}
    evidence = {}
    for eid in sorted(cited | papers):
        ev = result.evidence.latest(eid)
        if ev:
            evidence[eid] = {"tool": ev.tool, "summary": ev.summary, "data": _compact(ev.data)}
    return art | {
        "normalized": {"ingredient": result.case.ingredient, "event_term": result.case.event_term},
        "classification": a.classification if a else None,
        "label_status": a.label_status if a else None,
        "rationale": result.draft.rationale if result.draft else None,
        "claims": claims,
        "evidence": evidence,
        "facts": result.facts,
        "label_finding": result.findings.get("label"),
        "literature_papers": (result.findings.get("literature") or {}).get("papers", []),
        "tool_log": _tool_log(result),
        "errors": result.errors,
        "stop_reason": result.stop_reason,
    }


def path_for(folder: Path, case_id: str, system: str, rep: int) -> Path:
    return folder / "artifacts" / f"{case_id}__{system}__r{rep}.json"


def save(folder: Path, art: dict[str, Any]) -> None:
    p = path_for(folder, art["case"], art["system"], art["rep"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(art, indent=1, default=str), encoding="utf-8")


def load_all(folder: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder / "artifacts").glob("*.json"))]
