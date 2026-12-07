# Evaluation 20261207-eval-v2

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Classification correct | 84% (59/70) | 85% (68/80) | 80% (56/70) |
| Exact expected class | 77% (54/70) | 75% (60/80) | 61% (43/70) |
|   known signals | 100% (12/12) | 88% (15/17) | 100% (12/12) |
|   confounded controls | 67% (2/3) | 100% (4/4) | 100% (3/3) |
|   negative controls | 70% (7/10) | 100% (13/13) | 80% (8/10) |
|   possible new signals | 100% (3/3) | 50% (2/4) | 67% (2/3) |
| Label status correct | 86% (24/28) | 79% (30/38) | 86% (24/28) |
| Claims citing the wrong kind of source (per assessment) | 0.81 | 0.50 | 0.36 |
| Assessments with causal wording | 0% (0/70) | 5% (4/80) | 4% (3/70) |
| Failed runs | 4 | 2 | 1 |
| Mean cost per case | $0.0083 | $0.0102 | $0.0173 |
| Mean time per case | 17 s | 18 s | 37 s |
| Mean model calls | 5.1 | 14.6 | 19.5 |
| Total cost | $0.581 | $0.815 | $1.214 |

Critic: asked for revisions on 84% (59/70); final verdict approve on 53% (37/70).

Expected vs answered (rows: expected; columns: answered)

**Single agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 31 |  | 1 |  | 1 |
| possible new signal |  | 3 |  |  |  |
| no signal | 4 | 2 | 20 | 5 | 3 |

**Multi-agent**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 30 |  | 3 | 3 | 2 |
| possible new signal | 2 | 2 |  |  |  |
| no signal | 1 | 1 | 28 | 8 |  |

**Multi-agent + critic**

| expected | known signal | possible new signal | no signal | insufficient evidence | failed |
|---|---|---|---|---|---|
| known signal | 23 |  | 1 | 9 |  |
| possible new signal | 1 | 2 |  |  |  |
| no signal |  | 1 | 18 | 14 | 1 |

Misses

| Case | System | Pair | Expected | Answered |
|---|---|---|---|---|
| C01 | Single agent | atorvastatin + Fournier's gangrene | no_signal | failed: single did not submit an accepted answer in 16 turns |
| H01 | Multi-agent + critic | posaconazole + drug-induced liver injury | known_signal | insufficient_evidence |
| H02 | Multi-agent + critic | busulfan + drug-induced liver injury | known_signal | insufficient_evidence |
| H04 | Single agent | tenofovir + drug-induced liver injury | known_signal | failed: single did not submit an accepted answer in 16 turns |
| H04 | Multi-agent | tenofovir + drug-induced liver injury | known_signal | insufficient_evidence |
| H04 | Multi-agent + critic | tenofovir + drug-induced liver injury | known_signal | insufficient_evidence |
| H09 | Multi-agent | enalaprilat + acute myocardial infarction | known_signal | no_signal |
| H09 | Multi-agent + critic | enalaprilat + acute myocardial infarction | known_signal | insufficient_evidence |
| H13 | Single agent | primidone + acute myocardial infarction | no_signal | failed: single did not submit an accepted answer in 16 turns |
| H17 | Multi-agent + critic | captopril + acute kidney injury | known_signal | insufficient_evidence |
| H18 | Multi-agent | etodolac + acute kidney injury | known_signal | insufficient_evidence |
| H18 | Multi-agent + critic | etodolac + acute kidney injury | known_signal | insufficient_evidence |
| H20 | Multi-agent | chlorothiazide + acute kidney injury | known_signal | no_signal |
| H20 | Multi-agent + critic | chlorothiazide + acute kidney injury | known_signal | no_signal |
| H22 | Single agent | orlistat + acute kidney injury | no_signal | known_signal |
| H22 | Multi-agent | orlistat + acute kidney injury | no_signal | known_signal |
| H24 | Multi-agent | adenosine + acute kidney injury | no_signal | possible_new_signal |
| H24 | Multi-agent + critic | adenosine + acute kidney injury | no_signal | possible_new_signal |
| H27 | Multi-agent + critic | sertraline + upper gastrointestinal haemorrhage | known_signal | insufficient_evidence |
| H28 | Multi-agent | fenoprofen + upper gastrointestinal haemorrhage | known_signal | insufficient_evidence |
| H28 | Multi-agent + critic | fenoprofen + upper gastrointestinal haemorrhage | known_signal | insufficient_evidence |
| H33 | Single agent | aspirin + anaphylactic reaction | known_signal | no_signal |
| H33 | Multi-agent | aspirin + anaphylactic reaction | known_signal | no_signal |
| H33 | Multi-agent + critic | aspirin + anaphylactic reaction | known_signal | insufficient_evidence |
| H34 | Single agent | oxazepam + anaphylactic reaction | no_signal | known_signal |
| H36 | Single agent | sotalol + agranulocytosis | no_signal | known_signal |
| H40 | Single agent | doxazosin + rhabdomyolysis | no_signal | possible_new_signal |
| N01 | Multi-agent + critic | levothyroxine + Stevens-Johnson syndrome | no_signal | insufficient_evidence |
| N04 | Single agent | latanoprost + pancreatitis | no_signal | failed: single did not submit an accepted answer in 16 turns |
| N07 | Multi-agent + critic | latanoprost + Fournier's gangrene | no_signal | failed: writer did not submit an accepted answer in 4 turns |
| N09 | Single agent | semaglutide + suicidal ideation | no_signal | possible_new_signal |
| N10 | Single agent | ciprofloxacin + retinal detachment | no_signal | known_signal |
| P02 | Multi-agent | levetiracetam + rhabdomyolysis | possible_new_signal | known_signal |
| P02 | Multi-agent + critic | levetiracetam + rhabdomyolysis | possible_new_signal | known_signal |
| R02 | Multi-agent | Cipro + Achilles tendon rupture | known_signal | failed:  |
| R04 | Multi-agent | Singulair + suicidal thoughts | known_signal | failed:  |
| R09 | Multi-agent | Propecia + anxiety | possible_new_signal | known_signal |
