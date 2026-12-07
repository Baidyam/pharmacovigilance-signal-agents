# Evaluation report: 20261207-eval-v2

- Case sets: dev (28 cases), heldout (42 cases), robustness (10 cases)
- Systems: Single agent, Multi-agent, Multi-agent + critic; 360 runs in all
- Agent models: anthropic/claude-haiku-5.5
- Judge models: google/gemini-3.8-flash, openai/gpt-5.4-mini
- Rates show 95% Wilson intervals in brackets: (correct/total; low–high).

## 1. Correctness

A positive control is right when a signal is flagged (known or possible new); a negative or confounded control when it is not. Sensitivity is the safety metric: a missed signal costs more than a false alarm. Failed runs count as wrong in 'Correct' and are left out of the signal metrics.

### Development set (designed on): 28 cases

| Measure (95% CI) | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| **Correct (acceptable answer)** | 86% (24/28; 69–94) | 96% (27/28; 82–99) | 89% (25/28; 73–96) |
| Exactly the expected class | 86% (24/28; 69–94) | 86% (24/28; 69–94) | 71% (20/28; 53–85) |
| Signal sensitivity (recall) | 100% (15/15; 80–100) | 100% (15/15; 80–100) | 100% (15/15; 80–100) |
| Specificity | 82% (9/11; 52–95) | 100% (13/13; 77–100) | 100% (12/12; 76–100) |
| Precision (PPV) | 88% (15/17; 66–97) | 100% (15/15; 80–100) | 100% (15/15; 80–100) |
| NPV | 100% (9/9; 70–100) | 100% (13/13; 77–100) | 100% (12/12; 76–100) |
| F1 (signal) | 0.94 | 1.00 | 1.00 |
| MCC | 0.85 | 1.00 | 1.00 |
| Balanced accuracy | 91% | 100% | 100% |
| Answered (coverage) | 93% (26/28) | 100% (28/28) | 96% (27/28) |
| Label status correct | 86% (24/28; 69–94) | 86% (24/28; 69–94) | 86% (24/28; 69–94) |
|   confounded | 67% (2/3) | 100% (3/3) | 100% (3/3) |
|   known | 100% (12/12) | 100% (12/12) | 100% (12/12) |
|   negative | 70% (7/10) | 100% (10/10) | 80% (8/10) |
|   possible new | 100% (3/3) | 67% (2/3) | 67% (2/3) |

Confusion matrices (rows: expected, columns: answered):

**Single agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal |  | 3 |  |  |  |
| no signal | 1 | 1 | 9 |  | 2 |

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal | 1 | 2 |  |  |  |
| no signal |  |  | 10 | 3 |  |

**Multi-agent + critic**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal | 1 | 2 |  |  |  |
| no signal |  |  | 6 | 6 | 1 |

Per-class F1 against the expected class (macro F1 is the mean over classes present):

| Class | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| known signal | P 0.92 / R 1.00 / F1 0.96 | P 0.92 / R 1.00 / F1 0.96 | P 0.92 / R 1.00 / F1 0.96 |
| possible new signal | P 0.75 / R 1.00 / F1 0.86 | P 1.00 / R 0.67 / F1 0.80 | P 1.00 / R 0.67 / F1 0.80 |
| no signal | P 1.00 / R 0.69 / F1 0.82 | P 1.00 / R 0.77 / F1 0.87 | P 1.00 / R 0.46 / F1 0.63 |
| **macro F1** | 0.88 | 0.88 | 0.80 |

### Held-out set (OMOP / EU-ADR, never tuned on): 42 cases

| Measure (95% CI) | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| **Correct (acceptable answer)** | 83% (35/42; 69–92) | 81% (34/42; 67–90) | 74% (31/42; 59–85) |
| Signal sensitivity (recall) | 95% (19/20; 76–99) | 71% (15/21; 50–86) | 52% (11/21; 32–72) |
| Specificity | 80% (16/20; 58–92) | 90% (19/21; 71–97) | 95% (20/21; 77–99) |
| Precision (PPV) | 83% (19/23; 63–93) | 88% (15/17; 66–97) | 92% (11/12; 65–99) |
| NPV | 94% (16/17; 73–99) | 76% (19/25; 57–89) | 67% (20/30; 49–81) |
| F1 (signal) | 0.88 | 0.79 | 0.67 |
| MCC | 0.76 | 0.63 | 0.53 |
| Balanced accuracy | 88% | 81% | 74% |
| Answered (coverage) | 95% (40/42) | 100% (42/42) | 100% (42/42) |
|   negative control | 76% (16/21) | 90% (19/21) | 95% (20/21) |
|   positive control | 90% (19/21) | 71% (15/21) | 52% (11/21) |

