# pharmacovigilance-signal-agents

**A multi-agent system that screens drug safety signals in seconds, with every claim traced to its source.**

Ask *"Is there a safety signal for drug X and adverse event Y?"* Four specialist agents check FDA adverse event reports, the drug label, PubMed and ClinicalTrials.gov in parallel. A writer turns their findings into a cited report, and code checks every answer before it is accepted. About 1 cent and 20 seconds per question.

> A screening aid for a human safety reviewer. It never asserts causality.

---

## The problem

Pharmacovigilance teams must decide, pair by pair, whether a drug and an adverse event show a **safety signal**. A sound answer weighs four sources that live in four different systems:

| Source | Question it answers |
|---|---|
| FDA Adverse Event Reporting System (FAERS) | Is the event reported more often with this drug than with others, even after removing likely confounders? |
| FDA drug label | Is the event already a known, labelled risk? |
| Published literature | Do case reports and studies support an association? |
| Clinical trials | Did the event occur more on the drug than on the comparator? |

Doing this by hand takes hours per pair, and the reasoning is hard to audit. A general chatbot is faster but invents numbers and citations, which is unacceptable in drug safety.

## The solution

| Principle | How it is built in |
|---|---|
| **Specialists, not one generalist** | Four agents, each with only its own tools, work in parallel; a writer combines their findings |
| **Code does the math** | Disproportionality (PRR, ROR, confidence intervals) is computed in tested Python; models do judgment and wording only |
| **Every claim is cited and checked** | Each piece of evidence has an ID; code rejects any answer that cites an ID no tool returned, or breaks a classification rule |
| **Safety-first output** | Four classes: known signal, possible new signal, no signal, or *needs human review* when the evidence is thin |
| **Tools anyone can reuse** | All data tools are an MCP server, usable from Claude Desktop, Claude Code or any agent framework |
| **Measured, not assumed** | Three system designs compared on published benchmark sets, with confidence intervals and significance tests |

**Result on a fresh test set of 42 published drug-event pairs** (never seen during development):

| | Single agent | **Multi-agent** |
|---|---|---|
| Correct | 83% | **93%** |
| Sensitivity (real signals caught) | 85% | **90%** |
| Specificity (false alarms avoided) | 86% | **95%** |
| Claims whose numbers match their evidence | 89% | **99%** |
| Cost per assessment | $0.006 | $0.011 |

---

## The three systems

All three use the same model (Claude Haiku 5.5), the same tools, the same classification rules and the same code checks, so the comparison measures the **design**.

### 1. Single agent (baseline)

One agent holds every tool and writes the whole report in one structured answer.

```mermaid
flowchart LR
    Q["Drug + event"] --> N["Normalise<br/>(code)"]
    N --> A["Single agent<br/>all 9 tools"]
    A --> C{"Code checks<br/>citations + rules"}
    C -- "rejected: reasons sent back" --> A
    C -- "accepted" --> R["Cited report"]
```

### 2. Multi-agent (recommended)

Four specialists run in parallel, each with only its own tools and a small, checkable answer. A writer combines them.

```mermaid
flowchart LR
    Q["Drug + event"] --> N["Normalise<br/>(code)"]
    N --> F["FAERS analyst"]
    N --> L["Label agent"]
    N --> Li["Literature agent"]
    N --> T["Trials agent"]
    F --> W["Report writer"]
    L --> W
    Li --> W
    T --> W
    W --> R["Cited report"]
```

### 3. Multi-agent + critic

The same, plus a critic that reads each claim next to the evidence it cites and can send the draft back (at most 2 revisions).

```mermaid
flowchart LR
    Q["Drug + event"] --> N["Normalise<br/>(code)"]
    N --> S["4 specialists<br/>in parallel"]
    S --> W["Report writer"]
    W --> K["Critic"]
    K -- "must-fix issues" --> W
    K -- "approve" --> R["Cited report"]
```

**Inside every agent.** The model must call a tool on every turn and ends by calling `submit_finding` with a typed (Pydantic) answer. Code checks it: every cited evidence ID was returned by a tool in that run, plus the agent's own rules. A rejected answer goes back with the reasons. Turns, tool calls and cost are capped.

