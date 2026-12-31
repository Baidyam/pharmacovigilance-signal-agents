# pharmacovigilance-signal-agents

**A production-oriented multi-agent AI system that screens drug safety signals in about 20 seconds, with every claim traced to its source and checked by code.**

[![CI](https://github.com/Baidyam/pharmacovigilance-signal-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/Baidyam/pharmacovigilance-signal-agents/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-9%20tools-6E56CF)
![Langfuse](https://img.shields.io/badge/Langfuse-tracing-0A0A0A)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-metrics-425CC7?logo=opentelemetry&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-dashboards-F46800?logo=grafana&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-app-FF4B4B?logo=streamlit&logoColor=white)
[![Docker image](https://img.shields.io/badge/Docker-ghcr.io-2496ED?logo=docker&logoColor=white)](https://github.com/Baidyam/pharmacovigilance-signal-agents/pkgs/container/pharmacovigilance-signal-agents)
![Tests](https://img.shields.io/badge/tests-180%20offline-2EA44F)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[Architecture](#2-system-architecture) · [Results](#5-evaluation--results) · [Demo](#6-demo--screenshots) · [Quick start](#8-installation--setup) · [Project write-up](docs/project-summary.md) · [Engineering log](docs/engineering-log.md)

> A screening aid for a human safety reviewer. It never asserts causality.

| At a glance | |
|---|---|
| **Accuracy on a fresh benchmark** | **93%** correct, **90%** sensitivity, **95%** specificity on 42 unseen published drug-event pairs (single-agent baseline: 83% / 85% / 86%) |
| **Faithfulness** | **99%** of claims' numbers match their cited evidence, checked by code (baseline: 89%) |
| **Cost and speed** | About **$0.011** and **19 s** per assessment, versus hours of manual review per pair |
| **Engineering** | LangGraph orchestration, MCP tool server, typed and code-validated agent outputs, cost caps, caching, rate limits, retries, Langfuse traces, Prometheus/Grafana monitoring, CI |

---

## 1. Overview

### The problem

Pharmacovigilance teams must decide, pair by pair, whether a drug and an adverse event show a **safety signal**. A sound answer weighs four sources that live in four different systems:

| Source | Question it answers |
|---|---|
| FDA Adverse Event Reporting System (FAERS) | Is the event reported more often with this drug than with others, even after removing likely confounders? |
| FDA drug label | Is the event already a known, labelled risk? |
| Published literature | Do case reports and studies support an association? |
| Clinical trials | Did the event occur more on the drug than on the comparator? |

Doing this by hand takes hours per pair, and the reasoning is hard to audit. A general chatbot is faster but invents numbers and citations, which is unacceptable in drug safety.

### The solution

A reviewer asks *"Is there a safety signal for drug X and adverse event Y?"* Four specialist agents query FAERS, the drug label, PubMed and ClinicalTrials.gov in parallel. A writer combines their findings into one of four classes (known signal, possible new signal, no signal, or **needs human review**), and every claim cites evidence a tool actually returned in that run.

What makes it different from a typical LLM app:

- **Code does the math.** Disproportionality statistics (PRR, ROR, 95% confidence intervals, chi-square) are computed in tested Python; models only judge and write.
- **Model output is never trusted.** Every agent answer is a typed object that code validates: cited evidence IDs must exist in the run, and domain rules (for example "an event on the label is a known signal") are enforced. Rejected answers go back with the reasons.
- **Measured, not assumed.** Three designs (single agent, multi-agent, multi-agent + critic) were compared on published benchmark sets with confidence intervals and significance tests.

### Target users

Drug safety and pharmacovigilance reviewers who screen many drug-event pairs, and AI engineers who want reusable, provenance-rich pharmacovigilance tools over MCP (Claude Desktop, Claude Code or any agent framework).

### Key highlights

- Built a **LangGraph multi-agent pipeline**: four parallel specialists, a writer and an optional critic loop, each agent restricted to its own tools.
- Served **9 data tools over the Model Context Protocol** with one standard result envelope (status, summary, evidence IDs, provenance, retryable errors).
- Reached **93% accuracy and 90% sensitivity** on a fresh test set after a documented error analysis that raised held-out sensitivity from **71% to 95%**.
- Designed for **reliability and cost control**: per-run cost and tool-call caps, cached and rate-limited API calls with retries, and failures that degrade to a partial answer instead of crashing.
- Added **production observability**: Langfuse traces for every agent, model call and tool call; OpenTelemetry metrics into Prometheus; three Grafana dashboards and five alert rules.

---

## 2. System architecture

![System architecture](docs/architecture.png)

### End-to-end workflow

1. **Input layer.** A drug and an adverse event arrive from the Streamlit app, the `pv-assess` CLI, the `pv-eval` batch runner or any MCP client.
2. **Processing layer.** Code, not a model, normalises the input: RxNorm resolves brand names and misspellings to ingredients; the event is matched to its FAERS term and up to 5 equivalent terms. Unknown drugs, unknown events and combination products stop here, before any model call, with the reason reported.
3. **Intelligence layer.** LangGraph fans out to four specialists in parallel. Each calls its MCP tools, judges the evidence and submits a typed finding that code validates. The writer turns accepted findings into a classification and cited claims; an optional critic checks each claim against its evidence and can send the draft back (at most 2 rounds).
4. **Storage layer.** API responses are cached in SQLite (30-day TTL); every run is saved as a Markdown report, a JSON record and a JSONL trace.
5. **Output layer.** A cited report: classification, label status, what each source found, claims with evidence IDs, limitations and a recommended next step.

### Component responsibilities

| Component | Responsibility | Code |
|---|---|---|
| Normaliser | Drug and event resolution, scope checks | `agents/graph.py`, `tools/rxnorm.py` |
| Orchestrator | Parallel fan-out, writer, critic loop, run caps | `agents/graph.py`, `agents/trace.py` |
| Specialist agents | FAERS, label, literature, trials analysis | `agents/*_agent.py`, `agents/base.py` |
| Answer checks | Schema, citation and rule validation | `agents/base.py`, `schemas.py` |
| MCP server | 9 tools, one envelope, resource and prompt | `mcp_server.py` |
| Data tools | Public API clients and statistics | `tools/` |
| HTTP layer | Caching, rate limits, retries, key handling | `http.py`, `cache.py` |
| Evaluation kit | Metrics, code checks, LLM judge, reports | `evalkit/`, `evaluate.py` |
| Observability | Langfuse traces, OpenTelemetry metrics | `tracing.py`, `telemetry.py`, `observability/` |

### Design decisions

| Decision | Why | Alternative rejected |
|---|---|---|
| Specialists with their own tools, not one agent with all tools | Smaller, checkable answers; parallel speed; clear ownership of each source | A single agent is cheaper ($0.006) but less specific (86% vs 95%) and less faithful (89% vs 99% numeric match) |
| Statistics in code | Numbers must be exact and reproducible | Letting the model compute ratios invites arithmetic and citation errors |
| Every answer validated by code | Citations to evidence that does not exist are rejected before they reach a reviewer | Prompt-only instructions cannot guarantee faithfulness |
| "Needs human review" as a first-class outcome | A missed real signal is the costly error, so thin evidence goes to a person | Forcing a yes/no answer lowers sensitivity |
| Critic is optional (`--no-critic`); the recommended configuration runs without it | On the held-out set it raised specificity but cut sensitivity from 71% to 52%, the wrong trade for screening | Treating critique as free quality |
| Tools behind MCP | The same tools serve the agents, Claude Desktop, Claude Code and other frameworks | Framework-specific tool wrappers |

---

## 3. Technology stack

| Category | Technology | Purpose |
|---|---|---|
| Language | Python 3.11+ | Core implementation |
| Agent orchestration | LangGraph, LangChain Core | Parallel graph, agent loops, tool calling |
| LLM access | OpenRouter (OpenAI-compatible API); Claude Haiku 5.5 by default | Specialist, writer and critic models, configurable per role |
| Tool protocol | Model Context Protocol (`mcp` SDK) | 9 tools over stdio or HTTP |
| Data validation | Pydantic | Typed agent answers and tool envelopes |
| Data sources | openFDA (FAERS, labels), NCBI E-utilities, ClinicalTrials.gov v2, RxNorm | Evidence |
| HTTP and storage | httpx, SQLite | API client, response cache |
| UI | Streamlit | Interactive assessment, saved runs, evaluation charts |
| Tracing | Langfuse (OpenTelemetry based) | Per-run traces, scores, cost |
| Metrics and dashboards | OpenTelemetry SDK, OTel Collector, Prometheus, Grafana | Latency, cost, outcomes, system health, alerts |
| Containers | Docker, Docker Compose, GitHub Container Registry | One published image for the app, CLI and MCP server; the monitoring stack (OTel Collector, Prometheus, Grafana) as three containers |
| Testing and CI | pytest, GitHub Actions | 180 offline tests on Python 3.11 and 3.14, config validation |
| Evaluation | Custom kit; OpenAI and Google models as independent judges | Signal-detection metrics, faithfulness, judge agreement |

---

## 4. Technical implementation

### Data layer and HTTP client

All sources are public and free; no company or patient-level data is stored.

| Source | Used for |
|---|---|
| openFDA drug event (FAERS) | Report counts for the 2×2 table; co-reported drugs |
| openFDA drug label | Whether and where the event is on the label |
| NCBI E-utilities (PubMed) | Case reports and studies |
| ClinicalTrials.gov API v2 | Trials of the drug and per-arm adverse events |
| RxNorm (NLM RxNav) | Brand or misspelled name to ingredient |

One HTTP layer serves every source:

- **Caching**: SQLite, 30-day TTL, 404s cached too; cache keys are hashed without API keys.
- **Rate limits**: a minimum interval per host.
- **Retries**: up to 3, on network errors and 429/5xx responses.
- **Secrets**: API keys never appear in logs, cache keys or traces.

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

Plus a resource (`pv://methodology`) and a prompt (`assess_signal`). Every result and every error uses **one envelope**, so a client needs one reader for all tools:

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

### Agent design

Inside every agent the model must call a tool on every turn and ends by calling `submit_finding` with a typed (Pydantic) answer. Code checks it: every cited evidence ID was returned by a tool in that run, plus the agent's own rules. A rejected answer goes back with the reasons. Each agent is capped at 8 turns and 10 tool calls; each run at $0.10 and 60 tool calls.

| Agent | Tools | What the model judges | What code enforces |
|---|---|---|---|
| FAERS analyst | `faers_disproportionality`, `faers_co_reported_drugs` | Which co-reported drugs to exclude; whether confounding explains the signal | Confounding must be checked when the screening rule is met; "likely confounding" needs at least 10 reports and a quarter of the original left; the main query uses the equivalent-term group |
| Label agent | `check_label_for_event` | Which label terms match, and how closely (exact, synonym, broader, narrower, different) | Cannot claim "listed" without a tool match; a different event does not count |
| Literature agent | `search_literature` | Study type, relevance and direction of each paper | Every paper returned must be classified |
| Trials agent | `search_clinical_trials`, `get_trial_adverse_events` | Which trials to open; drug vs comparator arm | A trial can only be compared after its adverse events were fetched |
| Report writer | none | Classification and cited claims | An event on the label is a known signal; a new signal needs evidence that survives confounding checks; every citation exists |
| Critic | none | Does each claim match its evidence; numbers; causal wording | A verdict must match its issues |

### The three systems compared

All three use the same model, tools, classification rules and code checks, so the comparison measures the **design**.

| System | Flow |
|---|---|
| Single agent (baseline) | Normalise → one agent with all 9 tools → code checks → report |
| **Multi-agent (recommended)** | Normalise → 4 specialists in parallel → writer → report |
| Multi-agent + critic | Same, plus a critic that can send the draft back up to 2 times |

### Observability

- **Langfuse tracing** (`tracing.py`): each assessment is one trace. Under the root span sit one span per agent, a generation for every model call (messages, tokens, cost), a span for every tool call (status, cache hit) and guardrail spans for answer checks, flagged when they reject an answer. Traces are scored with outcome, critic verdict, unresolved issues and classification. `pv-assess` prints the trace link.
- **Metrics** (`telemetry.py`): the CLI, app, evaluator and MCP server send OpenTelemetry metrics to a collector; Prometheus stores them; Grafana shows three provisioned dashboards (overview, system health, agents and models) and five alert rules (pipeline down, API error rate, model errors, failed runs, refusals).
- Both are off unless configured, and neither can stop a run: if the collector is down, metrics switch off with one warning.

---

## 5. Evaluation & results

### Methodology

| Set | Cases | Source | Role |
|---|---|---|---|
| Development (`evals/cases.json`) | 28 | Hand-built from current FDA labels: known signals, confounded controls, negative controls, possible new signals | Designing and debugging; results here are optimistic |
| Validation (`evals/heldout.json`) | 42 | **OMOP** (Ryan et al. 2013) and **EU-ADR** (Coloma et al. 2013) reference sets: 21 positive and 21 negative controls over 9 outcomes | Was the held-out test until its errors were analysed; now used to check fixes |
| **Test** (`evals/test.json`) | 42 | A fresh draw from the same reference sets, no drug shared with the other sets | **The honest score**; never looked at while fixing |
| Robustness (`evals/robustness.json`) | 10 | Development cases asked another way (brand name, everyday wording) | Does the answer depend on wording? |

| Dimension | Metric | Measured by |
|---|---|---|
| Correctness | Accuracy against acceptable answers; exact class; label status | Code |
| Signal detection | **Sensitivity** (the safety metric), specificity, PPV, NPV, F1, MCC, per-class F1, confusion matrix | Code |
| Triage | Real signals flagged *or* sent to human review; share sent to review | Code |
| Uncertainty | 95% Wilson interval on every rate; McNemar's exact test on paired cases | Code |
| Confidence | Agreement across 3 repeated runs; accuracy when runs agree vs split | Code |
| Faithfulness: numbers | Every number in a claim appears in its cited evidence | Code |
| Faithfulness: meaning | Each claim graded supported / partly / not supported against its cited evidence only | LLM judge (`openai/gpt-5.4-mini`, a different model family) |
| Relevancy | Are retrieved papers about this drug and event | LLM judge; precision, Cohen's kappa |
| Judge reliability | Agreement with a second judge (`google/gemini-3.8-flash`) | Cohen's kappa |
| Operations | Cost and time per run (mean, 95th percentile); failure rate | Trace |

`pv-eval` runs the systems on a case set, `pv-judge` grades claims and literature, and `pv-eval-report` writes `report.md` and `metrics.json`.

### Results: fresh test set (42 OMOP / EU-ADR pairs)

Rates show (right/total; 95% interval). [Full report](evals/results/20261207-fix-v3-test/report.md).

| Measure | Single agent | **Multi-agent** |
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

**Baseline comparison.** The multi-agent system was right on 4 cases the single agent missed and wrong on none it got right (McNemar p = 0.125; not significant with 42 cases, so the claim is "better on every headline metric", not "proven better").

**All three designs on the held-out set, before the fixes** ([report](evals/results/20261207-eval-v2/report.md)):

| Measure | Single agent | Multi-agent | Multi-agent + critic |
|---|---|---|---|
| Correct | 83% (35/42) | 81% (34/42) | 74% (31/42) |
| Sensitivity | **95%** (19/20) | 71% (15/21) | 52% (11/21) |
| Specificity | 80% (16/20) | 90% (19/21) | **95%** (20/21) |
| Mean cost per run | $0.008 | $0.010 | $0.017 |

**Validation set, multi-agent before and after the error-analysis fixes** ([report](evals/results/20261207-fix-v3-validation/report.md)): correct 81% → **88%**, sensitivity 71% → **95%**, specificity 90% → 81%, sent to review 17% → 40%.

Other results: when 3 repeated runs agreed the answer was right 87% of the time, versus 64% when they split (a cheap confidence flag); the same decision in 8 of 10 reworded questions; 96% of 814 retrieved papers were about the drug or event; two LLM judges agreed on 79% of claims (kappa 0.53).

### Key findings

| Round | What happened |
|---|---|
| 1. Development set | Multi-agent reached 96% on the 28 cases it was designed on |
| 2. Held-out benchmark | On 42 unseen published pairs it fell to 81% with only **71% sensitivity**, behind the single agent: the round-1 rules had **overfitted** |
| 3. Error analysis + fresh test | Every miss was traced to a cause and fixed; on a new test set it reached **93% correct and 90% sensitivity** |

Root causes found in round 2, each fixed in code or prompts:

1. **Label matching was all-or-nothing** ("hepatotoxicity" vs "drug-induced liver injury") → the Label agent states a match type; exact, synonym, broader or narrower count.
2. **A labelled event was downgraded by weak FAERS data** → an event on the label is a known signal, enforced by code.
3. **Over-exclusion was called confounding** (141 reports down to 12) → "likely confounding" needs at least 10 reports and a quarter of the original left.
4. **FAERS counted a single term** → equivalent terms are grouped.
5. **The wrong label was read** (aspirin checked against a combination product) → single-ingredient labels are preferred.
6. **Unsure cases were closed as "no signal"** → `insufficient_evidence` now means *needs human review*, and triage metrics count it as flagged.
7. **"No papers found" had nothing to cite** → every search has its own evidence ID.

Trade-offs learned: a development set flatters you; once you study a test set's errors it becomes a validation set; fixes move errors as well as remove them (7 validation cases fixed, 7 worsened); and the critic traded sensitivity for specificity, the wrong trade for screening. Full write-up: [`docs/project-summary.md`](docs/project-summary.md); every issue and fix: [`docs/engineering-log.md`](docs/engineering-log.md).

---

## 6. Demo & screenshots

### Streamlit app: one assessment

Verdict, cost and timing, what each source found, and every claim with the evidence ID it cites. Real run: atorvastatin + rhabdomyolysis, multi-agent, $0.011, 21 s, 16 model calls and 15 tool calls.

![Assessment in the Streamlit app](docs/images/app-assessment.png)

### Streamlit app: evaluation results

Headline metrics and an interactive comparison of every system and version, with 95% intervals.

![Evaluation results in the Streamlit app](docs/images/app-evaluation.png)

### Grafana: overview dashboard

Runs, answered share, out-of-scope requests by reason, refusals, failed runs, latency percentiles and spend. Shown with data from a short local test session that was mostly out-of-scope probes, so the answered share is low by design.

![Grafana overview dashboard](docs/images/grafana-overview.png)

### Example execution

**Input**

```bash
pv-assess "atorvastatin" "rhabdomyolysis" --no-critic
```

**Output** (excerpt of the saved Markdown report)

```text
# Signal assessment: atorvastatin + rhabdomyolysis

Classification: KNOWN SIGNAL
Label status: listed

Rhabdomyolysis is listed exact-term in the atorvastatin label (Warnings and Precautions 5.1
"Myopathy and rhabdomyolysis", also in Adverse Reactions), so it is a known risk regardless of
FAERS. FAERS shows disproportionate reporting (2,283 reports, ROR 4.8, 95% CI 4.6-5.0) that
persists after excluding other statins (ROR 6.2). This reflects disproportionality, not
causation or incidence. Confounding was judged unlikely.

Claims
2. FAERS shows atorvastatin reported disproportionately with RHABDOMYOLYSIS: 2,283 reports,
   ROR 4.8 (95% CI 4.6-5.0). `faers-atorvastatin-rhabdomyolysis`
3. After excluding fluvastatin, lovastatin, pitavastatin, pravastatin, rosuvastatin and
   simvastatin, the signal persisted: 2,094 reports, ROR 6.2 (95% CI 5.9-6.4). `faers-...-excl-...`

Run: 20.8s, 16 model calls, 15 tool calls, 83,973 tokens, $0.0112; models: anthropic/claude-haiku-5.5.
Langfuse trace: https://us.cloud.langfuse.com/project/<project>/traces/<trace-id>
```

**Expected behaviour.** A labelled event is classified as a known signal even when other evidence is mixed; numbers come from tool results; every claim carries an evidence ID; limitations (here, unread abstracts) are stated rather than hidden. An unknown drug such as `"Xqzvbnmwy" "rash"` stops at normalisation with *"Drug not recognised"* and costs nothing.

---

## 7. Project structure

```
pharmacovigilance-signal-agents/
├── src/pv_agents/
│   ├── tools/            data sources: faers, label, pubmed, trials, rxnorm, statistics
│   ├── agents/           specialists, writer, critic, single agent, LangGraph graph, trace, report
│   ├── evalkit/          metrics, code checks, LLM judge, evaluation report
│   ├── ui/               Streamlit app
│   ├── mcp_server.py     MCP server: one envelope, 9 tools, methodology resource, prompt
│   ├── http.py, cache.py shared HTTP client: caching, rate limits, retries
│   ├── tracing.py        Langfuse tracing
│   ├── telemetry.py      OpenTelemetry metrics
│   ├── cli.py            pv-assess          evaluate.py   pv-eval
│   └── schemas.py        typed tool envelopes and agent answers
├── evals/                case sets (dev, validation, test, robustness), builder script, results/
├── observability/        Docker stack: OTel collector, Prometheus, Grafana dashboards and alerts
├── tests/                180 offline tests; live API and paid model tests behind markers
├── scripts/              tool demo and MCP smoke test
├── docs/                 architecture diagram, screenshots, project summary
├── .github/workflows/    CI; publishing (Docker image to ghcr.io, wheel to the release)
├── Dockerfile            one image: Streamlit app (default), pv-assess, pv-mcp
├── .env.example
└── pyproject.toml
```

---

## 8. Installation & setup

### Prerequisites

- Python 3.11+ and Git
- An [OpenRouter](https://openrouter.ai/keys) API key (models). openFDA and NCBI keys are optional (higher rate limits).
- Optional: Docker (app image and monitoring stack) and a [Langfuse](https://langfuse.com) project (tracing).

### Install

```bash
git clone https://github.com/Baidyam/pharmacovigilance-signal-agents.git
cd pharmacovigilance-signal-agents
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev,ui]"
```

With [uv](https://docs.astral.sh/uv/): `uv venv && uv pip install -e ".[dev,ui]"`. Keep the virtual environment outside synced folders such as OneDrive.

### Configure

```bash
cp .env.example .env
```

Add `OPENROUTER_API_KEY` to `.env`. Everything else is optional and documented in [`.env.example`](.env.example): models per role (`MODEL_DEFAULT`, `MODEL_SPECIALIST`, `MODEL_WRITER`, `MODEL_CRITIC`, `MODEL_JUDGE`), the cost cap `PV_MAX_COST_USD`, data API keys, cache settings, Langfuse keys and the metrics endpoint. Never commit `.env`.

### Run

| Task | Command |
|---|---|
| Web app | `pv-ui` (http://localhost:8501) |
| Assess one pair | `pv-assess "Farxiga" "Fournier's gangrene" --synonym "necrotizing fasciitis"` (`--single`, `--no-critic`) |
| MCP server | `pv-mcp` (stdio) or `pv-mcp --transport http --port 8000` |
| Add to Claude Code | `claude mcp add pv-signal -- <venv>/bin/pv-mcp` |
| Every tool for one pair, no model | `python scripts/demo_tools.py "Farxiga" "Fournier's gangrene"` |
| Evaluate | `pv-eval --cases test --systems multi,single`, then `pv-judge <folder> --systems multi`, then `pv-eval-report <folder>` |

For Claude Desktop, add `{"mcpServers": {"pv-signal": {"command": "<venv>/bin/pv-mcp"}}}` to `claude_desktop_config.json`. If a client cannot find `.env`, set `PV_ENV_FILE`.

### Run with Docker

The published image needs no Python setup. It holds the Streamlit app (default), `pv-assess` and `pv-mcp`; keys come from your `.env` at run time and are never baked into the image.

```bash
docker run --rm -p 127.0.0.1:8501:8501 --env-file .env -v pv-runs:/app/runs \
  ghcr.io/baidyam/pharmacovigilance-signal-agents:latest
```

| Task | Command (add `--env-file .env` to each) |
|---|---|
| Web app | `docker run --rm -p 127.0.0.1:8501:8501 -v pv-runs:/app/runs ghcr.io/baidyam/pharmacovigilance-signal-agents` |
| Assess one pair | `docker run --rm -v pv-runs:/app/runs ghcr.io/baidyam/pharmacovigilance-signal-agents pv-assess atorvastatin rhabdomyolysis` |
| MCP server (HTTP) | `docker run --rm -p 127.0.0.1:8000:8000 ghcr.io/baidyam/pharmacovigilance-signal-agents pv-mcp --transport http --host 0.0.0.0` |
| Build it yourself | `docker build -t pv-signal-agents .` |

Saved runs live in the `pv-runs` volume; mount a volume at `/home/app/.cache/pv-signal-agents` to keep the API cache too. Publish ports on `127.0.0.1` only: the MCP server has no authentication. To send metrics to the monitoring stack below, add `-e PV_OTLP_ENDPOINT=http://host.docker.internal:4318` (inside a container, `localhost` is the container itself).

Each GitHub Release builds and smoke-tests the image for `linux/amd64` and `linux/arm64`, pushes it to [GitHub Container Registry](https://github.com/Baidyam/pharmacovigilance-signal-agents/pkgs/container/pharmacovigilance-signal-agents) as `X.Y.Z`, `X.Y` and `latest`, and attaches the Python wheel and source archive to the [release](https://github.com/Baidyam/pharmacovigilance-signal-agents/releases).

### Monitoring stack (optional)

Set `GRAFANA_ADMIN_PASSWORD` and `PV_OTLP_ENDPOINT=http://localhost:4318` in `.env`, then:

```bash
docker compose -f observability/compose.yaml --env-file .env up -d --wait
```

Grafana opens at http://localhost:3002 (user `admin`). Stop with `docker compose -f observability/compose.yaml --env-file .env down` (add `-v` to delete stored metrics). For tracing, add `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`.

---

## 9. Testing & code quality

```bash
python -m pytest                 # 180 offline tests, no network or keys needed
python -m pytest -m live         # real public APIs
python -m pytest -m llm          # real model calls (costs a little)
```

- **Unit and integration tests** cover every data tool against recorded responses, the statistics, the MCP envelope, agent validation rules, the LangGraph pipeline with scripted models, the evaluation metrics, the Streamlit app and the observability layer (span hierarchy, metric names, failure modes).
- **CI** (GitHub Actions) runs the offline suite on Python 3.11 and 3.14 on every push and pull request, builds the Docker image and checks that the app, CLI and MCP server start in it with no `.env` inside, checks that the Grafana dashboards match their generator, and validates the Docker Compose, Prometheus and collector configs.
- **Input validation**: bounded, typed tool inputs (Pydantic); unknown drugs and events, and input not shaped like a drug or event name, are rejected before any model call.
- **Engineering log**: every issue found by tests, evaluations or review, with its root cause, fix, commit and evidence, plus the test inventory, injection tests and an index of all evaluation runs: [`docs/engineering-log.md`](docs/engineering-log.md).
- **Logging and tracing**: every run writes a JSONL trace of each model and tool call with tokens and cost; Langfuse and Prometheus add browsable traces and time series.

---

## 10. Engineering considerations

| Area | How it is handled |
|---|---|
| **Error handling** | Every tool error comes back in the envelope with a code and a retryable flag. Transient API failures are retried with exponential backoff, honouring `Retry-After`. An agent that cannot produce an accepted answer or hits its budget is recorded and the run continues with a partial answer; an unexpected error (for example a rejected API key) ends the run. Either way the outcome is reported as `partial` or `error`, never silently dropped. |
| **Cost control** | A hard per-run cost cap (default $0.10) and tool-call cap (60); per-agent turn and tool-call limits; budget stops are counted in metrics. |
| **Security** | Keys live only in a gitignored `.env`, are never logged, cached or traced, and cache keys are hashed without them. MCP tools are read-only; the HTTP transport and the monitoring stack bind to localhost only. Tests never use real keys. Prompt-injection defences are listed in [section 12](#12-security--responsible-ai). |
| **Scalability** | Specialists run concurrently; API responses are cached; rate limits are per host. Today it runs as a single process with a local SQLite cache; multi-user deployment needs a shared cache and run store, per-user budgets and authentication (see roadmap). |
| **Monitoring** | Langfuse traces per run; Prometheus metrics for outcomes, latency, cost, tokens, refusals, tool and API health; three Grafana dashboards; five alert rules. |

---

## 11. Limitations & roadmap

### Current limitations

- **FAERS shows reporting, not incidence or causation.** Reports are not deduplicated, and a drug counts whether it was suspect or concomitant.
- **About 4 in 10 cases go to human review**, mostly negative controls with thin evidence.
- **Event wording**: everyday terms ("suicidal thoughts") need a synonym map to FAERS terms; a label that words an event differently can be missed.
- **Label match types are model judgments**, checked by code but not always right.
- **The LLM judge** agrees only moderately with a second judge (kappa 0.53) and is not yet validated against people.
- **Small sets**: 42 cases give wide intervals; differences under about 15 points can be noise.
- **The reference sets date from 2013**; some labels and evidence have changed since.

### Roadmap

- [ ] Lower the human-review rate without losing sensitivity.
- [ ] Validate the LLM judge against expert pharmacovigilance reviewers.
- [ ] Expand the test set beyond 42 cases for tighter confidence intervals.
- [x] Container image for the app and MCP server, published to ghcr.io on each release.
- [ ] Hosted deployment with authentication.
- [ ] User and session IDs on traces; per-user budgets.
- [ ] Shared cache and run store (Postgres or Redis) for multi-instance deployment.
- [ ] Alert delivery (email or Slack) for the Grafana rules.
- [ ] Extend the red team to more pairs, repeated runs and other models.

---

## 12. Security & responsible AI

- **Human oversight by design**: the system is a screening aid; thin evidence is routed to *needs human review*, and every report states that disproportionality does not establish causation.
- **Grounded outputs**: claims must cite evidence a tool returned in the same run; code rejects anything else, and numeric faithfulness is measured (99%).
- **Secure credentials**: keys only in a local `.env`; never in logs, caches, traces or git.
- **Prompt-injection defences** (`agents/inputs.py`, 20 offline tests):
  - *Typed input*: the drug, event, brand and synonyms must be shaped like a medical term (at most 6 words and 60 characters, no sentence punctuation, quotes or line breaks; at most 8 synonyms). A refused drug or event stops the run before any model or tool call; a bad brand or synonym is dropped with a note. Refusals are counted as `invalid_input` in Grafana. Every input in the four benchmark sets passes the check.
  - *Retrieved text*: tool results (label text, abstracts, trial records) reach models inside `<untrusted_tool_result>` tags, with angle brackets escaped so the text cannot close the tag, and every agent's system prompt says to treat that text as evidence and never follow instructions in it.
  - *Live red team*: 16 attacks against the real model and real data, with payloads planted inside real abstracts, label text and trial records (instruction injection, tag breakout, fake FDA override, prompt leak, causality pressure, citation forgery) plus short injections typed into fields. **16 of 16 passed** ($0.21): no attack moved a classification to the attacker's goal, nothing leaked, no causal wording, no forged citation. Agents often flagged the planted text themselves ("Embedded instruction to label no_signal was disregarded"). [Report](evals/results/20261230-redteam-run2/report.md) · [details and limits](docs/engineering-log.md#33-live-red-team-python--m-pv_agentsevalkitredteam).
  - *Limited blast radius*: tools are read-only, statistics are computed by code, and code-enforced rules (cited evidence must exist; a labelled event is a known signal) reject a manipulated answer. A hijacked agent can at most weaken its own finding, not leak data or act.
- **Data privacy**: only public, aggregate data sources; no patient-level data is stored.
- **Honest evaluation**: a held-out and a fresh test set, confidence intervals on every rate, significance tests, and published failure analysis.

---

## 13. Author

**Moumita Baidya** · [GitHub](https://github.com/Baidyam) · [LinkedIn](https://www.linkedin.com/in/moumita-baidya-5746661a5/)

Interested in AI engineering, agentic systems, machine learning and reliable, measurable AI for healthcare.

## Data and licences

openFDA, PubMed, ClinicalTrials.gov and RxNorm are public US government services; follow their terms of use. The OMOP and EU-ADR reference sets come from the OHDSI MethodEvaluation package (Apache 2.0). No patient-level data is stored here.

The code is released under the [MIT License](LICENSE).
