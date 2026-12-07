# Evaluation 20261207-fix-v3-validation

| Measure | Multi-agent |
|---|---|
| Classification correct | 87% (61/70) |
| Exact expected class | 51% (36/70) |
|   known signals | 100% (12/12) |
|   confounded controls | 100% (3/3) |
|   negative controls | 60% (6/10) |
|   possible new signals | 100% (3/3) |
| Label status correct | 96% (27/28) |
| Claims citing the wrong kind of source (per assessment) | 0.30 |
| Assessments with causal wording | 6% (4/70) |
| Failed runs | 0 |
| Mean cost per case | $0.0109 |
| Mean time per case | 18 s |
| Mean model calls | 14.8 |
| Total cost | $0.761 |

Expected vs answered (rows: expected; columns: answered)

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 31 | 1 |  | 1 |  |
| possible new signal |  | 3 |  |  |  |
| no signal | 3 | 2 | 2 | 27 |  |

Misses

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