| Agent | Tools | What the model judges | What code enforces |
|---|---|---|---|
| FAERS analyst | `faers_disproportionality`, `faers_co_reported_drugs` | Which co-reported drugs to exclude; whether confounding explains the signal | Confounding must be checked when the screening rule is met; "likely confounding" needs at least 10 reports and a quarter of the original left; the main query must use the equivalent-term group |
| Label agent | `check_label_for_event` | Which label terms match, and how closely (exact, synonym, broader, narrower, different) | Cannot claim "listed" without a tool match; a different event does not count |
| Literature agent | `search_literature` | Study type, relevance and direction of each paper | Every paper returned must be classified |
| Trials agent | `search_clinical_trials`, `get_trial_adverse_events` | Which trials to open; drug vs comparator arm | A trial can only be compared after its adverse events were fetched |
| Report writer | none | Classification and cited claims | An event on the label is a known signal; a new signal needs evidence that survives confounding checks; every citation exists |
| Critic | none | Does each claim match its evidence; numbers; causal wording | A verdict must match its issues |

---

## What we built

### Data layer

All public and free; no company or patient-level data in this repo.

| Source | Used for |
|---|---|
| openFDA drug event (FAERS) | Report counts for the 2×2 table; co-reported drugs |
| openFDA drug label | Whether and where the event is on the label |
| NCBI E-utilities (PubMed) | Case reports and studies |
| ClinicalTrials.gov API v2 | Trials of the drug and per-arm adverse events |
| RxNorm (NLM RxNav) | Brand or misspelled name to ingredient |

One HTTP layer handles caching (SQLite), rate limits, retries and key handling; API keys never appear in logs.

### MCP server: 9 tools, one envelope

`pv-mcp` serves every tool over the Model Context Protocol (stdio or HTTP).

| Tool | Returns |
|---|---|
| `normalize_drug` | Ingredient(s) for a brand, generic or misspelled name, with match confidence |
| `resolve_adverse_event` | The exact FAERS term and related terms |
| `faers_disproportionality` | 2×2 table, PRR, ROR, 95% CIs, chi-square, Evans screening rule; optional exclusions and equivalent-term groups |
| `faers_co_reported_drugs` | Drugs most often co-reported with this drug and event |
| `compute_disproportionality` | The same statistics for any 2×2 table (no network) |
| `check_label_for_event` | Listed or not, which sections, a snippet each, label version |
| `search_literature` | PubMed papers with PMID, year, type and abstract |
| `search_clinical_trials` | Trials of the drug, largest first |
| `get_trial_adverse_events` | Per-arm counts for chosen events in one trial |

Plus a resource (`pv://methodology`) and a prompt (`assess_signal`).

Every result and every error comes in **one standard envelope**, so a client needs one reader for all tools:

```json
{
  "tool": "faers_disproportionality",
  "status": "ok",
  "summary": "dapagliflozin + FOURNIER^S GANGRENE: 491 reports, ROR 81.4 (73.7-89.8), screening rule met",
  "evidence_ids": ["faers-dapagliflozin-fournier-s-gangrene"],
  "warnings": [],
  "provenance": {"source": "openFDA drug event (FAERS)", "retrieved_at": "2026-11-29T18:02:11Z",
                 "from_cache": true, "data_as_of": "2026-10-28"},
  "error": null,
  "data": {"...": "typed, tool-specific result"}
}
```

Design choices: task-shaped tools (counts and statistics in one call), bounded typed inputs, provenance on every result, read-only annotations, retryable error codes, small outputs, local-only HTTP binding.

### Agents and orchestration

- **LangGraph** graph with a fixed flow: normalise, four specialists in parallel, writer, optional critic loop.
- **Normalisation in code**: RxNorm resolves the drug; the event is matched to its FAERS term, and equivalent terms (up to 5) are grouped so reports split across terms are counted together.
- **Trace and cost control**: every model and tool call is logged with time, tokens and cost; each run stops at a cost limit (default $0.10) and a tool-call limit. Runs are saved as a Markdown report, a JSON record and a trace.

### Observability

Two layers, both optional and both off unless configured:

- **Langfuse tracing** (`tracing.py`): each assessment is one trace. The root span holds the case and outcome; under it, one span per agent, a generation for every model call (messages, tokens, cost) and a span for every tool call (envelope status, cache hit). Answer checks appear as guardrail spans, flagged when they reject an answer. Each trace is scored with its outcome, critic verdict, unresolved issues and classification. `pv-assess` prints the trace link, and the run record stores it.
- **Metrics and Grafana** (`telemetry.py`, `observability/`): the CLI, app, evaluator and MCP server send OpenTelemetry metrics to a local collector; Prometheus stores them and Grafana shows three provisioned dashboards:
  - **Overview**: runs, answered share, out-of-scope questions by reason, model refusals, failed runs, run latency percentiles, cost per run, spend and tokens, critic verdicts, rejected answers by reason, budget stops.
  - **System health**: public API request rate, errors, latency, retries, 429 waits and cache hit rate per host; MCP tool errors and latency; model call errors; collector status.
  - **Agents and models**: latency, tokens, cost and errors per agent and per model.

  Five alert rules are provisioned (pipeline down, API error rate, model errors, failed runs, refusals); add a contact point in Grafana to receive them.

Counts on the dashboards come from Prometheus `increase()`, which estimates over the chosen window and can read a little high on new series. Exact figures are in the run records (`runs/`) and Langfuse.

### Evaluation kit

`pv-eval` runs the systems on case sets; `pv-judge` grades claims and literature with an independent model; `pv-eval-report` computes every metric into `report.md` and `metrics.json`. Details below.

### Streamlit app

`pv-ui` opens a web app:

- **Assess a pair**: watch a live pipeline diagram as each agent works, with a cost meter; then a verdict card, what each source found, claims filtered by source with their evidence in a popover, an agent timeline chart, and downloads.
- **Saved runs**: reopen any earlier run at no cost.
- **Evaluation results**: headline numbers and an interactive chart of every system and version, with confidence intervals.

---

## Evaluation

### Case sets

| Set | Cases | Source | Role |
|---|---|---|---|
| Development (`evals/cases.json`) | 28 | Hand-built from current FDA labels: known signals, confounded controls, negative controls, possible new signals | Designing and debugging; results here are optimistic |
| Validation (`evals/heldout.json`) | 42 | **OMOP** (Ryan et al. 2013) and **EU-ADR** (Coloma et al. 2013) reference sets: 21 positive and 21 negative controls over 9 outcomes | Was the held-out test until its errors were analysed; now used to check fixes |
| **Test** (`evals/test.json`) | 42 | A fresh draw from the same reference sets, no drug shared with the other sets | **The honest score**; never looked at while fixing |
| Robustness (`evals/robustness.json`) | 10 | Development cases asked another way (brand name, everyday wording) | Does the answer depend on wording? |

### Metrics

| Dimension | Metric | Measured by |
|---|---|---|
| Correctness | Accuracy against acceptable answers; exact class; label status | Code |
| Signal detection | **Sensitivity** (the safety metric), specificity, PPV, NPV, F1, MCC, per-class F1, confusion matrix | Code |
| Triage | Real signals that were flagged *or* sent to human review; share sent to review | Code |
| Uncertainty | 95% Wilson interval on every rate | Code |
| Are differences real? | McNemar's exact test on paired cases | Code |
| Confidence | Agreement across 3 repeated runs; accuracy when runs agree vs split | Code |
| Robustness | Same answer for a brand name or other wording | Code |
| Faithfulness: numbers | Every number in a claim appears in its cited evidence | Code |
| Faithfulness: meaning | Each claim graded supported / partly / not supported against its cited evidence only | LLM judge (`openai/gpt-5.4-mini`, a different model family) |
| Relevancy | Are retrieved papers about this drug and event; agreement with the agent's own labels | LLM judge; precision, Cohen's kappa |
| Process | All four sources used; confounding checked when required; label match based on the asked event | Code, from the tool log |
| Judge reliability | Agreement with a second judge (`google/gemini-3.8-flash`) and with a person | Cohen's kappa |
| Operations | Cost and time per run (mean, 95th percentile); failure rate | Trace |

### Results

Rates show (right/total; 95% interval). Full reports are in [`evals/results/`](evals/results/).

**Fresh test set: 42 OMOP / EU-ADR pairs** ([report](evals/results/20261207-fix-v3-test/report.md))

