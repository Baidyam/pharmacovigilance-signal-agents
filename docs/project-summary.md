# pv-signal-agents: project summary

## The problem

Pharmacovigilance teams screen drug safety signals: "Is there a signal for drug X and adverse event Y?" A good answer pulls together four sources that live in different systems: FDA adverse event reports (FAERS), the drug's label, published literature and clinical trial results. Gathering and weighing them by hand takes hours per pair. A screening tool that does it in seconds, with every statement traceable to its source, would let a safety reviewer spend that time on judgment instead.

The tool supports a person; it never asserts causality. A missed real signal is the costly error, so **sensitivity** is the metric that matters most.

## What was built

- **Tools and data layer**: RxNorm (drug names), openFDA FAERS (reporting odds ratio, PRR, confidence intervals, co-reported drugs), openFDA labels, PubMed and ClinicalTrials.gov, with caching, rate limits and retries. Statistics are computed by code, never by a model.
- **MCP server**: every tool is served over the Model Context Protocol with one standard result envelope (status, summary, evidence IDs, provenance), so Claude Desktop, Claude Code or any agent framework can use them.
- **Multi-agent system** (LangGraph): four specialist agents (FAERS, Label, Literature, Trials) run in parallel, each with only its own tools; a writer drafts the classification and claims; an optional critic reviews them. Every answer is a typed object checked by code before it is accepted: every cited evidence ID must have been returned by a tool in that run, and rules such as "an event on the label is a known signal" are enforced.
- **Single-agent baseline** with the same tools and rules, so the value of the multi-agent design can be measured, not assumed.
- **Evaluation kit**: signal-detection metrics with 95% Wilson intervals, McNemar tests, run-to-run stability, robustness to wording, numeric faithfulness checked by code, claim faithfulness and literature relevancy graded by an LLM judge from a different model family, and a sample for human review.
- **Streamlit app**: ask a question and watch the agents work, inspect each claim's evidence, browse saved runs and compare versions.
- **Cost control**: every run has a cost and tool-call limit; a full assessment costs about one cent.

## How the results changed

| Version | What changed | Data scored on | Multi-agent result |
|---|---|---|---|
| 1 | First working system; fixes for errors on the development set | 28 hand-built development pairs | 96% correct, but only on the cases used to design it |
| 2 | Proper evaluation: 42 held-out pairs from the published OMOP and EU-ADR reference sets | Held-out set | 81% correct, **71% sensitivity**: worse than the single agent (95%). The rules added in version 1 had overfitted to the development set |
| 3 | Error analysis of the held-out misses; eight fixes; a fresh test set drawn afterwards | 42 new pairs, no drug shared with earlier sets | **93% correct, 90% sensitivity, 95% specificity** (single agent: 83%, 85%, 86%); 38% of cases sent to human review |

## What I learned

1. **A development set flatters you.** The system looked excellent on the cases it was designed on and fell behind a simpler baseline on new ones. Only a held-out set showed it.
2. **Once you study a test set's errors, it stops being a test set.** After the version 2 error analysis the held-out set became a validation set, and a fresh test set gave the honest score: the usual train / validation / test split.
3. **Fixes move errors as well as remove them.** Version 3 fixed seven validation cases and broke seven others; the net gain was in sensitivity, the metric that matters, at the cost of more cases for human review.
4. **Let code do what code can.** Numbers, statistics and citation checks are done by code; the model does judgment and wording. Claims whose numbers match their evidence rose to 99%.
5. **A critic is not free quality.** The critic agent made the system more cautious: specificity went up, but it sent real signals to "insufficient evidence". For screening that is the wrong trade.
6. **Report uncertainty.** With 42 cases, a 10-point difference is not statistically significant. Every rate carries a confidence interval, and repeated runs showed that agreement between runs is a usable confidence score.

## Limits and next steps

- About 4 in 10 cases go to human review; bringing that down without losing sensitivity is the next goal.
- Everyday event wording ("suicidal thoughts") needs a synonym map to FAERS terms.
- The LLM judge agrees only moderately with a second judge (kappa 0.53) and still needs checking against human labels.
- 42 cases per set give wide intervals; a larger test set would show smaller differences.
- FAERS counts reports, not patients, and cannot show incidence or causation.

## Numbers in brief

- 5 data sources, 9 MCP tools, 6 agents, 145 offline tests (plus live API and paid model tests).
- About 1 cent and 15 to 20 seconds per assessment with Claude Haiku 5.5.
- Evaluation spend across versions 2 and 3: about $7.40.