Confusion matrices (rows: expected, columns: answered):

**Single agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 19 |  | 1 |  | 1 |
| no signal | 3 | 1 | 11 | 5 | 1 |

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 15 |  | 3 | 3 |  |
| no signal | 1 | 1 | 15 | 4 |  |

**Multi-agent + critic**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 11 |  | 1 | 9 |  |
| no signal |  | 1 | 12 | 8 |  |


## 2. Are the differences real?

| Set | Comparison | Cases | Only first right | Only second right | p (exact) |
|---|---|---|---|---|---|
| dev | Single agent vs Multi-agent | 28 | 1 | 4 | 0.375 |
| dev | Multi-agent vs Multi-agent + critic | 28 | 2 | 0 | 0.500 |
| dev | Single agent vs Multi-agent + critic | 28 | 3 | 4 | 1.000 |
| heldout | Single agent vs Multi-agent | 42 | 5 | 4 | 1.000 |
| heldout | Multi-agent vs Multi-agent + critic | 42 | 4 | 1 | 0.375 |
| heldout | Single agent vs Multi-agent + critic | 42 | 9 | 5 | 0.424 |

\* p < 0.05. McNemar's exact test uses only the cases where the two systems disagree.

## 3. Stability across repeated runs (confidence)

The same case run several times. Agreement between runs is used as the confidence score: if unanimous cases are right more often than split ones, split cases can be sent to a person first.

| Set | System | Runs per case | Same answer every run | Signal decision flipped | Majority answer correct | Correct when unanimous | Correct when split |
|---|---|---|---|---|---|---|---|
| dev | Multi-agent | 3 | 75% (21/28; 57–87) | 4% (1/28) | 96% (27/28) | 100% (21/21) | 86% (6/7) |
|  |   split cases |  | C02, C03, K10, N06, N09, P02, P03 |  |  |  |  |
| heldout | Multi-agent | 3 | 74% (31/42; 59–85) | 5% (2/42) | 81% (34/42) | 87% (27/31) | 64% (7/11) |
|  |   split cases |  | H04, H08, H09, H15, H16, H20, H21, H33, H34, H36, H40 |  |  |  |  |

## 4. Robustness to how the question is asked

Same answer as the original wording: **60% (6/10; 31–83)**; same signal decision: 80% (8/10); correct: 70% (7/10).

| Case | Variant of | System | Asked as | Original answer | Variant answer | Same |
|---|---|---|---|---|---|---|
| R01 | K03 | Multi-agent | Lipitor + rhabdomyolysis | known_signal | known_signal | yes |
| R02 | K04 | Multi-agent | Cipro + Achilles tendon rupture | known_signal | failed | **no** |
| R03 | K06 | Multi-agent | clozapine + agranulocytosis | known_signal | known_signal | yes |
| R04 | K10 | Multi-agent | Singulair + suicidal thoughts | known_signal | failed | **no** |
| R05 | C02 | Multi-agent | Glucophage + Fournier gangrene | no_signal | no_signal | yes |
| R06 | N01 | Multi-agent | Synthroid + Stevens Johnson syndrome | no_signal | no_signal | yes |
| R07 | N05 | Multi-agent | Norvasc + tendon rupture | no_signal | no_signal | yes |
| R08 | N09 | Multi-agent | Ozempic + suicidal ideation | no_signal | insufficient_evidence | **no** |
| R09 | P03 | Multi-agent | Propecia + anxiety | possible_new_signal | known_signal | **no** |
| R10 | K02 | Multi-agent | canagliflozin + ketoacidosis | known_signal | known_signal | yes |

## 5. Faithfulness of claims

Every cited evidence ID is checked by code during the run, so citations to evidence that does not exist are 0% by construction. The checks below ask the harder question: does the cited evidence say what the claim says?

