# Evaluation 20261207-fix-v3-test

| Measure | Single agent | Multi-agent |
|---|---|---|
| Classification correct | 83% (35/42) | 93% (39/42) |
| Exact expected class | 76% (32/42) | 57% (24/42) |
|   known signals | n/a | n/a |
|   confounded controls | n/a | n/a |
|   negative controls | n/a | n/a |
|   possible new signals | n/a | n/a |
| Label status correct | n/a | n/a |
| Claims citing the wrong kind of source (per assessment) | 0.50 | 0.26 |
| Assessments with causal wording | 5% (2/42) | 10% (4/42) |
| Failed runs | 1 | 0 |
| Mean cost per case | $0.0058 | $0.0109 |
| Mean time per case | 12 s | 19 s |
| Mean model calls | 3.9 | 15.1 |
| Total cost | $0.245 | $0.456 |

Expected vs answered (rows: expected; columns: answered)

**Single agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 17 |  |  | 3 | 1 |
| no signal | 1 | 2 | 15 | 3 |  |

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 18 | 1 |  | 2 |  |
| no signal |  | 1 | 6 | 14 |  |

Misses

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
