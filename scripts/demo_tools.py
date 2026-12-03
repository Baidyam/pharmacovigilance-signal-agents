"""Run every tool for one drug-event pair, with no model involved.

    python scripts/demo_tools.py "Farxiga" "Fournier's gangrene"
"""

from __future__ import annotations

import argparse
import sys

from pv_agents.tools.faers import get_faers_counts, resolve_event_term
from pv_agents.tools.label import find_event_in_label, get_label
from pv_agents.tools.pubmed import build_query, fetch_abstracts, search_pubmed
from pv_agents.tools.rxnorm import normalize_drug
from pv_agents.tools.stats import compute_disproportionality
from pv_agents.tools.trials import get_trial_adverse_events, search_trials


def fmt_ci(ci: tuple[float, float] | None) -> str:
    return f"{ci[0]:.2f} to {ci[1]:.2f}" if ci else "n/a"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("drug")
    parser.add_argument("event")
    parser.add_argument("--synonym", action="append", default=[], help="extra label search term (repeatable)")
    args = parser.parse_args()

    print(f"\n1. Normalize drug: {args.drug!r}")
    drug = normalize_drug(args.drug)
    print(f"   {drug.method} match -> {drug.matched_name} (RxCUI {drug.rxcui}); ingredients: {drug.ingredients}")
    if not drug.ingredients:
        print("   No ingredient found; stopping.")
        return 1
    if len(drug.ingredients) > 1:
        print("   Combination product: using the first ingredient for this demo.")
    ingredient = drug.ingredients[0]

    print(f"\n2. Resolve event: {args.event!r}")
    event = resolve_event_term(args.event)
    print(f"   exact FAERS term: {event.term} ({event.reports:,} reports)")
    print(f"   related terms: {[f'{c.term} ({c.reports})' for c in event.candidates[:5]]}")
    if event.term is None:
        print("   No exact term; pick one of the related terms and rerun.")
        return 1

    print("\n3. FAERS counts (openFDA)")
    counts = get_faers_counts(ingredient, event.term)
    t = counts.table
    print(f"   [{counts.evidence_id}]")
    print(f"                    {event.term[:22]:>22}   other events")
    print(f"   {ingredient[:16]:<16} {t.a:>22,}   {t.b:>12,}")
    print(f"   {'other drugs':<16} {t.c:>22,}   {t.d:>12,}")

    print("\n4. Disproportionality (computed in Python)")
    stats = compute_disproportionality(t)
    if stats.prr is not None:
        print(f"   PRR {stats.prr:.2f} (95% CI {fmt_ci(stats.prr_ci95)})")
        print(f"   ROR {stats.ror:.2f} (95% CI {fmt_ci(stats.ror_ci95)})")
    print(f"   chi-square (Yates) {stats.chi_square_yates:.1f}" if stats.chi_square_yates is not None else "")
    print(f"   meets Evans criteria: {stats.meets_evans_criteria}; ROR lower CI > 1: {stats.ror_lower_ci_above_1}")
    for note in stats.notes:
        print(f"   note: {note}")

    for sex in ("male", "female"):
        sub = compute_disproportionality(get_faers_counts(ingredient, event.term, sex=sex).table)
        ror = f"{sub.ror:.2f} (95% CI {fmt_ci(sub.ror_ci95)})" if sub.ror else "n/a"
        print(f"   {sex:<6} subgroup: a={sub.table.a:,}, ROR {ror}")

    print("\n5. Drug label (openFDA)")
    label = get_label(ingredient, brand=drug.matched_name)
    if label:
        print(f"   {label.brand_names} by {label.manufacturer}, version {label.effective_time} [{label.evidence_id}]")
    evidence = find_event_in_label(label, args.event, synonyms=args.synonym)
    print(f"   status: {evidence.status.upper()}")
    for m in evidence.matches:
        print(f"   - {m.section} (matched {m.term!r}): ...{m.snippet[:220]}...")

    print("\n6. PubMed")
    query = build_query(ingredient, args.event)
    search = search_pubmed(query, max_results=5)
    print(f"   query: {query}")
    print(f"   {search.total_count} papers; top {len(search.pmids)}:")
    for paper in fetch_abstracts(search.pmids):
        print(f"   - PMID {paper.pmid} ({paper.year}, {', '.join(paper.publication_types[:2])}): {paper.title[:90]}")

    print("\n7. ClinicalTrials.gov")
    trials = search_trials(ingredient, max_results=3)
    print(f"   {trials.total_count} trials with posted results; largest:")
    terms = [args.event] + args.synonym
    for trial in trials.trials:
        print(f"   - {trial.nct_id} ({', '.join(trial.phases) or 'no phase'}, n={trial.enrollment}): {trial.title[:70]}")
        ae = get_trial_adverse_events(trial.nct_id, terms=terms)
        for row in ae.matches if ae else []:
            arms = ", ".join(f"{a.arm} {a.affected}/{a.at_risk}" for a in row.arms)
            print(f"       {row.term} ({row.seriousness}): {arms}")

    print("\nDone. Every number above came from a tool; no model was involved.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
