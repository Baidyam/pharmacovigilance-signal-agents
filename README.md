# pv-signal-agents

A multi-agent system for pharmacovigilance signal assessment. Ask "Is there a safety signal for drug X and event Y?" and specialist agents gather FAERS statistics, label status, published literature and clinical trial results in parallel. A critic agent then checks every claim against that evidence before a cited report is written. The system supports a human safety reviewer; it never asserts causality.

The tools are also published as an **MCP server**, so Claude Desktop, Claude Code, LangGraph or any other MCP client can use them directly.

## Status

| Stage | Scope | State |
|---|---|---|
| Day 1 | Tools and data layer: RxNorm, FAERS, label, PubMed, statistics, cache | Done |
| MCP | ClinicalTrials.gov tool; all tools served over MCP (stdio and HTTP) | Done |
| Day 2 | Specialist agents and LangGraph orchestrator | Next |
| Day 3 | Critic, revision loop, evaluation set and scoring | |
| Day 4 | Streamlit UI, results write-up | |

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
| `faers_disproportionality` | 2x2 table, PRR, ROR, 95% CIs, chi-square, Evans screening, limitations |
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

## Results so far

Retrieved November 2026. Counts change as the sources grow.

| Pair | FAERS reports (a) | ROR (95% CI) | Evans | Label | PubMed |
|---|---|---|---|---|---|
| dapagliflozin + Fournier's gangrene | 491 | 81.4 (73.7 to 89.8) | met | listed (Warnings) | 18 papers |
| atorvastatin + Fournier's gangrene | 88 | 3.0 (2.4 to 3.7) | met | not listed | 0 papers |

**Confounding.** The atorvastatin row is a negative control, and it still meets the screening rule. The likely cause is co-prescription: statins are common in the diabetic patients who take SGLT2 inhibitors, and openFDA counts every drug on a report, not only the suspect one.

**Sources that disagree.** In the three largest dapagliflozin trials with results, the event was no more common on the drug than on placebo:

| Trial | Event | Dapagliflozin | Placebo |
|---|---|---|---|
| NCT01730534 (DECLARE-TIMI 58) | Necrotising fasciitis | 4 / 8,574 | 5 / 8,569 |
| NCT03619213 (DELIVER) | Necrotising fasciitis | 0 / 3,126 | 1 / 3,127 |
| NCT03036124 (DAPA-HF) | Fournier's gangrene | 0 / 2,368 | 1 / 2,368 |

The event is too rare for trials of this size to detect, and FAERS reporting may have been stimulated by the 2018 FDA warning. Weighing evidence like this is the critic agent's job.

## Known limitations

- **No deduplication.** openFDA counts reports, and one case can appear more than once.
- **Drug role.** A report counts for a drug whether it was the suspect or a concomitant drug; openFDA cannot tie the role to one drug in a report.
- **Term spelling.** FAERS stores MedDRA terms in upper case with `^` for apostrophes (`FOURNIER^S GANGRENE`). openFDA rejects `^` in exact searches, so those terms use a phrase search instead.
- **Harmonized reports only.** Drugs are found through openFDA's `substance_name`, which only exists on reports openFDA could link to a product.
- **Trial reporting thresholds.** Non-serious trial events are listed only above a frequency threshold (often 5%), so a missing term is not a zero.
- FAERS shows reporting disproportionality, not incidence or causation.

## Layout

```
src/pv_agents/
  schemas.py        typed objects passed between tools, agents and MCP clients
  config.py         settings from environment variables / .env
  cache.py          SQLite response cache
  http.py           shared client: caching, rate limits, retries, key handling
  mcp_server.py     MCP server: standard envelope, tools, methodology resource, assess_signal prompt
  methodology.md    served as pv://methodology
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
tests/              offline unit tests; test_live.py hits the real APIs
```
