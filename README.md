# pv-signal-agents

A multi-agent system for pharmacovigilance signal assessment. Ask "Is there a safety signal for drug X and event Y?" and specialist agents gather FAERS statistics, label status and published literature in parallel. A critic agent then checks every claim against that evidence before a cited report is written. The system supports a human safety reviewer; it never asserts causality.

## Status

| Day | Scope | State |
|---|---|---|
| 1 | Tools and data layer: RxNorm, FAERS, label, PubMed, statistics, cache | Done |
| 2 | Specialist agents and LangGraph orchestrator | Next |
| 3 | Critic, revision loop, evaluation set and scoring | |
| 4 | MCP server, Streamlit UI, results write-up | |

## Design rules

- **Tools do the math, models do the reasoning.** PRR, ROR and confidence intervals come from tested Python, never from a model.
- **Typed handoffs.** Tools and agents exchange Pydantic objects (`src/pv_agents/schemas.py`), not free text.
- **Every claim cites evidence.** Each evidence object has an `evidence_id` (`faers-...`, `label-...`, `pmid-...`), and code checks that every cited ID exists.
- **Human in the loop.** The output recommends follow-up; it does not assert causality.

## Data sources

All public and free. No company or patient-level data is stored in this repo.

| Source | Used for | Tool |
|---|---|---|
| openFDA drug event (FAERS) | Report counts for the 2x2 table | `tools/faers.py` |
| openFDA drug label | Is the event already on the label, and where | `tools/label.py` |
| NCBI E-utilities (PubMed) | Published case reports and studies | `tools/pubmed.py` |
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

Run the live smoke tests against the real APIs:

```bash
python -m pytest -m live
```

Run every tool for one drug-event pair, with no model involved:

```bash
python scripts/demo_tools.py "Farxiga" "Fournier's gangrene"
```

API responses are cached in `~/.cache/pv-signal-agents` (change it with `PV_CACHE_DIR`).

## Day 1 results

Output of `demo_tools.py`, retrieved November 2026. Counts change as FAERS grows.

| Pair | Reports (a) | ROR (95% CI) | Evans criteria | Label | PubMed |
|---|---|---|---|---|---|
| dapagliflozin + Fournier's gangrene | 491 | 81.4 (73.7 to 89.9) | met | listed (Warnings) | 18 papers |
| atorvastatin + Fournier's gangrene | 88 | 3.0 (2.4 to 3.7) | met | not listed | 0 papers |

The second row is a negative control, and it still meets the screening criteria. The likely cause is co-prescription: statins are common in the diabetic patients who take SGLT2 inhibitors, and openFDA counts every drug on a report, not only the suspect one. Disproportionality alone would raise a false alarm here. Day 2 and 3 address it: the FAERS agent checks for co-reported drugs, and the critic must not call a pair a signal on statistics alone.

## Known limitations

- **No deduplication.** openFDA counts reports, and one case can appear more than once.
- **Drug role.** A report counts for a drug whether it was the suspect or a concomitant drug; openFDA cannot tie the role to one drug in a report.
- **Term spelling.** FAERS stores MedDRA terms in upper case with `^` for apostrophes (`FOURNIER^S GANGRENE`). openFDA rejects `^` in exact searches, so those terms use a phrase search instead.
- **Harmonized reports only.** Drugs are found through openFDA's `substance_name`, which only exists on reports openFDA could link to a product.
- FAERS shows reporting disproportionality, not incidence or causation.

## Layout

```
src/pv_agents/
  schemas.py      typed objects passed between tools and agents
  config.py       settings from environment variables / .env
  cache.py        SQLite response cache
  http.py         shared client: caching, rate limits, retries, key handling
  tools/
    stats.py      PRR, ROR, confidence intervals, Yates chi-square
    faers.py      openFDA event counts and term resolution
    label.py      label retrieval and event search
    pubmed.py     PubMed search and abstract parsing
    rxnorm.py     drug name normalization
scripts/demo_tools.py
tests/            offline unit tests; test_live.py hits the real APIs
```