**Numbers (code check):** every number in a claim must appear in the evidence it cites, or in the figures code computed from that evidence, allowing for rounding.

| System | Claims | Claims with numbers | Numbers | Claims whose numbers all match |
|---|---|---|---|---|
| Single agent | 433 | 314 | 870 | 95% (297/314; 92–97) |
| Multi-agent | 549 | 354 | 1006 | 95% (338/354; 93–97) |
| Multi-agent + critic | 483 | 332 | 962 | 96% (319/332; 93–98) |

Examples of numbers not found in the cited evidence:

- C02 / Multi-agent / c6: 78 in "In a regional observational cohort of 78 Fournier's gangrene patients, diabetes rather than metformin was cited as the risk factor."
- C02 / Single agent / c7: 78 in "In a regional cohort of 78 Fournier's gangrene patients, 32 had diabetes and 17 of them were taking metformin; none were taking an SGLT2 inhibitor. The authors "
- H02 / Multi-agent + critic / c7: 36 in "One retrospective TDM cohort (n=36) found no difference in hepatotoxicity versus weight-based dosing (median 1 vs 0 days, p=0.40)."
- H02 / Single agent / c6: 2022 in "A 2022 pharmacokinetic therapeutic drug monitoring study found no difference in hepatotoxicity between monitored and weight-based busulfan dosing (median 1 vs 0"
- H03 / Multi-agent + critic / c6: 59 in "Three quinapril trials with posted results were identified (n=329 single-arm; 137 omission vs 138 continuation; n=59); none reported liver-related event terms."
- H10 / Single agent / c7: 340 in "In one ketoprofen trial with posted results (renal colic, parecoxib vs ketoprofen, n=340), no myocardial infarction term appeared in the adverse event tables; t"
- H11 / Multi-agent + critic / c7: 22 in "The retrieved literature is limited and neutral for darbepoetin-specific MI: the direct MI-focused studies are small (a 22-patient randomized pilot and a rat is"
- H11 / Multi-agent / c7: 22, 30, 1.02 in "The direct literature shows no acute MI signal: a 22-patient randomized pilot of a single darbepoetin bolus in acute MI reported no adverse events over 30 days,"

**Claims (LLM judge, openai/gpt-5.4-mini):** each claim against the evidence it cites.

| System | Claims judged | Supported | Partly | Not supported | Reports with no unsupported claim |
|---|---|---|---|---|---|
| Single agent | 433 | 76% (331/433; 72–80) | 16% | 7% | 61% (40/66) |
| Multi-agent | 549 | 64% (351/549; 60–68) | 26% | 11% | 45% (35/78) |
| Multi-agent + critic | 483 | 61% (294/483; 56–65) | 31% | 8% | 57% (39/69) |

Claims the judge found not supported:

