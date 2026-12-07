# Evaluation report: 20261207-fix-v3-test

- Case sets: test (42 cases)
- Systems: Single agent, Multi-agent; 84 runs in all
- Agent models: anthropic/claude-haiku-5.5
- Judge models: openai/gpt-5.4-mini
- Rates show 95% Wilson intervals in brackets: (correct/total; low–high).

## 1. Correctness

A positive control is right when a signal is flagged (known or possible new); a negative or confounded control when it is not. Sensitivity is the safety metric: a missed signal costs more than a false alarm. Failed runs count as wrong in 'Correct' and are left out of the signal metrics.

### Fresh test set (OMOP / EU-ADR, new draw, never looked at): 42 cases

| Measure (95% CI) | Single agent | Multi-agent |
|---|---|---|
| **Correct (acceptable answer)** | 83% (35/42; 69–92) | 93% (39/42; 81–98) |
| Signal sensitivity (recall) | 85% (17/20; 64–95) | 90% (19/21; 71–97) |
| Specificity | 86% (18/21; 65–95) | 95% (20/21; 77–99) |
| Precision (PPV) | 85% (17/20; 64–95) | 95% (19/20; 76–99) |
| NPV | 86% (18/21; 65–95) | 91% (20/22; 72–97) |
| F1 (signal) | 0.85 | 0.93 |
| MCC | 0.71 | 0.86 |
| Balanced accuracy | 85% | 93% |
| Answered (coverage) | 98% (41/42) | 100% (42/42) |
| Triage sensitivity (signal or needs review) | 100% (20/20; 84–100) | 100% (21/21; 85–100) |
| Triage specificity (closed as no signal) | 71% (15/21; 50–86) | 29% (6/21; 14–50) |
| Sent to human review (insufficient evidence) | 15% (6/41) | 38% (16/42) |
|   negative control | 86% (18/21) | 95% (20/21) |
|   positive control | 81% (17/21) | 90% (19/21) |

Confusion matrices (rows: expected, columns: answered):

**Single agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 17 |  |  | 3 | 1 |
| no signal | 1 | 2 | 15 | 3 |  |

**Multi-agent**

| expected \ answered | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 18 | 1 |  | 2 |  |
| no signal |  | 1 | 6 | 14 |  |


## 2. Are the differences real?

| Set | Comparison | Cases | Only first right | Only second right | p (exact) |
|---|---|---|---|---|---|
| test | Single agent vs Multi-agent | 42 | 0 | 4 | 0.125 |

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
| Single agent | 244 | 170 | 535 | 89% (152/170; 84–93) |
| Multi-agent | 294 | 183 | 515 | 99% (182/183; 97–100) |

Examples of numbers not found in the cited evidence:

- T02 / Single agent / c7: 1864 in "In the NCT00118898 trial (n=1864), serious hepatitis occurred in 2 of 462 participants in the arm receiving abacavir/lamivudine with atazanavir/ritonavir, and i"
- T05 / Single agent / c6: 16,500 in "In the fluticasone furoate/vilanterol survival trial NCT01313676 (about 16,500 patients), hepatic events were rare and not clearly higher on fluticasone furoate"
- T10 / Single agent / c3: 13 in "Co-reported drugs in the 15 oxaprozin-myocardial infarction reports are spread across many agents (atorvastatin 27%, acetaminophen 20%, albuterol 20%, and other"
- T11 / Single agent / c6: 598,682 in "In the Lybrel venous thromboembolism trial NCT01297348 (n=598,682), no acute myocardial infarction or coronary artery disease terms appeared in the posted adver"
- T13 / Single agent / c5: 12,522 in "In the largest entecavir trial with posted results (NCT00388674, n=12,522), no myocardial infarction, acute myocardial infarction, coronary artery disease or ca"
- T14 / Single agent / c6: 14,671 in "In the Sitagliptin Cardiovascular Outcomes Study (NCT00790205, 14,671 participants), myocardial infarction terms were not among reported events above the 5% thr"
- T15 / Single agent / c4: 10 in "After excluding reports listing aspirin, atorvastatin, clopidogrel, furosemide, lisinopril or metoprolol, 288 reports remain, with ROR 0.4 (95% CI 0.4-0.5); the"
- T15 / Single agent / c7: 1577 in "In the placebo-controlled montelukast/loratadine seasonal allergic rhinitis trial NCT00979901 (n=1577), no myocardial infarction or cardiac event term appeared "

