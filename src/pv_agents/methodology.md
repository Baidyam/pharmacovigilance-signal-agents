# Methodology and limitations

Read this before interpreting any result from the pv-signal tools.

## Evidence IDs

Every result carries an `evidence_id`. Cite it next to each claim that depends on it.

| Prefix | Source | Example |
|---|---|---|
| `faers-` | FAERS counts and statistics (openFDA) | `faers-dapagliflozin-fournier-s-gangrene` |
| `label-` | One version of a drug label (openFDA SPL set ID) | `label-72ad22ae-efe6-4cd6-a302-98aaee423d69` |
| `pmid-` | One PubMed article | `pmid-30604507` |
| `nct-` | One ClinicalTrials.gov study | `nct-NCT01730534` |

## Disproportionality (FAERS)

For a drug and an event, FAERS reports form a 2x2 table:

|  | event | other events |
|---|---|---|
| drug | a | b |
| other drugs | c | d |

- PRR = [a / (a + b)] / [c / (c + d)]
- ROR = (a x d) / (b x c)
- 95% confidence intervals use the log-normal approximation.
- Chi-square is Yates-corrected, 1 degree of freedom.
- **Screening rule (Evans et al., 2001):** PRR >= 2, chi-square >= 4 and at least 3 cases.
- With fewer than 3 cases the pair is never a signal, however large the ratio.
- If a cell is zero, 0.5 is added to every cell and the result says so.

All statistics are computed in code. Do not recompute or adjust them.

## What FAERS cannot tell you

- **Not causation.** Disproportionality means an event is reported more often with this drug than with others. It does not show that the drug causes the event.
- **Not incidence.** There is no count of people taking the drug, so no rate can be calculated.
- **Duplicates.** openFDA does not deduplicate reports; one case may be counted more than once.
- **Drug role.** A report counts for a drug whether it was the suspect or a concomitant drug.
- **Confounding.** Drugs prescribed to the same patients share their events. Example: atorvastatin meets the screening rule for Fournier's gangrene, most likely because statins are co-prescribed with SGLT2 inhibitors in diabetes.
- **Reporting biases.** Publicity, label changes and litigation can raise reporting for a drug (stimulated reporting).
- **Harmonized reports only.** Drugs are matched through openFDA's substance name, which only exists on reports openFDA linked to a product.

## Labels

- The tool prefers the originator's current label: single ingredient, NDA, original packager, brand name.
- "listed" means the event or a synonym appears in a safety section (boxed warning, contraindications, warnings and precautions, adverse reactions). Read the snippet: a mention is not always a warning.
- "not_listed" only means no match for the terms searched. Try synonyms before concluding the event is new.

## Literature

- PubMed search matches titles and abstracts only.
- Case reports show that events happen, not how often or why.

## Clinical trials

- Only trials with posted results have adverse event tables.
- Non-serious ("other") events are listed only above a frequency threshold, often 5%. A missing term is not a zero.
- Trials are usually too small to detect rare events. Zero cases in a trial does not rule a rare event out.
- Trials have a comparator arm and a known number at risk, which FAERS lacks.

## How to word conclusions

- Say "is reported more often with" or "is associated with", never "causes".
- With fewer than 3 FAERS cases, or conflicting sources, say the evidence is insufficient.
- Recommend follow-up by a human safety reviewer; do not assert causality.
