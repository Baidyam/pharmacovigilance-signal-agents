"""Build the held-out test set from published pharmacovigilance reference sets.

Sources (OHDSI MethodEvaluation R package, Apache 2.0, data/*.rda):
- OMOP reference set (Ryan et al., Drug Safety 2013): 399 drug-outcome pairs
  for 4 outcomes, 165 positive and 234 negative controls.
- EU-ADR reference set (Coloma et al., Drug Safety 2013): 93 pairs for 10 outcomes.

Positive controls are pairs with good evidence of a causal association (most
are on the label); negative controls have no such evidence. The systems were
never tuned on these pairs, and no drug in the development set is used.

Selection, fixed by the seed so it can be rebuilt exactly:
- OMOP: for each of the 4 outcomes, 4 positive and 4 negative controls.
- EU-ADR: for 5 outcomes not in OMOP, 1 positive and 1 negative.
- Skip non-drugs, withdrawn drugs and development-set drugs; keep only drugs
  RxNorm resolves to one ingredient with a current FDA label (checked by code
  through the same MCP tools, no model).

Scoring: a positive control is answered correctly by known_signal or
possible_new_signal (a signal was flagged); a negative control by no_signal or
insufficient_evidence. This is the binary view used in signal detection research.

A second, fresh draw (--set test) uses another seed and leaves out every
drug already in the earlier sets, so it stays untouched after the held-out set
was used for error analysis.

    uv pip install pyreadr pandas
    python evals/build_heldout.py OMOP.rda EUADR.rda                               # evals/heldout.json
    python evals/build_heldout.py OMOP.rda EUADR.rda --set test --seed 7 --exclude evals/heldout.json
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import anyio

ROOT = Path(__file__).resolve().parent
SEED = 2026

# How each reference-set outcome is asked: an event the FAERS resolver knows, and synonyms for the label search
OUTCOMES = {
    "OMOP Acute Liver Failure 1": ("drug-induced liver injury",
                                   ["hepatotoxicity", "acute hepatic failure", "hepatic failure", "liver injury"]),
    "OMOP Acute myocardial Infarction  1": ("acute myocardial infarction", ["myocardial infarction"]),
    "OMOP Acute Renal Failure 1": ("acute kidney injury", ["acute renal failure", "renal failure"]),
    "HOI Upper GI #3": ("upper gastrointestinal haemorrhage",
                        ["gastrointestinal haemorrhage", "gastric ulcer haemorrhage", "duodenal ulcer haemorrhage",
                         "peptic ulcer haemorrhage"]),
    "Anaphylaxis #1": ("anaphylactic reaction", ["anaphylaxis", "anaphylactic shock"]),
    "Leukopenia Including Neutropenia and Agranulocytosis": ("agranulocytosis", ["neutropenia", "leukopenia"]),
    "OMOP Aplastic Anemia 1": ("aplastic anaemia", ["aplastic anemia", "pancytopenia"]),
    "Rhabdomyolysis #1": ("rhabdomyolysis", ["myopathy"]),
    "Stevens-Johnson Syndrome #1": ("Stevens-Johnson syndrome", ["toxic epidermal necrolysis"]),
}
OMOP_OUTCOMES = ["OMOP Acute Liver Failure 1", "OMOP Acute myocardial Infarction  1",
                 "OMOP Acute Renal Failure 1", "HOI Upper GI #3"]
EUADR_OUTCOMES = ["Anaphylaxis #1", "Leukopenia Including Neutropenia and Agranulocytosis",
                  "OMOP Aplastic Anemia 1", "Rhabdomyolysis #1", "Stevens-Johnson Syndrome #1"]

NOT_A_DRUG_OR_WITHDRAWN = {
    "amylases", "endopeptidases", "lipase", "urea", "simethicone", "vitamin a", "ferrous gluconate",
    "ferrous sulfate", "sodium phosphate, monobasic", "estrogens, conjugated (usp)", "factor viia",
    "regular insulin, human", "cosyntropin", "alatrofloxacin", "trovafloxacin", "valdecoxib", "rofecoxib",
    "pemoline", "gatifloxacin", "zalcitabine", "tetrahydrocannabinol", "benzocaine", "prilocaine",
}


def dev_ingredients() -> set[str]:
    return {"dapagliflozin", "canagliflozin", "atorvastatin", "ciprofloxacin", "amiodarone", "clozapine",
            "lisinopril", "semaglutide", "isotretinoin", "montelukast", "carbamazepine", "levofloxacin",
            "metformin", "levothyroxine", "thyroxine", "tamsulosin", "latanoprost", "amlodipine", "omeprazole",
            "apixaban", "levetiracetam", "finasteride"}


def read_rda(path: str):
    import pyreadr

    return next(iter(pyreadr.read_r(path).values()))


async def usable(toolbox, trace, drug: str, event: str) -> str | None:
    """The single ingredient RxNorm gives, if it has a current FDA label; else None."""
    norm = await toolbox.call("normalize_drug", {"name": drug}, agent="builder", trace=trace)
    if norm.status != "ok" or len(norm.data["ingredients"]) != 1:
        return None
    ingredient = norm.data["ingredients"][0]
    if ingredient in dev_ingredients():
        return None
    label = await toolbox.call("check_label_for_event", {"ingredient": ingredient, "event": event},
                               agent="builder", trace=trace)
    return None if label.status == "not_found" else ingredient


async def build(omop_path: str, euadr_path: str, seed: int = SEED, skip_drugs: frozenset[str] = frozenset(),
                prefix: str = "H") -> list[dict]:
    from pv_agents.agents.toolbox import Toolbox
    from pv_agents.agents.trace import RunTrace

    rng = random.Random(seed)
    plan = [("OMOP", read_rda(omop_path), OMOP_OUTCOMES, 4), ("EU-ADR", read_rda(euadr_path), EUADR_OUTCOMES, 1)]
    cases, used = [], set()
    trace = RunTrace("heldout", "build")
    async with Toolbox() as toolbox:
        for source, df, outcomes, per_group in plan:
            for outcome in outcomes:
                event, synonyms = OUTCOMES[outcome]
                for truth in (1, 0):
                    names = sorted(df[(df.outcomeName == outcome) & (df.groundTruth == truth)].exposureName.str.lower())
                    rng.shuffle(names)
                    taken = 0
                    for name in names:
                        if taken == per_group:
                            break
                        if name in NOT_A_DRUG_OR_WITHDRAWN:
                            continue
                        ingredient = await usable(toolbox, trace, name, event)
                        if not ingredient or ingredient in skip_drugs or (ingredient, event) in used:
                            continue
                        used.add((ingredient, event))
                        taken += 1
                        cases.append({
                            "drug": ingredient, "event": event, "synonyms": synonyms,
                            "category": "positive_control" if truth else "negative_control",
                            "expected": "known_signal" if truth else "no_signal",
                            "acceptable": ["known_signal", "possible_new_signal"] if truth
                            else ["no_signal", "insufficient_evidence"],
                            "expected_label": None,
                            "source": source, "reference_outcome": outcome.strip(), "reference_name": name,
                        })
                        print(f"{source:<6} {'+' if truth else '-'} {ingredient:<22} {event}", flush=True)
                    if taken < per_group:
                        print(f"  only {taken} usable for {outcome} / {truth}", flush=True)
    for i, c in enumerate(cases, 1):
        c["id"] = f"{prefix}{i:02d}"
    return [{"id": c.pop("id"), **c} for c in cases]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("omop")
    parser.add_argument("euadr")
    parser.add_argument("--set", default="heldout", choices=["heldout", "test"])
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--exclude", nargs="*", default=[], help="Case files whose drugs must not be reused")
    args = parser.parse_args()
    skip = frozenset(c["drug"] for f in args.exclude for c in json.loads(Path(f).read_text(encoding="utf-8"))["cases"])
    prefix = "T" if args.set == "test" else "H"
    cases = anyio.run(build, args.omop, args.euadr, args.seed, skip, prefix)
    what = ("Fresh test set, drawn after the held-out set was used for error analysis: new seed, and no drug "
            "from the development or held-out sets. Never looked at while fixing the system."
            if args.set == "test" else "Held-out test set. Never used to design or tune the system.")
    out = {
        "set": args.set,
        "description": f"{what} Drug-outcome pairs from the OMOP and EU-ADR reference sets "
                       f"(OHDSI MethodEvaluation, Apache 2.0), built by evals/build_heldout.py with seed {args.seed}.",
        "scoring": "Binary: positive controls are correct when a signal is flagged (known_signal or "
                   "possible_new_signal); negative controls when it is not (no_signal or insufficient_evidence).",
        "caveat": "The reference sets date from 2013. Labels and evidence have changed since for some pairs.",
        "cases": cases,
    }
    (ROOT / f"{args.set}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(cases)} cases written to evals/{args.set}.json")


if __name__ == "__main__":
    main()
