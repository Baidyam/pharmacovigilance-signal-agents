# Evaluation report: 20261207-fix-v3-validation

- Case sets: dev (28 cases), heldout (42 cases)
- Systems: Multi-agent; 70 runs in all
- Agent models: anthropic/claude-haiku-5.5
- Judge models: not judged yet
- Rates show 95% Wilson intervals in brackets: (correct/total; low–high).

## 1. Correctness

A positive control is right when a signal is flagged (known or possible new); a negative or confounded control when it is not. Sensitivity is the safety metric: a missed signal costs more than a false alarm. Failed runs count as wrong in 'Correct' and are left out of the signal metrics.

### Development set (designed on): 28 cases

| Measure (95% CI) | Multi-agent |
|---|---|
| **Correct (acceptable answer)** | 86% (24/28; 69–94) |
| Exactly the expected class | 57% (16/28; 39–73) |
| Signal sensitivity (recall) | 100% (15/15; 80–100) |
| Specificity | 92% (12/13; 67–99) |
| Precision (PPV) | 94% (15/16; 72–99) |
| NPV | 100% (12/12; 76–100) |
| F1 (signal) | 0.97 |
| MCC | 0.93 |
| Balanced accuracy | 96% |
| Answered (coverage) | 100% (28/28) |
| Triage sensitivity (signal or needs review) | 100% (15/15; 80–100) |
| Triage specificity (closed as no signal) | 8% (1/13; 1–33) |
| Sent to human review (insufficient evidence) | 39% (11/28) |
| Label status correct | 96% (27/28; 82–99) |
|   confounded | 100% (3/3) |
|   known | 100% (12/12) |
|   negative | 60% (6/10) |
|   possible new | 100% (3/3) |

Confusion matrices (rows: expected, columns: answered):

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal |  | 3 |  |  |  |
| no signal | 1 |  | 1 | 11 |  |

Per-class F1 against the expected class (macro F1 is the mean over classes present):

| Class | Multi-agent |
|---|---|
| known signal | P 0.92 / R 1.00 / F1 0.96 |
| possible new signal | P 1.00 / R 1.00 / F1 1.00 |
| no signal | P 1.00 / R 0.08 / F1 0.14 |
| **macro F1** | 0.70 |

### Held-out set (OMOP / EU-ADR; used for error analysis after version 2, so now a validation set): 42 cases

| Measure (95% CI) | Multi-agent |
|---|---|
| **Correct (acceptable answer)** | 88% (37/42; 75–95) |
| Signal sensitivity (recall) | 95% (20/21; 77–99) |
| Specificity | 81% (17/21; 60–92) |
| Precision (PPV) | 83% (20/24; 64–93) |
| NPV | 94% (17/18; 74–99) |
| F1 (signal) | 0.89 |
| MCC | 0.77 |
| Balanced accuracy | 88% |
| Answered (coverage) | 100% (42/42) |
| Triage sensitivity (signal or needs review) | 100% (21/21; 85–100) |
| Triage specificity (closed as no signal) | 5% (1/21; 1–23) |
| Sent to human review (insufficient evidence) | 40% (17/42) |
|   negative control | 81% (17/21) |
|   positive control | 95% (20/21) |

Confusion matrices (rows: expected, columns: answered):

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 19 | 1 |  | 1 |  |
| no signal | 2 | 2 | 1 | 16 |  |


## 2. Are the differences real?

| Set | Comparison | Cases | Only first right | Only second right | p (exact) |
|---|---|---|---|---|---|

\* p < 0.05. McNemar's exact test uses only the cases where the two systems disagree.

## 3. Stability across repeated runs (confidence)

The same case run several times. Agreement between runs is used as the confidence score: if unanimous cases are right more often than split ones, split cases can be sent to a person first.

No repeated runs in this folder (use pv-eval --repeats 3).

## 4. Robustness to how the question is asked

No robustness runs in this folder (pv-eval --cases robustness).

## 5. Faithfulness of claims

Every cited evidence ID is checked by code during the run, so citations to evidence that does not exist are 0% by construction. The checks below ask the harder question: does the cited evidence say what the claim says?