| Measure | Single agent | Multi-agent |
|---|---|---|
| **Correct** | 83% (35/42; 69–92) | **93%** (39/42; 81–98) |
| **Sensitivity** | 85% (17/20; 64–95) | **90%** (19/21; 71–97) |
| Specificity | 86% (18/21; 65–95) | **95%** (20/21; 77–99) |
| F1 / MCC | 0.85 / 0.71 | **0.93 / 0.86** |
| Triage sensitivity (flagged or sent to review) | 100% (20/20) | 100% (21/21) |
| Sent to human review | 15% | 38% |
| Claims whose numbers match the evidence | 89% (152/170) | **99%** (182/183) |
| Claims supported by their evidence (judge, 32 reports) | not judged | 81% supported, 18% partly, 1% not |
| Mean cost / time per run | $0.006 / 12 s | $0.011 / 19 s |

McNemar: the multi-agent system was right on 4 cases the single agent missed, and wrong on none it got right (p = 0.125; not significant with 42 cases).

**Validation set: multi-agent before and after the error-analysis fixes** ([report](evals/results/20261207-fix-v3-validation/report.md))

| Measure | Before | After |
|---|---|---|
| Correct | 81% (34/42) | **88%** (37/42) |
| **Sensitivity** | 71% (15/21) | **95%** (20/21) |
| Specificity | 90% (19/21) | 81% (17/21) |
| Sent to human review | 17% | 40% |

**All three systems, before the fixes: held-out set** ([report](evals/results/20261207-eval-v2/report.md))

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Correct | 83% (35/42) | 81% (34/42) | 74% (31/42) |
| Sensitivity | **95%** (19/20) | 71% (15/21) | 52% (11/21) |
| Specificity | 80% (16/20) | 90% (19/21) | **95%** (20/21) |
| Claims supported by evidence (judge) | **76%** | 64% | 61% |
| Mean cost per run | $0.008 | $0.010 | $0.017 |

- **Confidence from repeats** (multi-agent, 3 runs per case): right 87% of the time when all three runs agreed and 64% when they split, so a split is a cheap flag for human attention.
- **Robustness**: the same signal decision in 8 of 10 reworded questions.
- **Literature relevancy**: 96% of 814 retrieved papers were about the drug or the event.
- **Judge reliability**: two judges agreed on 79% of claims (kappa 0.53, moderate); a human check is pending.

### How the results changed, and what it taught us

| Round | What happened |
|---|---|
| 1. Development set | Multi-agent reached 96% on the 28 cases it was designed on |
| 2. Held-out benchmark | On 42 unseen published pairs it fell to 81%, with only **71% sensitivity**, behind the single agent. The rules added in round 1 had **overfitted** to the development set |
| 3. Error analysis + fresh test | Every miss was traced to a cause and fixed. On a new test set the multi-agent system reached **93% correct and 90% sensitivity**, ahead of the single agent |

The causes found in round 2, and their fixes:

1. **Label matching was all-or-nothing** (label says "hepatotoxicity", case asks "drug-induced liver injury") → the Label agent states a match type; only exact, synonym, broader or narrower terms count.
2. **A labelled event was downgraded by weak FAERS data** → an event on the label is a known signal, enforced by code.
3. **Over-exclusion was called confounding** (141 reports down to 12) → "likely confounding" needs at least 10 reports and a quarter of the original left.
4. **FAERS counted a single term** → equivalent terms are grouped.
5. **The wrong label was read** (aspirin checked against a combination product) → single-ingredient labels are preferred.
6. **Unsure cases were closed as "no signal"** → `insufficient_evidence` now means *needs human review*, and triage metrics count it as flagged.
7. **"No papers found" had nothing to cite** → every search has its own evidence ID.

Lessons: a development set flatters you; once you study a test set's errors it becomes a validation set; fixes move errors as well as remove them (7 validation cases fixed, 7 worsened); and the critic traded sensitivity for specificity, the wrong trade for screening. The full write-up is in [`docs/project-summary.md`](docs/project-summary.md).

---

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). Keep the virtual environment outside synced folders such as OneDrive.

