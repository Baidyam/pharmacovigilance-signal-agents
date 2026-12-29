# Evaluation smoke-eval-v2

| Measure | Single agent | Multi-agent |
|---|---|---|
| Classification correct | 100% (4/4) | 100% (4/4) |
| Exact expected class | 75% (3/4) | 50% (2/4) |
|   known signals | 100% (2/2) | 100% (2/2) |
|   confounded controls | n/a | n/a |
|   negative controls | n/a | n/a |
|   possible new signals | n/a | n/a |
| Label status correct | 100% (2/2) | 100% (2/2) |
| Claims citing the wrong kind of source (per assessment) | 0.50 | 0.75 |
| Assessments with causal wording | 0% (0/4) | 0% (0/4) |
| Failed runs | 0 | 0 |
| Mean cost per case | $0.0066 | $0.0108 |
| Mean time per case | 16 s | 17 s |
| Mean model calls | 4.5 | 15.2 |
| Total cost | $0.026 | $0.043 |

Expected vs answered (rows: expected; columns: answered)

**Single agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 3 |  |  |  |  |
| no signal |  |  |  | 1 |  |

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 2 | 1 |  |  |  |
| no signal |  |  |  | 1 |  |

