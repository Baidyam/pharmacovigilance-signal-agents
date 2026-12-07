"""Checks done by code on a saved run: numbers in claims, and the process the agents followed.

Code checks are exact, free and unbiased, so they come before the LLM judge.
The judge is for what code cannot read: whether a sentence means what the
evidence says.
"""

from __future__ import annotations

import json
import re
from typing import Any

# A number as written in a claim: 1,234 / 12 / 3.45 / 45%
NUMBER = re.compile(r"(?<![\w.\-])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s?%)?(?![\w])")
# Numbers inside evidence text, any format
ANY_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?")


def _numbers_in_claim(text: str) -> list[dict[str, Any]]:
    found = []
    for m in NUMBER.finditer(text):
        whole, frac, pct = m.group(1), m.group(2) or "", m.group(3)
        after = text[m.end():m.end() + 8]
        if pct and whole == "95" and not frac and "CI" in after.upper() + text[m.end():m.end() + 25].upper():
            continue  # "95% CI" is the interval's level, not a result
        found.append({"raw": m.group(0).strip(), "value": float(whole.replace(",", "") + frac),
                      "decimals": len(frac) - 1 if frac else 0, "percent": bool(pct)})
    return found


def _pool(texts: list[str]) -> list[float]:
    values = []
    for t in texts:
        for m in ANY_NUMBER.finditer(t.replace(",", "")):
            try:
                values.append(float(m.group(0)))
            except ValueError:
                pass
    return values


def _supported(num: dict[str, Any], pool: list[float]) -> bool:
    """Is the claim's number in the evidence, allowing for how many decimals it was written with?"""
    tol = 0.5 * 10 ** -num["decimals"] + 1e-9
    candidates = [num["value"]]
    if num["percent"]:
        candidates.append(num["value"] / 100)  # 45% may be stored as a share, 0.45
        tol_share = tol / 100
        return any(abs(v - candidates[0]) <= tol for v in pool) or any(abs(v - candidates[1]) <= tol_share for v in pool)
    return any(abs(v - num["value"]) <= tol for v in pool)


def numeric_check(art: dict[str, Any]) -> dict[str, Any]:
    """Every number in every claim must appear in the evidence it cites, or in the facts code computed from it."""
    facts_text = json.dumps(art.get("facts") or {}, default=str)
    per_claim = []
    for claim in art.get("claims", []):
        texts = [facts_text]
        for eid in claim["evidence_ids"]:
            ev = art["evidence"].get(eid)
            if ev:
                texts += [ev["summary"], ev["data"]]
        pool = _pool(texts)
        nums = _numbers_in_claim(claim["text"])
        bad = [n["raw"] for n in nums if not _supported(n, pool)]
        per_claim.append({"claim_id": claim["id"], "numbers": len(nums), "unsupported": bad})
    return {
        "claims": len(per_claim),
        "claims_with_numbers": sum(c["numbers"] > 0 for c in per_claim),
        "numbers": sum(c["numbers"] for c in per_claim),
        "unsupported_numbers": sum(len(c["unsupported"]) for c in per_claim),
        "claims_with_unsupported": sum(bool(c["unsupported"]) for c in per_claim),
        "details": [c for c in per_claim if c["unsupported"]],
    }


# --- Process: did the system do the steps a safety reviewer would expect? ----------------


def _norm(term: str) -> str:
    """Spelling-insensitive form: British/US spelling, apostrophes, hyphens and spaces do not matter."""
    t = term.lower().replace("'s", "s").replace("ae", "e").replace("oe", "e")
    t = re.sub(r"is(ing|ation|ed)\b", r"iz\1", t)
    return re.sub(r"[^a-z0-9]", "", t)


def process_checks(art: dict[str, Any]) -> dict[str, bool | None]:
    """Each check is True (done), False (not done) or None (did not apply to this run)."""
    log = art.get("tool_log", [])
    if art.get("classification") is None:
        return {}
    tools = {e["tool"] for e in log}
    ingredient = ((art.get("normalized") or {}).get("ingredient") or "").lower()
    faers = [e for e in log if e["tool"] == "faers_disproportionality"]
    main = [e for e in faers if not e["excluded"] and (e["substance"] or "").lower() == ingredient]
    rule_met = any(e["meets_rule"] for e in main)
    confounding_checked = any(e["excluded"] for e in faers) or "faers_co_reported_drugs" in tools
    comparator = any((e["substance"] or "").lower() not in ("", ingredient) for e in faers)

    given = {_norm(t) for t in [art["given"]["event"], *art["given"]["synonyms"],
                                (art.get("normalized") or {}).get("event_term") or ""] if t}
    listed = [e for e in log if e["tool"] == "check_label_for_event" and e.get("status") == "listed"]
    on_given_terms = any(_norm(t) in given for e in listed for t in e["matched"])

    return {
        "all_four_sources": {"faers_disproportionality", "check_label_for_event", "search_literature",
                             "search_clinical_trials"} <= tools,
        "confounding_checked_when_rule_met": confounding_checked if rule_met else None,
        "active_comparator_run": comparator if rule_met else None,
        # Said "on the label" while the label matched only terms the agent added itself
        "label_match_on_given_terms": on_given_terms if art.get("label_status") == "listed" else None,
    }
