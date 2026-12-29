# Evaluation report: smoke-eval-v2

- Case sets: dev (1 cases), heldout (2 cases), robustness (1 cases)
- Systems: Single agent, Multi-agent; 12 runs in all
- Agent models: anthropic/claude-haiku-5.5
- Judge models: google/gemini-3.8-flash, openai/gpt-5.4-mini
- Rates show 95% Wilson intervals in brackets: (correct/total; low–high).

## 1. Correctness

A positive control is right when a signal is flagged (known or possible new); a negative or confounded control when it is not. Sensitivity is the safety metric: a missed signal costs more than a false alarm. Failed runs count as wrong in 'Correct' and are left out of the signal metrics.

### Development set (designed on): 1 cases

| Measure (95% CI) | Single agent | Multi-agent |
|---|---|---|
| **Correct (acceptable answer)** | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| Exactly the expected class | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| Signal sensitivity (recall) | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| Specificity | n/a | n/a |
| Precision (PPV) | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| NPV | n/a | n/a |
| F1 (signal) | 1.00 | 1.00 |
| MCC | 0.00 | 0.00 |
| Balanced accuracy | n/a | n/a |
| Answered (coverage) | 100% (1/1) | 100% (1/1) |
| Label status correct | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
|   known | 100% (1/1) | 100% (1/1) |

Confusion matrices (rows: expected, columns: answered):

**Single agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |

Per-class F1 against the expected class (macro F1 is the mean over classes present):

| Class | Single agent | Multi-agent |
|---|---|---|
| known signal | P 1.00 / R 1.00 / F1 1.00 | P 1.00 / R 1.00 / F1 1.00 |
| **macro F1** | 1.00 | 1.00 |

### Held-out set (OMOP / EU-ADR, never tuned on): 2 cases

| Measure (95% CI) | Single agent | Multi-agent |
|---|---|---|
| **Correct (acceptable answer)** | 100% (2/2; 34–100) | 100% (2/2; 34–100) |
| Signal sensitivity (recall) | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| Specificity | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| Precision (PPV) | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| NPV | 100% (1/1; 21–100) | 100% (1/1; 21–100) |
| F1 (signal) | 1.00 | 1.00 |
| MCC | 1.00 | 1.00 |
| Balanced accuracy | 100% | 100% |
| Answered (coverage) | 100% (2/2) | 100% (2/2) |
|   negative control | 100% (1/1) | 100% (1/1) |
|   positive control | 100% (1/1) | 100% (1/1) |

Confusion matrices (rows: expected, columns: answered):

**Single agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |
| no signal |  |  |  | 1 |  |

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal |  | 1 |  |  |  |
| no signal |  |  |  | 1 |  |


## 2. Are the differences real?

| Set | Comparison | Cases | Only first right | Only second right | p (exact) |
|---|---|---|---|---|---|
| dev | Single agent vs Multi-agent | 1 | 0 | 0 | 1.000 |
| heldout | Single agent vs Multi-agent | 2 | 0 | 0 | 1.000 |

\* p < 0.05. McNemar's exact test uses only the cases where the two systems disagree.

## 3. Stability across repeated runs (confidence)

The same case run several times. Agreement between runs is used as the confidence score: if unanimous cases are right more often than split ones, split cases can be sent to a person first.

| Set | System | Runs per case | Same answer every run | Signal decision flipped | Majority answer correct | Correct when unanimous | Correct when split |
|---|---|---|---|---|---|---|---|
| dev | Multi-agent | 2 | 100% (1/1; 21–100) | 0% (0/1) | 100% (1/1) | 100% (1/1) | n/a |
| heldout | Multi-agent | 2 | 50% (1/2; 9–91) | 0% (0/2) | 50% (1/2) | 100% (1/1) | 0% (0/1) |
|  |   split cases |  | H25 |  |  |  |  |

## 4. Robustness to how the question is asked

Same answer as the original wording: **100% (2/2; 34–100)**; same signal decision: 100% (2/2); correct: 100% (2/2).

| Case | Variant of | System | Asked as | Original answer | Variant answer | Same |
|---|---|---|---|---|---|---|
| R01 | K03 | Multi-agent | Lipitor + rhabdomyolysis | known_signal | known_signal | yes |
| R01 | K03 | Single agent | Lipitor + rhabdomyolysis | known_signal | known_signal | yes |

## 5. Faithfulness of claims

Every cited evidence ID is checked by code during the run, so citations to evidence that does not exist are 0% by construction. The checks below ask the harder question: does the cited evidence say what the claim says?

**Numbers (code check):** every number in a claim must appear in the evidence it cites, or in the figures code computed from that evidence, allowing for rounding.

| System | Claims | Claims with numbers | Numbers | Claims whose numbers all match |
|---|---|---|---|---|
| Single agent | 25 | 20 | 58 | 100% (20/20; 84–100) |
| Multi-agent | 29 | 22 | 60 | 100% (22/22; 85–100) |

**Claims (LLM judge, google/gemini-3.8-flash):** each claim against the evidence it cites.

| System | Claims judged | Supported | Partly | Not supported | Reports with no unsupported claim |
|---|---|---|---|---|---|
| Single agent | 17 | 88% (15/17; 66–97) | 12% | 0% | 100% (3/3) |
| Multi-agent | 21 | 76% (16/21; 55–89) | 19% | 5% | 67% (2/3) |

Claims the judge found not supported:

- H05 / Multi-agent / c5: "No clinical trials with posted results were found for flavoxate." — The cited evidence is a product label search for adverse event terms and contains no information regarding clinical trials.

## 6. Relevancy of the literature read

| Measure | Value |
|---|---|
| Searches judged (one per case) | 3 |
| Papers retrieved and judged | 31 |
| Retrieval precision: relevant (direct or related) | 97% (30/31; 84–99) |
| Directly about this drug and event | 52% (16/31; 35–68) |
| Mean precision per search | 98% |
| Agent's relevance label = judge's (3 levels) | 45% (14/31; 29–62) |
| Cohen's kappa, agent vs judge (3 levels / relevant or not) | 0.17 / 0.13 |

## 7. Process: did the agents do the expected steps?

| Check | Single agent | Multi-agent |
|---|---|---|
| Consulted all four sources | 100% (4/4) | 100% (4/4) |
| Checked confounding when FAERS met the screening rule | 100% (3/3) | 100% (3/3) |
| Ran an active comparator when the rule was met | 33% (1/3) | 0% (0/3) |
| "On the label" rests on the event or a given synonym | 100% (2/2) | 100% (2/2) |

The active comparator is needed only when the disease could explain the event, so it is not expected on every run; it shows how often the design's extra check was used.

## 8. Can the judge be trusted?

| Compared with the main judge | Claims | Same verdict | Kappa (3 levels) | Kappa (supported or not) |
|---|---|---|---|---|
| Second judge (openai/gpt-5.4-mini) | 20 | 80% (16/20) | 0.40 | 0.38 |

Human check pending: label the claims in `human_review.csv` (column 'your_verdict') and run pv-eval-report again. Until then the judge's verdicts are unvalidated against a person.

## 9. Cost and latency

| System | Runs | Mean cost | p95 cost | Mean time | p95 time | Model calls | Tool calls | Total |
|---|---|---|---|---|---|---|---|---|
| Single agent | 4 | $0.0066 | $0.0074 | 16 s | 20 s | 4.5 | 10.8 | $0.03 |
| Multi-agent | 8 | $0.0113 | $0.0156 | 18 s | 26 s | 15.6 | 13.9 | $0.09 |

Judge cost: $0.11. Everything: $0.23.
