# Evaluation 20261204-173622

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Classification correct | 79% (22/28) | 96% (27/28) | 96% (27/28) |
| Exact expected class | 79% (22/28) | 89% (25/28) | 68% (19/28) |
|   known signals | 83% (10/12) | 100% (12/12) | 100% (12/12) |
|   confounded controls | 67% (2/3) | 100% (3/3) | 100% (3/3) |
|   negative controls | 80% (8/10) | 100% (10/10) | 90% (9/10) |
|   possible new signals | 67% (2/3) | 67% (2/3) | 100% (3/3) |
| Label status correct | 79% (22/28) | 89% (25/28) | 86% (24/28) |
| Claims citing the wrong kind of source (per assessment) | 0.39 | 0.46 | 0.61 |
| Assessments with causal wording | 4% (1/28) | 4% (1/28) | 0% (0/28) |
| Failed runs | 5 | 0 | 0 |
| Mean cost per case | $0.0129 | $0.0112 | $0.0189 |
| Mean time per case | 22 s | 18 s | 40 s |
| Mean model calls | 6.5 | 15.4 | 20.0 |
| Total cost | $0.360 | $0.313 | $0.530 |

Critic: asked for revisions on 93% (26/28); final verdict approve on 57% (16/28).

Expected vs answered (rows: expected; columns: answered)

**Single agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 10 |  |  |  | 2 |
| possible new signal |  | 2 |  |  | 1 |
| no signal |  | 1 | 10 |  | 2 |

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal | 1 | 2 |  |  |  |
| no signal |  |  | 11 | 2 |  |

**Multi-agent + critic**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 12 |  |  |  |  |
| possible new signal |  | 1 |  | 2 |  |
| no signal |  |  | 6 | 7 |  |

Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| C01 | Single agent | atorvastatin + Fournier's gangrene | no_signal | failed: single did not submit an accepted answer in 16 turns |
| K03 | Single agent | atorvastatin + rhabdomyolysis | known_signal | failed: single did not submit an accepted answer in 16 turns |
| K11 | Single agent | carbamazepine + Stevens-Johnson syndrome | known_signal | failed: single did not submit an accepted answer in 16 turns |
| N01 | Multi-agent + critic | levothyroxine + Stevens-Johnson syndrome | no_signal | insufficient_evidence |
| N09 | Single agent | semaglutide + suicidal ideation | no_signal | failed: single did not submit an accepted answer in 16 turns |
| N10 | Single agent | ciprofloxacin + retinal detachment | no_signal | possible_new_signal |
| P01 | Single agent | semaglutide + optic ischaemic neuropathy | possible_new_signal | failed: single did not submit an accepted answer in 16 turns |
| P02 | Multi-agent | levetiracetam + rhabdomyolysis | possible_new_signal | known_signal |
