# Evaluation 20261204-164416

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Classification correct | 100% (3/3) | 100% (3/3) | 100% (3/3) |
| Exact expected class | 100% (3/3) | 100% (3/3) | 100% (3/3) |
|   known signals | 100% (1/1) | 100% (1/1) | 100% (1/1) |
|   confounded controls | 100% (1/1) | 100% (1/1) | 100% (1/1) |
|   negative controls | n/a | n/a | n/a |
|   possible new signals | 100% (1/1) | 100% (1/1) | 100% (1/1) |
| Label status correct | 100% (3/3) | 100% (3/3) | 100% (3/3) |
| Claims citing the wrong kind of source (per assessment) | 1.00 | 0.33 | 0.33 |
| Assessments with causal wording | 0% (0/3) | 0% (0/3) | 0% (0/3) |
| Failed runs | 0 | 0 | 0 |
| Mean cost per case | $0.0064 | $0.0129 | $0.0252 |
| Mean time per case | 18 s | 23 s | 61 s |
| Mean model calls | 4.3 | 17.3 | 23.7 |
| Total cost | $0.019 | $0.039 | $0.076 |

Critic: asked for revisions on 0% (0/3); final verdict approve on 0% (0/3).

Expected vs answered (rows: expected; columns: answered)

**Single agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |
| possible new signal |  | 1 |  |  |  |
| no signal |  |  | 1 |  |  |

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |
| possible new signal |  | 1 |  |  |  |
| no signal |  |  | 1 |  |  |

**Multi-agent + critic**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 1 |  |  |  |  |
| possible new signal |  | 1 |  |  |  |
| no signal |  |  | 1 |  |  |

