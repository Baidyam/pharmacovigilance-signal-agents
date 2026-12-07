"""Statistics for the evaluation. Pure functions: no model, no network.

Two views of correctness:

- **Four-class**: is the answer one of the classes a careful reviewer would
  accept? (known / possible new / no signal / insufficient evidence)
- **Binary signal detection**, the view used in pharmacovigilance method
  research: did the system flag a signal (known or possible new) when there is
  one? Sensitivity is the safety metric: a missed signal costs more than a
  false alarm.

With small samples every rate gets a 95% Wilson interval, and systems are
compared on the same cases with McNemar's exact test.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Iterable, Sequence

SIGNAL = frozenset({"known_signal", "possible_new_signal"})
# Triage view: insufficient_evidence means "a person reviews it", so it is flagged too
FLAGGED = SIGNAL | {"insufficient_evidence"}
CLASSES = ("known_signal", "possible_new_signal", "no_signal", "insufficient_evidence")


# --- Rates with confidence intervals ---------------------------------------------------


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for k successes out of n. Good for small n and rates near 0 or 1."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def rate(k: int, n: int) -> dict[str, Any]:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "value": k / n if n else math.nan, "lo": lo, "hi": hi}


def fmt_rate(r: dict[str, Any], ci: bool = True) -> str:
    """'85% (17/20; 64-95)', or 'n/a' when there is nothing to count."""
    if not r["n"]:
        return "n/a"
    text = f"{100 * r['value']:.0f}% ({r['k']}/{r['n']}"
    return text + (f"; {100 * r['lo']:.0f}–{100 * r['hi']:.0f})" if ci else ")")


# --- Classification ------------------------------------------------------------------------


def is_signal(classification: str | None) -> bool:
    return classification in SIGNAL


def binary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Signal detection metrics. Truth: the expected class is a signal.

    Runs that produced no answer are counted under 'failed' and left out of the
    confusion matrix; 'coverage' says how many runs answered.
    """
    answered = [r for r in rows if r["classification"] is not None]
    tp = sum(is_signal(r["expected"]) and is_signal(r["classification"]) for r in answered)
    fn = sum(is_signal(r["expected"]) and not is_signal(r["classification"]) for r in answered)
    fp = sum(not is_signal(r["expected"]) and is_signal(r["classification"]) for r in answered)
    tn = sum(not is_signal(r["expected"]) and not is_signal(r["classification"]) for r in answered)
    sens, spec = rate(tp, tp + fn), rate(tn, tn + fp)
    ppv, npv = rate(tp, tp + fp), rate(tn, tn + fn)
    f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    denom = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = (tp * tn - fp * fn) / denom if denom else 0.0
    balanced = (sens["value"] + spec["value"]) / 2 if sens["n"] and spec["n"] else math.nan
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "failed": len(rows) - len(answered),
            "coverage": rate(len(answered), len(rows)),
            "accuracy": rate(tp + tn, len(answered)),
            "sensitivity": sens, "specificity": spec, "ppv": ppv, "npv": npv,
            "f1": f1, "mcc": mcc, "balanced_accuracy": balanced}


