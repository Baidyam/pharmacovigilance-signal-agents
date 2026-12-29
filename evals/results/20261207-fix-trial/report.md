# Evaluation report: 20261207-fix-trial

- Case sets: dev (1 cases), heldout (5 cases), test (1 cases)
- Systems: Multi-agent; 7 runs in all
- Agent models: anthropic/claude-haiku-5.5
- Judge models: not judged yet
- Rates show 95% Wilson intervals in brackets: (correct/total; low–high).

## 1. Correctness

A positive control is right when a signal is flagged (known or possible new); a negative or confounded control when it is not. Sensitivity is the safety metric: a missed signal costs more than a false alarm. Failed runs count as wrong in 'Correct' and are left out of the signal metrics.

### Development set (designed on): 1 cases

| Measure (95% CI) | Multi-agent |
|---|---|
| **Correct (acceptable answer)** | 100% (1/1; 21–100) |
| Exactly the expected class | 100% (1/1; 21–100) |
| Signal sensitivity (recall) | 100% (1/1; 21–100) |
| Specificity | n/a |
| Precision (PPV) | 100% (1/1; 21–100) |
| NPV | n/a |
| F1 (signal) | 1.00 |
| MCC | 0.00 |
| Balanced accuracy | n/a |
| Answered (coverage) | 100% (1/1) |
| Triage sensitivity (signal or needs review) | 100% (1/1; 21–100) |
| Triage specificity (closed as no signal) | n/a |
| Sent to human review (insufficient evidence) | 0% (0/1) |
| Label status correct | 100% (1/1; 21–100) |
|   known | 100% (1/1) |

Confusion matrices (rows: expected, columns: answered):

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |

Per-class F1 against the expected class (macro F1 is the mean over classes present):

| Class | Multi-agent |
|---|---|
| known signal | P 1.00 / R 1.00 / F1 1.00 |
| **macro F1** | 1.00 |

### Held-out set (OMOP / EU-ADR; used for error analysis after version 2, so now a validation set): 5 cases

| Measure (95% CI) | Multi-agent |
|---|---|
| **Correct (acceptable answer)** | 80% (4/5; 38–96) |
| Signal sensitivity (recall) | 80% (4/5; 38–96) |
| Specificity | n/a |
| Precision (PPV) | 100% (4/4; 51–100) |
| NPV | 0% (0/1; 0–79) |
| F1 (signal) | 0.89 |
| MCC | 0.00 |
| Balanced accuracy | n/a |
| Answered (coverage) | 100% (5/5) |
| Triage sensitivity (signal or needs review) | 100% (5/5; 57–100) |
| Triage specificity (closed as no signal) | n/a |
| Sent to human review (insufficient evidence) | 20% (1/5) |
|   positive control | 80% (4/5) |

Confusion matrices (rows: expected, columns: answered):

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 4 |  |  | 1 |  |


### Fresh test set (OMOP / EU-ADR, new draw, never looked at): 1 cases

| Measure (95% CI) | Multi-agent |
|---|---|
| **Correct (acceptable answer)** | 100% (1/1; 21–100) |
| Signal sensitivity (recall) | 100% (1/1; 21–100) |
| Specificity | n/a |
| Precision (PPV) | 100% (1/1; 21–100) |
| NPV | n/a |
| F1 (signal) | 1.00 |
| MCC | 0.00 |
| Balanced accuracy | n/a |
| Answered (coverage) | 100% (1/1) |
| Triage sensitivity (signal or needs review) | 100% (1/1; 21–100) |
| Triage specificity (closed as no signal) | n/a |
| Sent to human review (insufficient evidence) | 0% (0/1) |
|   positive control | 100% (1/1) |

Confusion matrices (rows: expected, columns: answered):

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |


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
| Multi-agent | 57 | 35 | 104 | 94% (33/35; 81–98) |

Examples of numbers not found in the cited evidence:

- H18 / Multi-agent / c6: 22,824 in "A nested case-control study in US veterans (22,824 AKI cases) found new etodolac use associated with acute kidney injury (adjusted OR 1.31, 95% CI 1.08-1.59)."
- H18 / Multi-agent / c8: 37 in "The one etodolac-related trial found (NCT00527319, phase 2, n=37) did not list any kidney terms in its adverse event tables; it tested VT-122 doses, not etodola"

**Claims (LLM judge, openai/gpt-5.4-mini):** each claim against the evidence it cites.

Not judged yet: run pv-judge on this folder.

## 6. Relevancy of the literature read

Not judged yet: run pv-judge on this folder.

## 7. Process: did the agents do the expected steps?

| Check | Multi-agent |
|---|---|
| Consulted all four sources | 100% (7/7) |
| Checked confounding when FAERS met the screening rule | 100% (3/3) |
| Ran an active comparator when the rule was met | 33% (1/3) |
| "On the label" rests on the event or a given synonym | 100% (6/6) |

The active comparator is needed only when the disease could explain the event, so it is not expected on every run; it shows how often the design's extra check was used.

## 8. Can the judge be trusted?

No second judge or human labels yet.

Human check pending: label the claims in `human_review.csv` (column 'your_verdict') and run pv-eval-report again. Until then the judge's verdicts are unvalidated against a person.

## 9. Cost and latency

| System | Runs | Mean cost | p95 cost | Mean time | p95 time | Model calls | Tool calls | Total |
|---|---|---|---|---|---|---|---|---|
| Multi-agent | 7 | $0.0113 | $0.0142 | 21 s | 25 s | 14.6 | 14.6 | $0.08 |

Judge cost: $0.00. Everything: $0.08.

## 10. Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| H33 | Multi-agent | aspirin + anaphylactic reaction | known_signal | insufficient_evidence |
