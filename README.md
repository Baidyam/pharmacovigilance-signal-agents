# pv-signal-agents

A multi-agent system for pharmacovigilance signal assessment. Ask "Is there a safety signal for drug X and event Y?" and specialist agents gather FAERS statistics, label status, published literature and clinical trial results in parallel. A critic agent then checks every claim against that evidence before a cited report is written. The system supports a human safety reviewer; it never asserts causality.

The tools are also published as an **MCP server**, so Claude Desktop, Claude Code, LangGraph or any other MCP client can use them directly. A **Streamlit app** shows the agents at work and the evaluation results.

**Project summary** (problem, design, results, lessons): [`docs/project-summary.md`](docs/project-summary.md).

## Status

| Stage | Scope | State |
|---|---|---|
| Day 1 | Tools and data layer: RxNorm, FAERS, label, PubMed, statistics, cache | Done |
| MCP | ClinicalTrials.gov tool; all tools served over MCP (stdio and HTTP) | Done |
| Day 2 | Specialist agents, report writer, LangGraph orchestrator, trace and cost limit | Done |
| Day 3 | Critic, revision loop, single-agent baseline, evaluation set and scoring | Done |
| Eval v2 | Held-out benchmark (OMOP / EU-ADR), signal metrics with confidence intervals, significance tests, repeats, robustness, faithfulness and relevancy judge | Done |
| Fixes v3 | Fixes from the held-out error analysis; fresh test set; needs-review triage metrics | Done |
| Day 4 | Streamlit app, project summary | Done |

## Design rules

- **Tools do the math, models do the reasoning.** PRR, ROR and confidence intervals come from tested Python, never from a model.
- **Typed handoffs.** Tools and agents exchange Pydantic objects (`src/pv_agents/schemas.py`), not free text.
- **Every claim cites evidence.** Each evidence object has an `evidence_id` (`faers-...`, `label-...`, `pmid-...`, `nct-...`), and code checks that every cited ID exists.
- **Human in the loop.** The output recommends follow-up; it does not assert causality.

## Data sources

All public and free. No company or patient-level data is stored in this repo.

| Source | Used for | Tool |
|---|---|---|
| openFDA drug event (FAERS) | Report counts for the 2x2 table | `tools/faers.py` |
| openFDA drug label | Is the event already on the label, and where | `tools/label.py` |
| NCBI E-utilities (PubMed) | Published case reports and studies | `tools/pubmed.py` |
| ClinicalTrials.gov API v2 | Trials of the drug and per-arm adverse events | `tools/trials.py` |
| RxNorm (NLM RxNav) | Brand or misspelled name to ingredient | `tools/rxnorm.py` |

API keys are optional; they raise rate limits. Copy `.env.example` to `.env` and fill in the keys. `.env` is never committed.

## Setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). If the project sits in a synced folder such as OneDrive, keep the virtual environment outside it:

```bash
uv venv ~/.venvs/pv-multi-agent
uv pip install --python ~/.venvs/pv-multi-agent -e ".[dev,ui]"
```

Run the offline unit tests (no network):

```bash
python -m pytest
```

Run the live tests against the real APIs, including the MCP server over stdio:

```bash
python -m pytest -m live
```

Assess one drug-event pair with the agents (needs `OPENROUTER_API_KEY` in `.env`; about 1 to 2 cents a run):

```bash
pv-assess "Farxiga" "Fournier's gangrene" --synonym "necrotizing fasciitis"
```

Run the paid end-to-end test (about 1 cent):

```bash
python -m pytest -m llm
```

Other modes: `--no-critic` skips the review, `--single` runs the single-agent baseline, `--critic-model <id>` uses a different model for the critic.