def triage(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Signal detection when insufficient_evidence goes to a human reviewer.

    Sensitivity: real signals that reach a person (flagged as a signal or as
    needs review). Specificity: negatives closed without review (no_signal).
    """
    answered = [r for r in rows if r["classification"] is not None]
    pos = [r for r in answered if is_signal(r["expected"])]
    neg = [r for r in answered if not is_signal(r["expected"])]
    return {"sensitivity": rate(sum(r["classification"] in FLAGGED for r in pos), len(pos)),
            "specificity": rate(sum(r["classification"] not in FLAGGED for r in neg), len(neg)),
            "review_rate": rate(sum(r["classification"] == "insufficient_evidence" for r in answered), len(answered))}


def accuracy(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Four-class accuracy against the acceptable answers. A failed run counts as wrong."""
    return rate(sum(bool(r["correct"]) for r in rows), len(rows))


def confusion(rows: Sequence[dict[str, Any]]) -> Counter[tuple[str, str]]:
    return Counter((r["expected"], r["classification"] or "failed") for r in rows)


def per_class(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Precision, recall and F1 for each class against the expected class.

    An answer in 'acceptable' but not 'expected' still counts as that answer
    here: this table shows exactly which classes the system confuses.
    """
    out: dict[str, dict[str, Any]] = {}
    for c in CLASSES:
        tp = sum(r["expected"] == c and r["classification"] == c for r in rows)
        predicted = sum(r["classification"] == c for r in rows)
        support = sum(r["expected"] == c for r in rows)
        p = tp / predicted if predicted else math.nan
        rc = tp / support if support else math.nan
        f1 = 2 * p * rc / (p + rc) if predicted and support and (p + rc) else (0.0 if support else math.nan)
        out[c] = {"precision": p, "recall": rc, "f1": f1, "support": support, "predicted": predicted}
    supported = [v["f1"] for v in out.values() if v["support"]]
    out["macro"] = {"f1": sum(supported) / len(supported) if supported else math.nan}
    return out


# --- Comparing systems on the same cases --------------------------------------------------


def mcnemar(pairs: Iterable[tuple[bool, bool]]) -> dict[str, Any]:
    """McNemar's exact test on paired outcomes (system A correct, system B correct).

    Only the discordant cases matter: b = A right and B wrong, c = A wrong and
    B right. The two-sided p-value is from the binomial distribution.
    """
    pairs = list(pairs)
    b = sum(a and not bb for a, bb in pairs)
    c = sum(bb and not a for a, bb in pairs)
    n = b + c
    if n == 0:
        p = 1.0
    else:
        k = min(b, c)
        p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)
    return {"n": len(pairs), "a_only": b, "b_only": c, "p": p}


def paired(rows: Sequence[dict[str, Any]], a: str, b: str, rep: int = 0) -> list[tuple[bool, bool]]:
    """(a correct, b correct) for every case both systems ran in repeat `rep`."""
    by = {(r["case"], r["system"]): bool(r["correct"]) for r in rows if r.get("rep", 0) == rep}
    cases = sorted({c for c, s in by if s == a} & {c for c, s in by if s == b})
    return [(by[(c, a)], by[(c, b)]) for c in cases]


# --- Repeats: stability as a confidence signal ----------------------------------------


def consistency(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """How stable is the answer when the same case runs again?

    For each (case, system) with 2+ runs: are all answers the same? Agreement
    across runs is a practical confidence score: if the cases where every run
    agrees are right more often, it can be used to send split cases to a person.
    """
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[(r["case"], r["system"])].append(r)
    groups = {k: v for k, v in groups.items() if len(v) >= 2}
    unanimous = [v for v in groups.values() if len({r["classification"] for r in v}) == 1]
    split = [v for v in groups.values() if len({r["classification"] for r in v}) > 1]

    def majority_correct(v: list[dict[str, Any]]) -> bool:
        top, count = Counter(r["classification"] for r in v).most_common(1)[0]
        return count > len(v) / 2 and any(r["correct"] for r in v if r["classification"] == top)

    def signal_flip(v: list[dict[str, Any]]) -> bool:
        return len({is_signal(r["classification"]) for r in v if r["classification"]}) > 1

    return {
        "groups": len(groups),
        "unanimous": rate(len(unanimous), len(groups)),
        "signal_flips": rate(sum(signal_flip(v) for v in groups.values()), len(groups)),
        "majority_correct": rate(sum(majority_correct(v) for v in groups.values()), len(groups)),
        "accuracy_when_unanimous": rate(sum(v[0]["correct"] for v in unanimous), len(unanimous)),
        "accuracy_when_split": rate(sum(majority_correct(v) for v in split), len(split)),
        "split_cases": sorted(f"{k[0]}/{k[1]}" for k, v in groups.items() if v in split),
    }


# --- Agreement between two raters ----------------------------------------------------


def cohen_kappa(a: Sequence[Any], b: Sequence[Any]) -> float:
    """Cohen's kappa: agreement beyond chance. 1 is perfect, 0 is chance; above 0.6 is usually called substantial."""
    if len(a) != len(b) or not a:
        return math.nan
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return math.nan
    s = sorted(values)
    i = (len(s) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)