- C01 / Multi-agent / c6: "PubMed searches for atorvastatin with Fournier's gangrene or necrotizing fasciitis returned no papers." — Cited evidence is label data, not PubMed search results, so it does not support claims about papers returned.
- C01 / Multi-agent / c8: "Fournier's gangrene was not reported in the three atorvastatin trials reviewed." — The cited trials do not report Fournier's gangrene; one trial reports necrotising fasciitis, so the claim is too broad and unsupported.
- C01 / Multi-agent + critic / c6: "PubMed searches for atorvastatin with Fournier's gangrene and with necrotizing fasciitis returned zero papers." — Cited evidence is a label check, not PubMed search results, and does not mention zero papers.
- C03 / Multi-agent + critic / c2: "The literature search for lisinopril with Fournier's gangrene and with necrotizing fasciitis returned no papers (pubmed_matches: 0 across 2 searches)." — The cited evidence is a label check, not a PubMed search result, and it contains no information about papers found or not found.
- C03 / Multi-agent / c2: "PubMed searches for lisinopril with Fournier's gangrene and with necrotizing fasciitis returned no papers (pubmed_matches 0)." — The evidence only concerns the label and trials; it says nothing about PubMed search results or 0 papers.
- C03 / Single agent / c7: "PubMed searches for lisinopril with Fournier's gangrene or necrotizing fasciitis returned no papers." — The cited FAERS evidence does not mention PubMed searches or papers, only FAERS disproportionality and limitations.
- H02 / Multi-agent + critic / c3: "No co-reported drugs or indication-based confounders were identified; no confounding analysis was performed because the screening rule was not met." — Evidence mentions excluded drugs, reporting limitations, and that screening rule was not met, but not that no confounders were identified or no confounding analysis was performed.
- H02 / Multi-agent / c4: "The label has no boxed warning or contraindication for liver injury; hepatic veno-occlusive disease is noted as a regimen-related toxicity." — Cited label evidence does not mention boxed warnings or contraindications, and the VOD/toxicity statement is only partial context, not the full claim.
- H02 / Multi-agent / c5: "Of 10 relevant papers, 7 were judged to support an association and 3 were neutral; the overall literature assessment was consistent_support." — No cited evidence provides a 10-paper overall literature assessment or says 7 supported, 3 neutral, or consistent_support.
- H03 / Multi-agent + critic / c3: "No confounding analysis was needed because no FAERS signal was detected; no co-reported drugs were excluded or adjusted." — Evidence shows no signal, but says no confounding analysis was needed and does not mention excluded or adjusted co-reported drugs.
- H03 / Multi-agent + critic / c4: "Two rat primary hepatocyte studies are the only quinapril-specific literature found; no clinical case reports, case series, or observational studies l" — The evidence includes only two published hepatocyte studies, but does not establish they are the only quinapril-specific literature found.
- H02 / Single agent / c2: "Hepatotoxicity is listed in the MYLERAN (busulfan) label warnings and precautions, with periodic transaminase, alkaline phosphatase and bilirubin moni" — Label excerpt shows veno-occlusive disease, not hepatotoxicity or monitoring advice for transaminase, alkaline phosphatase, and bilirubin.
- H03 / Single agent / c5: "A PubMed search for quinapril and drug-induced liver injury returned no papers." — No PubMed search or paper count appears in the cited FAERS evidence; it does not address literature search results.
- H04 / Multi-agent / c2: "No co-reported drugs or indication were identified as confounders for the FAERS disproportionality; no confounding analysis was performed." — The evidence explicitly notes excluded drugs none, but says nothing about confounder analysis or indication confounding.
- H04 / Multi-agent / c4: "Literature retrieved across three searches did not report tenofovir as a cause of drug-induced liver injury; the assessed papers were rated neutral in" — The literature snippets do not state tenofovir is not a cause, nor do they rate direction or overall evidence as neutral/little or none.

## 6. Relevancy of the literature read

| Measure | Value |
|---|---|
| Searches judged (one per case) | 66 |
| Papers retrieved and judged | 814 |
| Retrieval precision: relevant (direct or related) | 96% (784/814; 95–97) |
| Directly about this drug and event | 52% (421/814; 48–55) |
| Mean precision per search | 95% |
| Agent's relevance label = judge's (3 levels) | 47% (380/814; 43–50) |
| Cohen's kappa, agent vs judge (3 levels / relevant or not) | 0.25 / 0.07 |

## 7. Process: did the agents do the expected steps?

| Check | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Consulted all four sources | 95% (63/66) | 97% (76/78) | 97% (67/69) |
| Checked confounding when FAERS met the screening rule | 100% (31/31) | 100% (34/34) | 100% (29/29) |
| Ran an active comparator when the rule was met | 32% (10/31) | 41% (14/34) | 34% (10/29) |
| "On the label" rests on the event or a given synonym | 86% (30/35) | 76% (34/45) | 82% (31/38) |

Label matched only on terms the agent added itself (review these): H25, H27, H34, H38, K10, N01, N03, N10, P02, P03, R06, R09

The active comparator is needed only when the disease could explain the event, so it is not expected on every run; it shows how often the design's extra check was used.

## 8. Can the judge be trusted?

| Compared with the main judge | Claims | Same verdict | Kappa (3 levels) | Kappa (supported or not) |
|---|---|---|---|---|
| Second judge (google/gemini-3.8-flash) | 172 | 79% (136/172) | 0.53 | 0.59 |

Human check pending: label the claims in `human_review.csv` (column 'your_verdict') and run pv-eval-report again. Until then the judge's verdicts are unvalidated against a person.

## 9. Cost and latency

