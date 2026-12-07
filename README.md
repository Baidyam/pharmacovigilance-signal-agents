# pv-signal-agents

A multi-agent system for pharmacovigilance signal assessment. Ask "Is there a safety signal for drug X and event Y?" and specialist agents gather FAERS statistics, label status, published literature and clinical trial results in parallel. A critic agent then checks every claim against that evidence before a cited report is written. The system supports a human safety reviewer; it never asserts causality.

The tools are also published as an **MCP server**, so Claude Desktop, Claude Code, LangGraph or any other MCP client can use them directly.

## Status

| Stage | Scope | State |
|---|---|---|
| Day 1 | Tools and data layer: RxNorm, FAERS, label, PubMed, statistics, cache | Done |
| MCP | ClinicalTrials.gov tool; all tools served over MCP (stdio and HTTP) | Done |
| Day 2 | Specialist agents, report writer, LangGraph orchestrator, trace and cost limit | Done |
| Day 3 | Critic, revision loop, single-agent baseline, evaluation set and scoring | Done |
| Day 4 | Streamlit UI, results write-up | Next |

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
uv pip install --python ~/.venvs/pv-multi-agent -e ".[dev]"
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

Run the evaluation (28 pairs, 3 systems, about $1):

```bash
pv-eval                                  # everything; results in evals/results/<time>/
pv-eval --systems critic --ids K01,C01   # a subset
```

Run every tool for one drug-event pair, with no model involved:

```bash
python scripts/demo_tools.py "Farxiga" "Fournier's gangrene" --synonym "necrotizing fasciitis"
```

API responses are cached in `~/.cache/pv-signal-agents` (change it with `PV_CACHE_DIR`).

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

### Results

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

### Before and after the fixes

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

### What we fixed

The first run's misses showed four failure modes. Each fix is in code or in the agents' instructions, and is covered by a test.

1. **Confounding by indication.** metformin + Fournier's gangrene stayed disproportionate (ROR 6.6) even with every SGLT2 inhibitor left out: diabetes itself is a risk factor for the event. The FAERS Analyst now compares against an **active comparator** (another drug for the same disease) when the disease could explain the event, and code rejects a comparator that is the drug itself. It also leaves out whole drug classes, not single members, when it checks co-reported drugs.
2. **A loose definition of "possible new signal".** It allowed mixed literature alone, so pairs that did not meet the FAERS screening rule (semaglutide + suicidal ideation, ciprofloxacin + retinal detachment) were flagged. Code (`new_signal_supported`) now requires one of: FAERS disproportionality that survives both confounding checks, literature that consistently supports an association, or more events on the drug in trials. Otherwise the writer's answer is rejected and sent back.
3. **A critic that never approved.** Every issue sent the draft back, so drafts went round until the revision limit. Issues now have a severity (`must_fix` or `minor`), only `must_fix` sends a draft back, and a re-review checks whether the earlier issues were fixed instead of starting over.
4. **Answers cut off or rejected for length.** Revisions failed because a rationale ran to 900 characters, and some answers were truncated with fields missing. Length limits are now stated in words in the instructions, the rejection message gives the actual length, and the model may write up to 4,096 tokens per answer.

The single agent and the critic got the same rule changes in their instructions, so the comparison still measures the design, not who got the better rules. The single agent's answers became more accurate, but it failed to produce a valid answer more often (5 runs), because its one large answer now has more rules to satisfy.

### Reading the results honestly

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
- **Synonyms can be too broad.** An agent looking for an event on the label may accept a related but different term.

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
scripts/
  demo_tools.py     every tool for one pair, no model
  mcp_smoke.py      every tool through the MCP server over stdio
tests/              offline unit tests (agents use a scripted model); test_live.py hits the real
                    APIs; test_llm.py runs the agents with a real model
```
