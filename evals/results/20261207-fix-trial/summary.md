# Evaluation 20261207-fix-trial

| Measure | Multi-agent |
|---|---|
| Classification correct | 86% (6/7) |
| Exact expected class | 86% (6/7) |
|   known signals | 100% (1/1) |
|   confounded controls | n/a |
|   negative controls | n/a |
|   possible new signals | n/a |
| Label status correct | 100% (1/1) |
| Claims citing the wrong kind of source (per assessment) | 0.43 |
| Assessments with causal wording | 14% (1/7) |
| Failed runs | 0 |
| Mean cost per case | $0.0113 |
| Mean time per case | 21 s |
| Mean model calls | 14.6 |
| Total cost | $0.079 |

Expected vs answered (rows: expected; columns: answered)

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 6 |  |  | 1 |  |

Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| H33 | Multi-agent | aspirin + anaphylactic reaction | known_signal | insufficient_evidence |