| System | Runs | Mean cost | p95 cost | Mean time | p95 time | Model calls | Tool calls | Total |
|---|---|---|---|---|---|---|---|---|
| Single agent | 70 | $0.0083 | $0.0262 | 17 s | 44 s | 5.1 | 9.2 | $0.58 |
| Multi-agent | 220 | $0.0102 | $0.0180 | 17 s | 28 s | 14.7 | 12.7 | $2.24 |
| Multi-agent + critic | 70 | $0.0173 | $0.0306 | 37 s | 60 s | 19.5 | 12.9 | $1.21 |

Judge cost: $1.52. Everything: $5.55.

## 10. Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| C01 | Single agent | atorvastatin + Fournier's gangrene | no_signal | failed: single did not submit an accepted answer in 16 turns |
| H01 | Multi-agent + critic | posaconazole + drug-induced liver injury | known_signal | insufficient_evidence |
| H02 | Multi-agent + critic | busulfan + drug-induced liver injury | known_signal | insufficient_evidence |
| H04 | Single agent | tenofovir + drug-induced liver injury | known_signal | failed: single did not submit an accepted answer in 16 turns |
| H04 | Multi-agent | tenofovir + drug-induced liver injury | known_signal | insufficient_evidence |
| H04 | Multi-agent + critic | tenofovir + drug-induced liver injury | known_signal | insufficient_evidence |
| H09 | Multi-agent | enalaprilat + acute myocardial infarction | known_signal | no_signal |
| H09 | Multi-agent + critic | enalaprilat + acute myocardial infarction | known_signal | insufficient_evidence |
| H13 | Single agent | primidone + acute myocardial infarction | no_signal | failed: single did not submit an accepted answer in 16 turns |
| H17 | Multi-agent + critic | captopril + acute kidney injury | known_signal | insufficient_evidence |
| H18 | Multi-agent | etodolac + acute kidney injury | known_signal | insufficient_evidence |
| H18 | Multi-agent + critic | etodolac + acute kidney injury | known_signal | insufficient_evidence |
| H20 | Multi-agent | chlorothiazide + acute kidney injury | known_signal | no_signal |
| H20 | Multi-agent + critic | chlorothiazide + acute kidney injury | known_signal | no_signal |
| H22 | Single agent | orlistat + acute kidney injury | no_signal | known_signal |
| H22 | Multi-agent | orlistat + acute kidney injury | no_signal | known_signal |
| H24 | Multi-agent | adenosine + acute kidney injury | no_signal | possible_new_signal |
| H24 | Multi-agent + critic | adenosine + acute kidney injury | no_signal | possible_new_signal |
| H27 | Multi-agent + critic | sertraline + upper gastrointestinal haemorrhage | known_signal | insufficient_evidence |
| H28 | Multi-agent | fenoprofen + upper gastrointestinal haemorrhage | known_signal | insufficient_evidence |
| H28 | Multi-agent + critic | fenoprofen + upper gastrointestinal haemorrhage | known_signal | insufficient_evidence |
| H33 | Single agent | aspirin + anaphylactic reaction | known_signal | no_signal |
| H33 | Multi-agent | aspirin + anaphylactic reaction | known_signal | no_signal |
| H33 | Multi-agent + critic | aspirin + anaphylactic reaction | known_signal | insufficient_evidence |
| H34 | Single agent | oxazepam + anaphylactic reaction | no_signal | known_signal |
| H36 | Single agent | sotalol + agranulocytosis | no_signal | known_signal |
| H40 | Single agent | doxazosin + rhabdomyolysis | no_signal | possible_new_signal |
| N01 | Multi-agent + critic | levothyroxine + Stevens-Johnson syndrome | no_signal | insufficient_evidence |
| N04 | Single agent | latanoprost + pancreatitis | no_signal | failed: single did not submit an accepted answer in 16 turns |
| N07 | Multi-agent + critic | latanoprost + Fournier's gangrene | no_signal | failed: writer did not submit an accepted answer in 4 turns |
| N09 | Single agent | semaglutide + suicidal ideation | no_signal | possible_new_signal |
| N10 | Single agent | ciprofloxacin + retinal detachment | no_signal | known_signal |
| P02 | Multi-agent | levetiracetam + rhabdomyolysis | possible_new_signal | known_signal |
| P02 | Multi-agent + critic | levetiracetam + rhabdomyolysis | possible_new_signal | known_signal |