```bash
uv venv ~/.venvs/pv-multi-agent
uv pip install --python ~/.venvs/pv-multi-agent -e ".[dev,ui]"
cp .env.example .env          # add OPENROUTER_API_KEY; the data API keys are optional
```

| Task | Command |
|---|---|
| Web app | `pv-ui` (http://localhost:8501) |
| Assess one pair from the terminal | `pv-assess "Farxiga" "Fournier's gangrene" --synonym "necrotizing fasciitis"` (`--single`, `--no-critic`) |
| MCP server | `pv-mcp` (stdio) or `pv-mcp --transport http --port 8000` |
| Add to Claude Code | `claude mcp add pv-signal -- <venv>/Scripts/pv-mcp.exe` |
| Every tool for one pair, no model | `python scripts/demo_tools.py "Farxiga" "Fournier's gangrene"` |
| Evaluate | `pv-eval --cases test --systems multi,single`, then `pv-judge <folder> --systems multi`, then `pv-eval-report <folder>` |
| Offline tests (160) | `python -m pytest` |
| Live API tests / paid model test | `python -m pytest -m live` / `python -m pytest -m llm` |

For Claude Desktop, add `{"mcpServers": {"pv-signal": {"command": "<venv>\\Scripts\\pv-mcp.exe"}}}` to `claude_desktop_config.json`. If a client cannot find `.env`, set `PV_ENV_FILE`.

**Observability**: add `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` to `.env` for tracing. For dashboards, set `GRAFANA_ADMIN_PASSWORD` and `PV_OTLP_ENDPOINT=http://localhost:4318`, then start the stack (Docker required) and open Grafana at http://localhost:3002 (user `admin`):

```bash
docker compose -f observability/compose.yaml --env-file .env up -d --wait
```

Stop it with `docker compose -f observability/compose.yaml down` (add `-v` to delete stored metrics). If the collector is not running, metrics switch off with one warning and runs continue.

**Configuration** (all in `.env`, never committed): `OPENROUTER_API_KEY`; models per role (`MODEL_DEFAULT`, `MODEL_SPECIALIST`, `MODEL_WRITER`, `MODEL_CRITIC`, `MODEL_JUDGE`); `PV_MAX_COST_USD`; optional `OPENFDA_API_KEY`, `NCBI_API_KEY`, `NCBI_EMAIL`; cache settings `PV_CACHE_DIR`, `PV_CACHE_TTL_DAYS`; observability settings as listed in `.env.example`.

---

## Limitations

- **FAERS shows reporting, not incidence or causation.** Reports are not deduplicated, and a drug counts whether it was suspect or concomitant.
- **About 4 in 10 cases go to human review**, mostly negative controls with thin evidence. Lowering this without losing sensitivity is the next goal.
- **Event wording**: everyday terms ("suicidal thoughts") need a synonym map to FAERS terms; a label that words an event differently can be missed.
- **Label match types are model judgments**, checked by code but not always right.
- **The LLM judge** agrees only moderately with a second judge and is not yet validated against people.
- **Small sets**: 42 cases give wide intervals; differences under about 15 points can be noise.
- **The reference sets date from 2013**; some labels and evidence have changed since.

## Repository layout

```
src/pv_agents/
  tools/          data sources: faers, label, pubmed, trials, rxnorm, statistics
  mcp_server.py   MCP server: one envelope, 9 tools, methodology resource, prompt
  agents/         specialists, writer, critic, single agent, LangGraph graph, trace, report
  evalkit/        metrics, code checks, LLM judge, evaluation report
  ui/             Streamlit app (app.py), its data (data.py) and styles (style.py)
  evaluate.py     pv-eval      cli.py   pv-assess
  tracing.py      Langfuse tracing     telemetry.py   OpenTelemetry metrics
evals/            case sets (dev, held-out, test, robustness), builder script, results/
docs/             project summary
observability/    Docker stack: OTel collector, Prometheus, Grafana dashboards and alerts
tests/            offline tests; live API and paid model tests behind markers
```

## Data and licences

openFDA, PubMed, ClinicalTrials.gov and RxNorm are public US government services; follow their terms of use. The OMOP and EU-ADR reference sets come from the OHDSI MethodEvaluation package (Apache 2.0). No patient-level data is stored here.