**Numbers (code check):** every number in a claim must appear in the evidence it cites, or in the figures code computed from that evidence, allowing for rounding.

| System | Claims | Claims with numbers | Numbers | Claims whose numbers all match |
|---|---|---|---|---|
| Multi-agent | 474 | 307 | 855 | 96% (294/307; 93–98) |

Examples of numbers not found in the cited evidence:

- C03 / Multi-agent / c1: 20251216 in "Fournier's gangrene and necrotizing fasciitis are not mentioned on the Zestril lisinopril label (version 20250102) or the Qbrelis label (version 20251216); how_"
- H11 / Multi-agent / c7: 22 in "A small randomized feasibility study of a single darbepoetin bolus in acute MI patients (n=22) reported no adverse events over 30 days."
- H13 / Multi-agent / c6: 12386 in "The largest trial (NCT01390909, n=12386) is a claims-based burden study with no comparator arm, so it cannot test risk of this event."
- H18 / Multi-agent / c5: 22,824 in "One VA nested case-control study of 22,824 AKI cases reports an adjusted OR of 1.31 (95% CI 1.08-1.59) for etodolac versus non-users."
- H18 / Multi-agent / c7: 37 in "The one etodolac-labelled trial with posted results (NCT00527319, 37 participants) reported no acute kidney injury or renal failure terms, but it is too small t"
- H22 / Multi-agent / c7: 36,876 in "The large cohort (n=36,876) reported cardiovascular outcomes and CKD3+ as a secondary endpoint, not AKI."
- H35 / Multi-agent / c5: 0.4% in "Reviews describe captopril-associated neutropenia at 33 of over 6,000 patients (0.4%) with other causes present in all cases, and as dose-related."
- H41 / Multi-agent / c8: 16 in "The literature search identified 229 PubMed hits, of which about 16 were reviewed in abstract, so the literature assessment is partial."

**Claims (LLM judge, openai/gpt-5.4-mini):** each claim against the evidence it cites.

Not judged yet: run pv-judge on this folder.

## 6. Relevancy of the literature read

Not judged yet: run pv-judge on this folder.

## 7. Process: did the agents do the expected steps?

| Check | Multi-agent |
|---|---|
| Consulted all four sources | 97% (68/70) |
| Checked confounding when FAERS met the screening rule | 100% (31/31) |
| Ran an active comparator when the rule was met | 29% (9/31) |
| "On the label" rests on the event or a given synonym | 91% (31/34) |

Label matched only on terms the agent added itself (review these): H27, K10, N10

The active comparator is needed only when the disease could explain the event, so it is not expected on every run; it shows how often the design's extra check was used.

## 8. Can the judge be trusted?

No second judge or human labels yet.

Human check pending: label the claims in `human_review.csv` (column 'your_verdict') and run pv-eval-report again. Until then the judge's verdicts are unvalidated against a person.

## 9. Cost and latency

| System | Runs | Mean cost | p95 cost | Mean time | p95 time | Model calls | Tool calls | Total |
|---|---|---|---|---|---|---|---|---|
| Multi-agent | 70 | $0.0109 | $0.0177 | 18 s | 28 s | 14.8 | 15.1 | $0.76 |

Judge cost: $0.00. Everything: $0.76.

## 10. Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| H22 | Multi-agent | orlistat + acute kidney injury | no_signal | known_signal |
| H29 | Multi-agent | paromomycin + upper gastrointestinal haemorrhage | no_signal | possible_new_signal |
| H33 | Multi-agent | aspirin + anaphylactic reaction | known_signal | insufficient_evidence |
| H36 | Multi-agent | sotalol + agranulocytosis | no_signal | known_signal |
| H42 | Multi-agent | propafenone + Stevens-Johnson syndrome | no_signal | possible_new_signal |
| N01 | Multi-agent | levothyroxine + Stevens-Johnson syndrome | no_signal | insufficient_evidence |
| N03 | Multi-agent | montelukast + rhabdomyolysis | no_signal | insufficient_evidence |
| N05 | Multi-agent | amlodipine + tendon rupture | no_signal | insufficient_evidence |
| N10 | Multi-agent | ciprofloxacin + retinal detachment | no_signal | known_signal |