**Claims (LLM judge, openai/gpt-5.4-mini):** each claim against the evidence it cites.

| System | Claims judged | Supported | Partly | Not supported | Reports with no unsupported claim |
|---|---|---|---|---|---|
| Single agent | 0 | n/a | n/a | n/a | n/a |
| Multi-agent | 223 | 81% (181/223; 76–86) | 18% | 1% | 94% (30/32) |

Claims the judge found not supported:

- T05 / Multi-agent / c7: "The trials were assessed as too rare to tell whether a small increase in liver events exists." — The trials report event counts, but do not state they were too rare to determine whether a small increase exists.
- T12 / Multi-agent / c8: "Trials of this size cannot exclude a rare event, so their absence of MI is not evidence of no risk." — The cited trial evidence does not discuss the limits of small sample size or inability to exclude rare events.

## 6. Relevancy of the literature read

| Measure | Value |
|---|---|
| Searches judged (one per case) | 25 |
| Papers retrieved and judged | 258 |
| Retrieval precision: relevant (direct or related) | 97% (249/258; 94–98) |
| Directly about this drug and event | 51% (131/258; 45–57) |
| Mean precision per search | 90% |
| Agent's relevance label = judge's (3 levels) | 37% (96/258; 32–43) |
| Cohen's kappa, agent vs judge (3 levels / relevant or not) | 0.16 / 0.05 |

## 7. Process: did the agents do the expected steps?

| Check | Single agent | Multi-agent |
|---|---|---|
| Consulted all four sources | 100% (41/41) | 100% (42/42) |
| Checked confounding when FAERS met the screening rule | 94% (16/17) | 100% (17/17) |
| Ran an active comparator when the rule was met | 6% (1/17) | 18% (3/17) |
| "On the label" rests on the event or a given synonym | 82% (14/17) | 83% (15/18) |

Label matched only on terms the agent added itself (review these): T11, T19, T28, T34

The active comparator is needed only when the disease could explain the event, so it is not expected on every run; it shows how often the design's extra check was used.

## 8. Can the judge be trusted?

No second judge or human labels yet.

Human check pending: label the claims in `human_review.csv` (column 'your_verdict') and run pv-eval-report again. Until then the judge's verdicts are unvalidated against a person.

## 9. Cost and latency

| System | Runs | Mean cost | p95 cost | Mean time | p95 time | Model calls | Tool calls | Total |
|---|---|---|---|---|---|---|---|---|
| Single agent | 42 | $0.0058 | $0.0122 | 12 s | 27 s | 3.9 | 10.6 | $0.25 |
| Multi-agent | 42 | $0.0109 | $0.0174 | 19 s | 28 s | 15.1 | 15.9 | $0.46 |

Judge cost: $0.27. Everything: $0.97.

## 10. Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| T08 | Single agent | neostigmine + drug-induced liver injury | no_signal | possible_new_signal |
| T09 | Single agent | naratriptan + acute myocardial infarction | known_signal | failed: single did not submit an accepted answer in 16 turns |
| T17 | Single agent | ketorolac + acute kidney injury | known_signal | insufficient_evidence |
| T17 | Multi-agent | ketorolac + acute kidney injury | known_signal | insufficient_evidence |
| T19 | Single agent | cyclosporine + acute kidney injury | known_signal | insufficient_evidence |
| T21 | Single agent | clorazepate + acute kidney injury | no_signal | possible_new_signal |
| T21 | Multi-agent | clorazepate + acute kidney injury | no_signal | possible_new_signal |
| T33 | Single agent | acetaminophen + anaphylactic reaction | known_signal | insufficient_evidence |
| T33 | Multi-agent | acetaminophen + anaphylactic reaction | known_signal | insufficient_evidence |
| T34 | Single agent | mirtazapine + anaphylactic reaction | no_signal | known_signal |