Run the evaluation (see [Evaluation](#evaluation); the full run below cost $5.55):

```bash
pv-eval --cases dev,heldout --repeats 3 --repeat-systems multi   # results in evals/results/<time>/
pv-eval --cases robustness --systems multi --resume evals/results/<time>
pv-judge evals/results/<time> --second-judge google/gemini-3.8-flash   # faithfulness and relevancy
pv-eval-report evals/results/<time>                                    # every metric: report.md, metrics.json
pv-eval --systems critic --ids K01,C01                                  # a quick subset
```

Run every tool for one drug-event pair, with no model involved:

```bash
python scripts/demo_tools.py "Farxiga" "Fournier's gangrene" --synonym "necrotizing fasciitis"
```

API responses are cached in `~/.cache/pv-signal-agents` (change it with `PV_CACHE_DIR`).

## Streamlit app

```bash
pv-ui          # opens http://localhost:8501
```

| Page | What it shows | Cost |
|---|---|---|
| **Assess a pair** | Enter a drug and an event (or pick an example), choose the system and a cost limit, and watch each agent's tool calls as they happen. The result: the classification in plain words (known signal, possible new signal, no signal, needs human review), the rationale, and four tabs: each claim with the evidence it cites (summaries and links to PubMed and ClinicalTrials.gov); the evidence by source with a FAERS table; what each agent did and what it cost; the full report with downloads | About 1 cent a run; the run stops at the limit set on the page |
| **Saved runs** | Any earlier run from the app or `pv-assess`, opened from `runs/` | Free |
| **Evaluation results** | Correctness, sensitivity, specificity, review rate and cost for every system and version, computed from `evals/results/`, plus the full reports | Free |
| **How it works** | The pipeline in short | Free |

**Look and interaction.** A warm neutral theme with serif headings and one clay accent (`.streamlit/config.toml`, `ui/style.py`). While a run works, a pipeline diagram shows each agent waiting, working (pulsing) or done, with a cost meter and the latest tool calls. Results open on a verdict card, then tiles for what each source found; claims can be filtered by source and each opens its evidence in a popover; an interactive timeline shows the agents working in parallel; the evaluation page has a dot-and-interval chart you can switch by measure and system, with a table view.

Without `OPENROUTER_API_KEY` the app still opens: new runs are switched off, and the other pages work. The page code is in `src/pv_agents/ui/app.py`; the data it shows comes from `ui/data.py`, which is tested offline (`tests/test_ui.py`, including every page through Streamlit's app tester).

## MCP server

`src/pv_agents/mcp_server.py` is a thin adapter over the tools. For each call it validates the arguments, lets the tool functions translate them into each API's own request format and parse each API's own response, and wraps the result in **one standard envelope**. It holds no analysis logic.

### One envelope for every tool

openFDA, PubMed, RxNorm and ClinicalTrials.gov all answer in different formats. The server translates every answer, and every failure, into the same shape, so a client needs one piece of code to read any tool:

```json
{
  "envelope_version": "1.0",
  "tool": "faers_disproportionality",
  "status": "ok",
  "summary": "dapagliflozin + FOURNIER^S GANGRENE: 491 reports, ROR 81.4 (73.7-89.8), screening rule met",
  "request": {"ingredient": "dapagliflozin", "event_term": "FOURNIER^S GANGRENE", "sex": null},
  "evidence_ids": ["faers-dapagliflozin-fournier-s-gangrene"],
  "warnings": [],
  "provenance": {
    "source": "openFDA drug event (FAERS)",
    "source_url": "https://api.fda.gov/drug/event.json",
    "retrieved_at": "2026-11-29T18:02:11Z",
    "from_cache": true,
    "data_as_of": "2026-10-28",
    "responses": 4,
    "network_calls": 0
  },
  "error": null,
  "data": {"...": "the tool-specific result"}
}
```

| Field | Meaning |
|---|---|
| `status` | `ok`, `not_found` (the thing asked about does not exist) or `error`. Read this first. |
| `summary` | One line a person or model can read without opening `data` |
| `request` | The arguments the tool ran with |
| `evidence_ids` | IDs to cite for claims based on this result |
| `warnings` | Case-specific cautions: approximate drug match, fewer than 3 cases, term not on label, trial reporting threshold |
| `provenance` | Source, when the data was fetched (cached answers keep their original time), the source's own last-updated date, cache or network |
| `error` | On failure: `code` (`invalid_input`, `upstream_error`, `unknown_tool`, `tool_error`, `internal_error`), `message`, `retryable` |
| `data` | The tool-specific result (schema published per tool); null on error |

Errors are envelopes too, sent with MCP's `isError` flag. That includes inputs the SDK rejects before a tool runs and calls to tools that do not exist, which the server catches in one place (`EnvelopeServer.call_tool`).

### What it offers

| Tool | `data` holds |
|---|---|
| `normalize_drug` | Ingredient(s) for a brand, generic or misspelled name, and how confident the match is |
| `resolve_adverse_event` | The exact FAERS term (`FOURNIER^S GANGRENE`) and related terms |
| `faers_disproportionality` | 2x2 table, PRR, ROR, 95% CIs, chi-square, Evans screening, limitations; optionally leaving out reports with given drugs |
| `faers_co_reported_drugs` | Other drugs most often on the reports with this drug and event, with their share |
| `compute_disproportionality` | The same statistics for any 2x2 table (no network) |
| `check_label_for_event` | Listed or not, which sections, a snippet per section, label version |
| `search_literature` | PubMed papers with PMID, year, type and trimmed abstract |
| `search_clinical_trials` | Trials of the drug, largest first, with phase, status and enrollment |
| `get_trial_adverse_events` | Per-arm counts (drug vs comparator) for chosen events in one trial |

Plus a **resource**, `pv://methodology` (definitions, screening rule, limitations of each source), and a **prompt**, `assess_signal`, that walks a model through a full cited assessment.

### Design choices

- **Task-shaped tools.** `faers_disproportionality` returns counts and statistics in one call, so a model cannot pair the wrong table with the wrong numbers.
- **Descriptions written for a model**: what the tool does, when to use it and what its result does not mean.
- **Bounded, typed inputs** (for example `max_results` 1 to 20, an NCT ID pattern). Bad input is rejected before any request.
- **One envelope, one published schema per tool.** Every result and every error has the same outer fields; `data` is typed per tool.
- **Provenance on every result**, recorded by the HTTP layer as responses are served, so cached data is never passed off as fresh.
- **Read-only annotations** (`readOnlyHint`, `idempotentHint`), so clients know the tools change nothing and are safe to retry.
- **Clear errors.** A failed API call becomes an `upstream_error` envelope marked retryable. Unexpected bugs become a generic `internal_error` and are logged on the server, never shown to the client.
- **Small outputs.** Labels return snippets rather than whole sections, and abstracts are trimmed.
- **Logs on stderr only**, because with stdio, stdout carries the protocol. Request URLs are never logged, so API keys cannot leak into logs.
- **Local by default.** The HTTP transport binds to 127.0.0.1. Exposing it on a network would need authentication, which this prototype does not include.

### Run it

```bash
pv-mcp                                   # stdio, for Claude Desktop or Claude Code
pv-mcp --transport http --port 8000      # Streamable HTTP at http://127.0.0.1:8000/mcp
python scripts/mcp_smoke.py              # start it over stdio, call every tool, read all with one reader
```

### Connect Claude Desktop

Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config), using the full path to `pv-mcp.exe` in your virtual environment, then restart Claude Desktop:

```json
{
  "mcpServers": {
    "pv-signal": {
      "command": "C:\\Users\\<you>\\.venvs\\pv-multi-agent\\Scripts\\pv-mcp.exe"
    }
  }
}
```

### Connect Claude Code

```bash
claude mcp add pv-signal -- C:\Users\<you>\.venvs\pv-multi-agent\Scripts\pv-mcp.exe
```

The server reads `.env` from the project folder. If a client cannot find it, set `PV_ENV_FILE` to its full path in the client's `env` settings.

## Agents

```
START -> normalize --(drug or event not found)--> END
             |
             +--> FAERS Analyst ----+
             +--> Label Agent ------+--> Report Writer --> Critic --(approve, or 2 revisions)--> END
             +--> Literature Agent -+         ^              |
             +--> Trials Agent -----+         +---revise-----+
```

**Who decides what.** The flow between agents is fixed in code (a LangGraph graph): every assessment needs all four sources, the same process must run every time, and the specialists do not depend on each other, so they run in parallel. Inside each step, the model decides which tools to call and what the results mean. The only loop is writer and critic, and it is capped at 2 revisions.

| Agent | Tools (through MCP) | What the model judges | What code checks |
|---|---|---|---|
| FAERS Analyst | `faers_disproportionality`, `faers_co_reported_drugs` | Which co-reported drugs to test; whether confounding explains the signal | If the screening rule is met, confounding must be checked before the answer is accepted |
| Label Agent | `check_label_for_event` | Synonyms to try; how prominently the label covers the event | Cannot claim "listed" unless a tool result shows a match |
| Literature Agent | `search_literature` | Study type, relevance and direction of each paper | Every paper returned must be classified |
| Trials Agent | `search_clinical_trials`, `get_trial_adverse_events` | Which trials to open; drug vs comparator arm; whether counts can say anything | A trial can only be compared after its adverse events were fetched |
| Report Writer | none | Classification and cited claims, weighing the sources | Classification rules (an event on the label cannot be a new signal); every citation exists |
| Critic | none | Does each claim match the evidence it cites; numbers; classification; unexplained conflicts; causal wording | A verdict must match its issues; keyword flags point it at likely wrong citations and causal wording |

**How an agent runs** (`agents/base.py`). The model must call a tool on every turn, so it cannot end with free text. Its final answer is a call to `submit_finding`, whose arguments must match a Pydantic type. Code then checks the answer: every cited `evidence_id` was really returned by a tool in that conversation, plus the agent's own rules. A rejected answer goes back to the model with the reasons. Turns and tool calls are capped per agent.

**The critic** (`agents/critic_agent.py`). Code can check that a cited ID exists, but not that it supports the claim. In an early run the writer wrote "no papers were found" and cited the label: a real ID, the wrong source. The critic reads each claim next to a summary of its cited evidence. It marks each issue `must_fix` or `minor`; only must-fix issues send the draft back, and a re-review checks whether they were fixed rather than starting over. Two problems found while building it, both common with critic agents: a critic that raises every point it can think of never approves (fixed with severity and re-review rules), and a writer asked to explain itself grows past its length limits (fixed with limits in words and rejection messages that give the actual length).

**Numbers never come from the model.** The report's evidence section is filled by code from the tool results (`facts`). The model writes judgments and wording.

**Trace and cost.** Every model call and tool call is logged with timing, tokens and the cost OpenRouter reports. A run stops calling models once it passes `PV_MAX_COST_USD` (default $0.10). Each run saves a Markdown report, a JSON record and a JSON Lines trace in `runs/` (git-ignored).

**Models.** One OpenRouter key; the model per role is a setting (`MODEL_DEFAULT`, `MODEL_SPECIALIST`, `MODEL_WRITER`, `MODEL_CRITIC`). Default: `anthropic/claude-haiku-5.5`.

## Results so far

Retrieved November 2026. Counts change as the sources grow.

| Pair | FAERS reports (a) | ROR (95% CI) | Evans | Label | PubMed |
|---|---|---|---|---|---|
| dapagliflozin + Fournier's gangrene | 491 | 81.4 (73.7 to 89.8) | met | listed (Warnings) | 18 papers |
| atorvastatin + Fournier's gangrene | 88 | 3.0 (2.4 to 3.7) | met | not listed | 0 papers |

**Confounding.** The atorvastatin row is a negative control, and it still meets the screening rule. The likely cause is co-prescription: statins are common in the diabetic patients who take SGLT2 inhibitors, and openFDA counts every drug on a report, not only the suspect one. `faers_co_reported_drugs` shows empagliflozin on 66% of the atorvastatin reports, and leaving out reports with any SGLT2 inhibitor removes the signal:

| | Reports | ROR (95% CI) | Screening rule |
|---|---|---|---|
| atorvastatin, all reports | 88 | 3.0 (2.4 to 3.7) | met |
| atorvastatin, SGLT2 inhibitor reports left out | 6 | 0.9 (0.4 to 2.1) | not met |
| dapagliflozin, all reports | 491 | 81.4 (73.7 to 89.9) | met |
| dapagliflozin, metformin reports left out | 287 | 77.8 (68.6 to 88.2) | met |

**Agent runs** (Claude Haiku 5.5, December 2026):

| Input | Classification | What the agents did | Cost |
|---|---|---|---|
| Farxiga + Fournier's gangrene | known signal | Checked confounding (signal held), found the event in Warnings and Precautions, classified 11 papers, compared 3 trials | $0.011 to $0.014 |
| atorvastatin + Fournier's gangrene | no signal | Found SGLT2 inhibitors on most reports; excluding them dropped the ROR to 0.7 | $0.010 |

Runs vary in detail (which drugs the FAERS Analyst chooses to exclude, for example). See the evaluation below for results over 28 pairs.

**Sources that disagree.** In the three largest dapagliflozin trials with results, the event was no more common on the drug than on placebo:

| Trial | Event | Dapagliflozin | Placebo |
|---|---|---|---|
| NCT01730534 (DECLARE-TIMI 58) | Necrotising fasciitis | 4 / 8,574 | 5 / 8,569 |
| NCT03619213 (DELIVER) | Necrotising fasciitis | 0 / 3,126 | 1 / 3,127 |
| NCT03036124 (DAPA-HF) | Fournier's gangrene | 0 / 2,368 | 1 / 2,368 |

The event is too rare for trials of this size to detect, and FAERS reporting may have been stimulated by the 2018 FDA warning. Weighing evidence like this is the critic agent's job.

## Evaluation

Three rounds. **Version 1** (December 4) measured accuracy on the 28 development pairs and drove the first fixes. **Version 2** (December 7) is the full evaluation: a held-out benchmark the system was never tuned on, signal-detection metrics with confidence intervals, significance tests, repeated runs, robustness, and checks of the claims and literature by code and by an independent model. **Version 3** (December 7) fixed the causes of the held-out misses and scored the result on a fresh test set.

### Evaluation design

**Case sets**

| Set | Cases | Source | Purpose |
|---|---|---|---|
| Development (`evals/cases.json`) | 28 | Hand-built from current FDA labels: 12 known signals, 3 confounded controls, 10 negative controls, 3 possible new signals | Designing and debugging. The fixes were made on these, so results here are optimistic. |
| **Held-out** (`evals/heldout.json`) | 42 | Published pharmacovigilance reference sets: **OMOP** (Ryan et al. 2013) and **EU-ADR** (Coloma et al. 2013), from the OHDSI MethodEvaluation package. 21 positive and 21 negative controls over 9 outcomes (liver injury, myocardial infarction, kidney injury, GI bleeding, anaphylaxis, agranulocytosis, aplastic anaemia, rhabdomyolysis, SJS) | The real test in version 2. Drawn with a fixed seed by `evals/build_heldout.py`; no development drug is reused. Its misses were studied after version 2, so since version 3 it is a **validation set**. |
| **Test** (`evals/test.json`) | 42 | A fresh draw from the same OMOP / EU-ADR reference sets (seed 7), 21 positive and 21 negative controls | The honest score since version 3. No drug shared with the development or held-out sets; never looked at while fixing. |
| Robustness (`evals/robustness.json`) | 10 | Development cases asked another way: a brand name (Lipitor, Ozempic) or other wording ("suicidal thoughts") | Does the answer depend on how the question is asked? |

**Systems**: single agent, multi-agent, multi-agent + critic; all Claude Haiku 5.5 with the same tools and rules.

**What is measured, and how**

| Dimension | Metric | How |
|---|---|---|
| Correctness | Accuracy against the acceptable answers; exact class; label status | Code, against the reference answer |
| Signal detection | **Sensitivity** (the safety metric: a missed signal is the costly error), specificity, PPV, NPV, F1, MCC, confusion matrix, per-class F1 | Code. Binary view used in signal-detection research: flagged = known or possible new signal |
| Uncertainty | 95% Wilson interval on every rate | Code (`evalkit/metrics.py`) |
| Are differences real? | McNemar's exact test, same cases, two systems | Code |
| Confidence | Agreement across 3 runs of the same case; accuracy when runs agree vs disagree | Code |
| Robustness | Same answer for a brand name or other wording | Code |
| Faithfulness: numbers | Every number in a claim appears in the evidence it cites (allowing for rounding) | Code (`evalkit/checks.py`) |
| Faithfulness: meaning | Each claim graded supported / partially / not supported **against its cited evidence only** | LLM judge, written rubric (`evalkit/judge.py`) |
| Relevancy | Are the papers read about this drug and event? Does the agent's own relevance label agree? | LLM judge, blind to the agent's labels; precision and Cohen's kappa |
| Process | All four sources consulted; confounding checked when FAERS met the screening rule; active comparator used; "on the label" based on the asked event or a given synonym | Code, from the tool log of each run |
| Judge reliability | Agreement of the main judge with a second judge, and with a person | Cohen's kappa |
| Operations | Cost and time per run, mean and 95th percentile; failure rate | Trace |

**The judge.** The main judge is `openai/gpt-5.4-mini` (`MODEL_JUDGE`), a different family from the Claude agents so it does not grade text written by its own kind. It sees only the cited evidence, not its own knowledge, and follows a written rubric. A second judge (`google/gemini-3.8-flash`) regrades a sample of 25 reports, and 30 claims are written to `human_review.csv` for a person to label: a judge is a model too, and its verdicts mean little until its agreement with people is known.

### Version 3: fixes from the held-out errors, scored on a fresh test set (December 7)

Version 2 showed the multi-agent system missing 6 of 21 real signals on the held-out set. We read every miss, found the causes, fixed them, and then scored the result on a **new test set** drawn afterwards. Looking at the held-out misses means the held-out set is no longer unseen, so it now serves as a **validation set** (to check the fixes and catch regressions). The fresh test set gives the honest score. This is the usual train / validation / test split.

**What caused the misses, and the fix for each**

| # | Cause found in the held-out misses | Example | Fix |
|---|---|---|---|
| 1 | Label matching was all-or-nothing: a broader or equivalent label term was either missed or a different event was accepted | tenofovir: label says "hepatotoxicity", case asks "drug-induced liver injury" | The Label Agent states a **match type** (exact, synonym, broader term that includes the event, narrower form, different event). Only the first four count as "on the label"; code rejects the rest |
| 2 | A labelled event was downgraded because FAERS was weak | enalaprilat + MI: on the label, 0 FAERS reports, answered no signal | **On the label means known signal**, whatever FAERS shows. Enforced by the writer's checks |
| 3 | Excluding co-reported drugs left a handful of reports, which was then called confounding | etodolac + AKI: 141 reports down to 12 | Confounding is "likely" only if **at least 10 reports and a quarter of the original** remain; otherwise "possible" |
| 4 | FAERS counted one term, while reports split the event across equivalent terms | "acute myocardial infarction" vs "myocardial infarction" | FAERS counts a **group of equivalent terms** (up to 5), resolved in the first step; code checks the agent used it |
| 5 | The wrong label was read | aspirin checked against a combination product (Excedrin) | Label search prefers a **single-ingredient** label |
| 6 | Unsure cases were closed as "no signal"; the critic made this worse | 9 of 21 positives ended as insufficient evidence with the critic | `insufficient_evidence` now means **"needs human review"**; when unsure between no signal and review, choose review. New **triage metrics** count review as flagged |
| 7 | "PubMed returned no papers" had nothing to cite | | Every search has its own **evidence ID** (`pubmed-search-...`, `trials-search-...`) |
| 8 | No unseen data left after the error analysis | | A **fresh test set**: 42 new OMOP / EU-ADR pairs (seed 7), no drug shared with the development or held-out sets (`evals/test.json`) |

The single-agent baseline received the same rules, so the comparison stays fair.

**Fresh test set (42 new pairs, never looked at)**: run `20261207-fix-v3-test`

| Measure | Single agent | Multi-agent (fixed) |
|---|---|---|
| **Correct** | 83% (35/42; 69–92) | **93%** (39/42; 81–98) |
| **Sensitivity** (signals flagged) | 85% (17/20; 64–95) | **90%** (19/21; 71–97) |
| Specificity | 86% (18/21; 65–95) | **95%** (20/21; 77–99) |
| F1 / MCC | 0.85 / 0.71 | **0.93 / 0.86** |
| Triage sensitivity (signal or needs review) | 100% (20/20) | 100% (21/21) |
| **Sent to human review** | 15% (6/41) | **38%** (16/42) |
| Claims whose numbers match the evidence (code) | 89% | **99%** |
| Claims supported by their evidence (judge, 32 of 42 reports) | not judged | 81% supported, 18% partly, 1% not |
| Cost / time per run | $0.006, 12 s | $0.011, 19 s |

McNemar: the multi-agent system was right on 4 cases the single agent missed and wrong on none it got right (p = 0.125, not significant with 42 cases).

**Validation: the old held-out set, multi-agent before and after the fixes**: run `20261207-fix-v3-validation`

| Measure | Version 2 | Version 3 |
|---|---|---|
| Correct | 81% (34/42) | **88%** (37/42) |
| **Sensitivity** | 71% (15/21) | **95%** (20/21) |
| Specificity | **90%** (19/21) | 81% (17/21) |
| Sent to human review | 17% (7/42) | 40% (17/42) |

- **Fixed (6 of the 9 held-out misses):** tenofovir, enalaprilat, etodolac, chlorothiazide, fenoprofen (now known signals) and adenosine (now sent for review instead of a false new signal). Levetiracetam on the development set is fixed too.
- **Still wrong:** orlistat + AKI (called known; the reference says negative) and aspirin + anaphylaxis (now "needs review" rather than "no signal": the aspirin label words it as a severe allergic reaction with shock, not "anaphylaxis", which is the event-wording gap below).
- **New errors:** three held-out negatives are now flagged (paromomycin, sotalol, propafenone), and on the development set ciprofloxacin + retinal detachment is called known. Three development negatives (levothyroxine, montelukast, amlodipine) went to "needs review", which the development set does not accept, so development accuracy fell from 96% to 86%.

**What version 3 shows**

1. **The safety metric improved, on data the fixes never saw.** Sensitivity on the fresh test set is 90%, and every real signal (21 of 21) either was flagged or reached a person.
2. **The price is reviewer workload.** About 4 in 10 cases now go to human review, against about 1 in 6 before. Most are negative controls with too little evidence either way. That is the right direction for screening, where a missed signal is the costly error, but the review rate is now the number to bring down.
3. **The multi-agent design now leads the single agent** on every correctness measure on the fresh test set, and its claims carry the right numbers far more often (99% vs 89%). With 42 cases the difference is not statistically significant.
4. **Fixes moved errors as well as removing them.** Seven validation cases were fixed and seven got worse. Only a validation set and a separate test set make this visible.

**Spend for version 3:** $1.81 (trial $0.08, validation $0.76, test $0.70, judge $0.27). To save credit, the critic and repeated runs were not rerun, and the judge stopped at its cost cap after 32 of 42 test reports.

**Next:** bring down the review rate without losing sensitivity (for example, close a case as no signal when FAERS is clearly below the screening rule, the event is off the label and the literature is empty); add a synonym map for event wording; rerun the critic under the new rules; and a larger test set for statistical power.

### Results (version 2)

Run `20261207-eval-v2`: 360 agent runs and 303 judge calls, **$5.55** in total. Full report: [`evals/results/20261207-eval-v2/report.md`](evals/results/20261207-eval-v2/report.md). Rates show (correct/total; 95% interval).

**Held-out set (42 OMOP / EU-ADR pairs, never tuned on)**

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| **Correct** | **83%** (35/42; 69–92) | 81% (34/42; 67–90) | 74% (31/42; 59–85) |
| **Sensitivity** (signals flagged) | **95%** (19/20; 76–99) | 71% (15/21; 50–86) | 52% (11/21; 32–72) |
| Specificity | 80% (16/20; 58–92) | 90% (19/21; 71–97) | **95%** (20/21; 77–99) |
| Precision (PPV) | 83% | 88% | 92% |
| F1 / MCC | **0.88 / 0.76** | 0.79 / 0.63 | 0.67 / 0.53 |
| Runs with no valid answer | 2 | 0 | 0 |

**Development set (28 pairs, designed on)**

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| **Correct** | 86% (24/28; 69–94) | **96%** (27/28; 82–99) | 89% (25/28; 73–96) |
| Sensitivity | 100% (15/15) | 100% (15/15) | 100% (15/15) |
| Specificity | 82% (9/11) | 100% (13/13) | 100% (12/12) |
| Runs with no valid answer | 2 | 0 | 1 |

**Is any system better?** McNemar's test finds **no significant difference** between any two systems on either set (p from 0.38 to 1.0). With 28 to 42 cases, only large differences could be detected.

**Confidence from repeated runs** (multi-agent, 3 runs per case)

| Set | Same answer every run | Signal decision flipped | Correct when all 3 agree | Correct when they split |
|---|---|---|---|---|
| Development | 75% (21/28) | 4% (1/28) | 100% (21/21) | 86% (6/7) |
| Held-out | 74% (31/42) | 5% (2/42) | **87%** (27/31) | **64%** (7/11) |

**Robustness**: same answer as the original wording in 6 of 10 variants; the same signal decision in 8 of 10.

**Faithfulness of claims**

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Citations to evidence that exists | 100% (enforced by code) | 100% | 100% |
| Claims whose numbers all match the cited evidence (code) | 95% (297/314) | 95% (338/354) | 96% (319/332) |
| Claims supported by their cited evidence (judge) | **76%** (331/433) | 64% (351/549) | 61% (294/483) |
| Partly supported | 16% | 26% | 31% |
| Not supported | 7% | 11% | 8% |

**Relevancy of the literature**: 96% of the 814 papers retrieved were about the drug or the event (52% directly about both). But the Literature Agent's own relevance labels agreed with the judge's only 47% of the time (kappa 0.25).

**Process**: every system checked confounding whenever FAERS met the screening rule (100%). "On the label" rested on the asked event or a given synonym in 76% to 86% of runs; the rest relied on broader terms the agent added (12 cases).

**Judge reliability**: the two judges gave the same verdict on 79% of 172 claims (kappa 0.53; 0.59 for supported vs not), which is moderate agreement. The human labels are still pending.

**Cost and time per run**: single agent $0.008, 17 s; multi-agent $0.010, 17 s; with critic $0.017, 37 s.

### What version 2 found

1. **The held-out set reversed the development-set story.** On the development set the multi-agent system was best (96%). On pairs it was never tuned on, all three systems are statistically tied, and the single agent is ahead on sensitivity. The rules added after version 1 were made to stop false alarms on development cases; on new pairs they also stopped true signals. This is overfitting to the development set, and only a held-out set could show it.
2. **The critic trades sensitivity for specificity.** With the critic, 9 of 21 known positive controls ended as `insufficient_evidence`. Sensitivity fell to 52% while specificity rose to 95%. For screening, where a missed signal is the costly error, that is the wrong trade. If `insufficient_evidence` were sent to a human reviewer instead of being treated as "no signal", the critic version would catch 20 of 21 positives (specificity 12 of 21) and the plain multi-agent 18 of 21 (specificity 15 of 21).
3. **Agreement between runs is a usable confidence score.** On the held-out set, the answer was right 87% of the time when all three runs agreed and 64% when they split. Splits are a cheap way to choose which cases a person sees first.
4. **Claims that something was not found have nothing to cite.** The most common unsupported claim was "PubMed returned no papers", citing the label: a search that finds nothing returns no evidence ID. Claims summarising the literature ("7 of 10 papers support") have the same problem: they rest on the agent's classification, not on one piece of evidence. Both need evidence IDs of their own.
5. **The Label Agent broadens terms too readily**, seen in 12 cases: when the exact event is absent, it searches broader terms and reports a match. This is the levetiracetam problem from version 1, and it happens more often than one case suggested.
6. **Event wording is a weak point.** Two of the 10 robustness variants ("Achilles tendon rupture", "suicidal thoughts") stopped at the first step, because the event lookup needs a term FAERS uses. It needs a synonym map from everyday and more specific wording to FAERS terms.
7. **Run-to-run variation is large.** The same 28 development cases gave the single agent 79% in version 1 and 86% here, and the critic 96% and then 89%. A single run is not a result; repeats and intervals are needed.

**What to fix next**: evidence IDs for empty searches and for code-computed summaries; keep the Label Agent to the asked event and given synonyms, or flag added terms; a synonym map for event wording; treat `insufficient_evidence` as "needs human review" and tune the critic for sensitivity; a larger held-out set for statistical power. Then rerun this evaluation on a fresh held-out sample.

**Still to do by a person**: label the 30 claims in `evals/results/20261207-eval-v2/human_review.csv` (column `your_verdict`: supported, partially_supported or not_supported) and run `pv-eval-report` again to get the judge's agreement with a human.

### Version 1: development set only (December 4)

The sections below are the first round, kept as a record of what the first evaluation found and what was fixed.

**Reference set** (`evals/cases.json`): 28 drug-event pairs with known answers.

| Category | Cases | Example | Expected |
|---|---|---|---|
| Known signals | 12 | dapagliflozin + Fournier's gangrene | known_signal |
| Confounded controls | 3 | atorvastatin + Fournier's gangrene | no_signal |
| Negative controls | 10 | levothyroxine + Stevens-Johnson syndrome | no_signal |
| Possible new signals | 3 | semaglutide + optic ischaemic neuropathy (on the EU label since 2025, not the US label) | possible_new_signal |

Label status was read from the current FDA label and checked against the snippet. Where a careful reviewer could reasonably answer differently (thin data, mixed literature), `acceptable` also allows `insufficient_evidence`.

**Systems compared**, all on Claude Haiku 5.5 with the same tools, normalization, classification rules and citation check:

- **Single agent**: one agent with every tool
- **Multi-agent**: four specialists in parallel, then the writer
- **Multi-agent + critic**: the same, plus the critic with up to 2 revisions

#### Version 1 results

Run `20261204-173622` (after the fixes below), 84 runs, $1.20 in total:

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| **Classification correct** | 79% (22/28) | **96% (27/28)** | **96% (27/28)** |
| Exactly the expected class | 79% | **89%** | 68% |
| Known signals | 83% (10/12) | 100% | 100% |
| Confounded controls | 67% (2/3) | 100% | 100% |
| Negative controls | 80% (8/10) | 100% | 90% |
| Possible new signals | 67% (2/3) | 67% | 100% |
| Label status correct | 79% | 89% | 86% |
| Runs with no valid answer | 5 | 0 | 0 |
| Cost per case | $0.013 | **$0.011** | $0.019 |
| Time per case | 22 s | 18 s | 40 s |

#### Before and after the fixes

The evaluation was run twice on the same 28 cases: once on the first version (`20261204-165146`, "before"), and again after fixing what that run exposed (`20261204-173622`, "after").

**Classification correct, all 28 cases:**

| System | Before | After | Change |
|---|---|---|---|
| Single agent | 75% (21/28) | 79% (22/28) | +4 points |
| Multi-agent | 68% (19/28) | **96% (27/28)** | +28 points |
| Multi-agent + critic | 71% (20/28) | **96% (27/28)** | +25 points |

In the first run, 6 multi-agent runs (P01–P03, with and without the critic) stopped because the OpenRouter account ran out of credit, so they count as misses. A fairer comparison leaves out those 3 cases:

**Classification correct, the 25 cases every system completed in both runs:**

| System | Before | After | Change |
|---|---|---|---|
| Single agent | 72% (18/25) | 80% (20/25) | +8 points |
| Multi-agent | 76% (19/25) | **100% (25/25)** | +24 points |
| Multi-agent + critic | 80% (20/25) | **96% (24/25)** | +16 points |

**By category (before → after):**

| Category | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Known signals (12) | 11 → 10 | 11 → 12 | 12 → 12 |
| Confounded controls (3) | 2 → 2 | 2 → 3 | 2 → 3 |
| Negative controls (10) | 5 → 8 | 6 → 10 | 6 → 9 |
| Possible new signals (3) | 3 → 2 | 0 → 2 (credit) | 0 → 3 (credit) |
| Runs with no valid answer | 1 → 5 | 4 → 0 | 3 → 0 |
| Cost per case | $0.007 → $0.013 | $0.009 → $0.011 | $0.015 → $0.019 |

Most of the gain came from the **negative and confounded controls**: the first version called too many harmless pairs signals.

#### What we fixed

The first run's misses showed four failure modes. Each fix is in code or in the agents' instructions, and is covered by a test.

1. **Confounding by indication.** metformin + Fournier's gangrene stayed disproportionate (ROR 6.6) even with every SGLT2 inhibitor left out: diabetes itself is a risk factor for the event. The FAERS Analyst now compares against an **active comparator** (another drug for the same disease) when the disease could explain the event, and code rejects a comparator that is the drug itself. It also leaves out whole drug classes, not single members, when it checks co-reported drugs.
2. **A loose definition of "possible new signal".** It allowed mixed literature alone, so pairs that did not meet the FAERS screening rule (semaglutide + suicidal ideation, ciprofloxacin + retinal detachment) were flagged. Code (`new_signal_supported`) now requires one of: FAERS disproportionality that survives both confounding checks, literature that consistently supports an association, or more events on the drug in trials. Otherwise the writer's answer is rejected and sent back.
3. **A critic that never approved.** Every issue sent the draft back, so drafts went round until the revision limit. Issues now have a severity (`must_fix` or `minor`), only `must_fix` sends a draft back, and a re-review checks whether the earlier issues were fixed instead of starting over.
4. **Answers cut off or rejected for length.** Revisions failed because a rationale ran to 900 characters, and some answers were truncated with fields missing. Length limits are now stated in words in the instructions, the rejection message gives the actual length, and the model may write up to 4,096 tokens per answer.

The single agent and the critic got the same rule changes in their instructions, so the comparison still measures the design, not who got the better rules. The single agent's answers became more accurate, but it failed to produce a valid answer more often (5 runs), because its one large answer now has more rules to satisfy.

#### Reading the results honestly

- **The specialists matter most.** Multi-agent beat the single agent by 17 points. The single agent's main weakness: it must write the whole report in one structured answer with all the evidence in its context, and in 5 of 28 cases it never produced a valid one (fields missing or malformed after 16 tries). Each specialist writes a small, checkable answer instead.
- **The critic did not raise accuracy here.** It made the writer more cautious (more `insufficient_evidence`, which is why exact matches fall to 68%), caught the possible new signal the plain multi-agent missed, and cost 70% more and twice the time. Its value is review quality rather than the label, which this score does not fully measure.
- **The fixes were designed on these same 28 cases**, so the "after" numbers are optimistic. A fresh, held-out set is the proper test.
- **28 cases is small.** One case is 3.6 points.
- **Remaining misses**: levetiracetam + rhabdomyolysis was called a known signal because the Label Agent, finding no "rhabdomyolysis" on the label, widened its search to "myalgia" and "muscle weakness". Broader terms are not the same event. Levothyroxine + Stevens-Johnson syndrome got `insufficient_evidence` from the critic version (expected `no_signal`).

Results, per-run rows and the scored summary are in `evals/results/<run>/`. Traces are in `runs/` (git-ignored).

## Known limitations

- **No deduplication.** openFDA counts reports, and one case can appear more than once.
- **Drug role.** A report counts for a drug whether it was the suspect or a concomitant drug; openFDA cannot tie the role to one drug in a report.
- **Term spelling.** FAERS stores MedDRA terms in upper case with `^` for apostrophes (`FOURNIER^S GANGRENE`). openFDA rejects `^` in exact searches, so those terms use a phrase search instead.
- **Harmonized reports only.** Drugs are found through openFDA's `substance_name`, which only exists on reports openFDA could link to a product.
- **Trial reporting thresholds.** Non-serious trial events are listed only above a frequency threshold (often 5%), so a missing term is not a zero.
- FAERS shows reporting disproportionality, not incidence or causation.
- **Model judgment varies.** The same input can lead to different tool choices between runs; classifications are mostly stable, but not always.
- **Synonyms can be too broad.** An agent looking for an event on the label may accept a related but different term. Since version 3 it must state a match type, which code checks, but the type is still the model's judgment (4 test cases rested on terms the agent added).
- **Many cases go to human review.** In version 3, about 40% of cases are `insufficient_evidence`, mostly negative controls.
- **Event wording.** The event must map to a term FAERS uses; everyday wording ("suicidal thoughts") can stop a run.
- **The judge is unvalidated against people** until the human labels are in; two judges agree only moderately (kappa 0.53).
- **The reference sets date from 2013.** Labels and evidence have changed since for some held-out pairs.

## Layout

```
src/pv_agents/
  schemas.py        typed objects passed between tools, agents and MCP clients
  config.py         settings from environment variables / .env
  cache.py          SQLite response cache
  http.py           shared client: caching, rate limits, retries, key handling
  mcp_server.py     MCP server: standard envelope, tools, methodology resource, assess_signal prompt
  methodology.md    served as pv://methodology
  llm.py            chat model per agent role, through OpenRouter
  cli.py            pv-assess command
  evaluate.py       pv-eval: runs the systems on the case sets
  ui/
    app.py          pv-ui: the Streamlit app
    data.py         what the app shows: saved runs, trace, FAERS table, evaluation table
  evalkit/
    metrics.py      sensitivity, specificity, Wilson intervals, McNemar, kappa, stability
    checks.py       code checks: numbers in claims, process steps
    judge.py        pv-judge: faithfulness and relevancy by an independent model
    report.py       pv-eval-report: every metric to report.md and metrics.json
    artifact.py     what each run saves for the checks
  agents/
    toolbox.py      MCP client the agents share; the one envelope reader
    base.py         agent loop, answer checks, evidence store
    faers_agent.py  label_agent.py  literature_agent.py  trials_agent.py
    writer_agent.py report writer with classification rules
    graph.py        LangGraph orchestrator: normalize, parallel specialists, writer
    trace.py        trace log, cost and tool-call limits
    report.py       Markdown and JSON output
  tools/
    stats.py        PRR, ROR, confidence intervals, Yates chi-square
    faers.py        openFDA event counts and term resolution
    label.py        label retrieval and event search
    pubmed.py       PubMed search and abstract parsing
    trials.py       ClinicalTrials.gov search and per-arm adverse events
    rxnorm.py       drug name normalization
    text.py         event term matching shared by label and trials
evals/
  cases.json        development set (28)
  heldout.json      held-out set from OMOP / EU-ADR (42), validation since version 3; build_heldout.py rebuilds it
  test.json         fresh test set from OMOP / EU-ADR (42), no shared drugs: build_heldout.py --set test --seed 7
  robustness.json   development cases asked another way (10)
  results/<run>/    results.jsonl, judgments.jsonl, report.md, metrics.json, human_review.csv
docs/
  project-summary.md  problem, design, results and lessons in two pages
scripts/
  demo_tools.py     every tool for one pair, no model
  mcp_smoke.py      every tool through the MCP server over stdio
tests/              offline unit tests (agents use a scripted model); test_live.py hits the real
                    APIs; test_llm.py runs the agents with a real model
```
