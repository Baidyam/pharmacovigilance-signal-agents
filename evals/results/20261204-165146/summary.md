# Evaluation 20261204-165146

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Classification correct | 75% (21/28) | 68% (19/28) | 71% (20/28) |
| Exact expected class | 71% (20/28) | 61% (17/28) | 64% (18/28) |
|   known signals | 92% (11/12) | 92% (11/12) | 100% (12/12) |
|   confounded controls | 67% (2/3) | 67% (2/3) | 67% (2/3) |
|   negative controls | 50% (5/10) | 60% (6/10) | 60% (6/10) |
|   possible new signals | 100% (3/3) | 0% (0/3) | 0% (0/3) |
| Label status correct | 86% (24/28) | 75% (21/28) | 82% (23/28) |
| Claims citing the wrong kind of source (per assessment) | 0.61 | 0.43 | 0.43 |
| Assessments with causal wording | 0% (0/28) | 4% (1/28) | 0% (0/28) |
| Failed runs | 1 | 4 | 3 |
| Mean cost per case | $0.0071 | $0.0089 | $0.0148 |
| Mean time per case | 16 s | 16 s | 34 s |
| Mean model calls | 4.4 | 13.6 | 16.9 |
| Total cost | $0.199 | $0.250 | $0.415 |

Critic: asked for revisions on 89% (25/28); final verdict approve on 39% (11/28).

Expected vs answered (rows: expected; columns: answered)

**Single agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 11 |  |  |  | 1 |
| possible new signal |  | 3 |  |  |  |
| no signal | 1 | 3 | 6 | 3 |  |

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 11 |  |  |  | 1 |
| possible new signal |  |  |  |  | 3 |
| no signal |  | 4 | 6 | 3 |  |

**Multi-agent + critic**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal |  |  |  |  | 3 |
| no signal |  | 3 | 6 | 4 |  |

Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| C02 | Single agent | metformin + Fournier's gangrene | no_signal | possible_new_signal |
| C02 | Multi-agent | metformin + Fournier's gangrene | no_signal | possible_new_signal |
| C02 | Multi-agent + critic | metformin + Fournier's gangrene | no_signal | possible_new_signal |
| K01 | Multi-agent | Farxiga + Fournier's gangrene | known_signal | failed: writer did not submit an accepted answer in 4 turns |
| K03 | Single agent | atorvastatin + rhabdomyolysis | known_signal | failed: single did not submit an accepted answer in 16 turns |
| N01 | Single agent | levothyroxine + Stevens-Johnson syndrome | no_signal | known_signal |
| N01 | Multi-agent + critic | levothyroxine + Stevens-Johnson syndrome | no_signal | insufficient_evidence |
| N04 | Single agent | latanoprost + pancreatitis | no_signal | insufficient_evidence |
| N05 | Single agent | amlodipine + tendon rupture | no_signal | insufficient_evidence |
| N05 | Multi-agent | amlodipine + tendon rupture | no_signal | insufficient_evidence |
| N05 | Multi-agent + critic | amlodipine + tendon rupture | no_signal | insufficient_evidence |
| N06 | Multi-agent | omeprazole + Fournier's gangrene | no_signal | possible_new_signal |
| N09 | Single agent | semaglutide + suicidal ideation | no_signal | possible_new_signal |
| N09 | Multi-agent | semaglutide + suicidal ideation | no_signal | possible_new_signal |
| N09 | Multi-agent + critic | semaglutide + suicidal ideation | no_signal | possible_new_signal |
| N10 | Single agent | ciprofloxacin + retinal detachment | no_signal | possible_new_signal |
| N10 | Multi-agent | ciprofloxacin + retinal detachment | no_signal | possible_new_signal |
| N10 | Multi-agent + critic | ciprofloxacin + retinal detachment | no_signal | possible_new_signal |
| P01 | Multi-agent | semaglutide + optic ischaemic neuropathy | possible_new_signal | failed: APIStatusError: Error code: 402 - This request would exceed  |
| P01 | Multi-agent + critic | semaglutide + optic ischaemic neuropathy | possible_new_signal | failed: APIStatusError: Error code: 402 - This request would exceed  |
| P02 | Multi-agent | levetiracetam + rhabdomyolysis | possible_new_signal | failed: APIStatusError: Error code: 402 - This request would exceed  |
| P02 | Multi-agent + critic | levetiracetam + rhabdomyolysis | possible_new_signal | failed: APIStatusError: Error code: 402 - This request would exceed  |
| P03 | Multi-agent | finasteride + anxiety | possible_new_signal | failed: APIStatusError: Error code: 402 - This request would exceed  |
| P03 | Multi-agent + critic | finasteride + anxiety | possible_new_signal | failed: APIStatusError: Error code: 402 - This request would exceed  |
