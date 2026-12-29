"""pv-eval: run the reference set through each system and score the answers.

Systems:
    single  one agent with every tool (baseline)
    multi   four specialists and a writer, no critic
    critic  four specialists, writer and critic with revisions

Case sets (--cases, comma-separated names or paths):
    dev         evals/cases.json: 28 pairs the system was designed on
    heldout     evals/heldout.json: 42 pairs from the OMOP and EU-ADR reference sets (validation since version 3)
    test        evals/test.json: 42 fresh OMOP / EU-ADR pairs, no drug shared with the other sets
    robustness  evals/robustness.json: dev cases asked another way (brand name, other wording)

    pv-eval                                            # dev set, all three systems
    pv-eval --cases dev,heldout --repeats 3 --repeat-systems multi
    pv-eval --systems multi,critic --ids K01,C01
    pv-eval --resume evals/results/20261205-101500

Each run is saved as one line of results.jsonl as soon as it finishes, so an
interrupted evaluation can resume, and as an artifact (claims, cited evidence,
tool log) for pv-judge and pv-eval-report. Then: pv-judge <folder>, and
pv-eval-report <folder> for every metric.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import anyio

from pv_agents import config, telemetry
from pv_agents.agents.base import AgentContext, Case
from pv_agents.agents.critic_agent import auto_flags
from pv_agents.agents.graph import RunResult, assess
from pv_agents.agents.single_agent import assess_single
from pv_agents.agents.toolbox import Toolbox
from pv_agents.agents.trace import RunTrace
from pv_agents.evalkit import artifact
from pv_agents.llm import model_factory

CASES = config.PROJECT_ROOT / "evals" / "cases.json"
CASE_SETS = {"dev": CASES, "heldout": config.PROJECT_ROOT / "evals" / "heldout.json",
             "robustness": config.PROJECT_ROOT / "evals" / "robustness.json",
             "test": config.PROJECT_ROOT / "evals" / "test.json"}
RESULTS = config.PROJECT_ROOT / "evals" / "results"
SYSTEMS = ("single", "multi", "critic")
SYSTEM_NAMES = {"single": "Single agent", "multi": "Multi-agent", "critic": "Multi-agent + critic"}
CLASSES = ("known_signal", "possible_new_signal", "no_signal", "insufficient_evidence")


def load_cases(path: Path = CASES) -> list[dict[str, Any]]:
    """The cases of one set, each tagged with the set's name."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    name = data.get("set") or ("dev" if Path(path).resolve() == CASES.resolve() else Path(path).stem)
    return [c | {"set": name} for c in data["cases"]]


def load_sets(spec: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for part in spec.split(","):
        cases += load_cases(CASE_SETS.get(part.strip(), Path(part.strip())))
    return cases


async def run_system(system: str, case: Case, ctx: AgentContext) -> RunResult:
    if system == "single":
        return await assess_single(case, ctx)
    return await assess(case, ctx, use_critic=system == "critic")


def score(case: dict[str, Any], system: str, result: RunResult | None, trace: RunTrace, error: str | None,
          rep: int = 0) -> dict[str, Any]:
    """One row of results: the answer, whether it is right, and what it cost."""
    a = result.assessment if result else None
    draft = result.draft if result else None
    flags = auto_flags(draft) if draft else []
    totals = trace.totals()
    return {
        "case": case["id"], "set": case.get("set", "dev"), "rep": rep, "variant_of": case.get("variant_of"),
        "category": case["category"], "system": system,
        "drug": case["drug"], "event": case["event"],
        "expected": case["expected"], "acceptable": case["acceptable"],
        "classification": a.classification if a else None,
        "correct": bool(a and a.classification in case["acceptable"]),
        "exact": bool(a and a.classification == case["expected"]),
        "label_status": a.label_status if a else None,
        "label_correct": (bool(a and a.label_status == case["expected_label"])
                          if case.get("expected_label") else None),
        "claims": len(a.claims) if a else 0,
        "citation_flags": sum("cites no" in f for f in flags),
        "causal_flags": sum("causal" in f for f in flags),
        "revisions": max(len(result.drafts) - 1, 0) if result else 0,
        "critic_verdicts": [r["verdict"] for r in result.reviews] if result else [],
        "critic_issues": [[f"{i['severity']}:{i['kind']}" for i in r.get("issues", [])]
                          for r in result.reviews] if result else [],
        "confounding": (result.facts.get("faers") or {}).get("confounding") if result else None,
        "errors": (result.errors if result else {}) | ({"run": error} if error else {}),
        "stop_reason": result.stop_reason if result else None,
        "cost_usd": totals["cost_usd"], "seconds": totals["seconds"],
        "llm_calls": totals["llm_calls"], "tool_calls": totals["tool_calls"],
        "tokens": totals["input_tokens"] + totals["output_tokens"],
        "models": totals["models"],
    }


def summarize(rows: list[dict[str, Any]]) -> str:
    """Markdown tables comparing the systems."""
    by_system: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_system[r["system"]].append(r)
    systems = [s for s in SYSTEMS if s in by_system]

    def pct(n: int, d: int) -> str:
        return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"

    out = ["| Measure | " + " | ".join(SYSTEM_NAMES[s] for s in systems) + " |",
           "|---|" + "---|" * len(systems)]

    def line(label: str, fn) -> None:
        out.append(f"| {label} | " + " | ".join(fn(by_system[s]) for s in systems) + " |")

    line("Classification correct", lambda rs: pct(sum(r["correct"] for r in rs), len(rs)))
    line("Exact expected class", lambda rs: pct(sum(r["exact"] for r in rs), len(rs)))
    for cat, label in [("known", "  known signals"), ("confounded", "  confounded controls"),
                       ("negative", "  negative controls"), ("possible_new", "  possible new signals")]:
        line(label, lambda rs, c=cat: pct(sum(r["correct"] for r in rs if r["category"] == c),
                                          sum(r["category"] == c for r in rs)))
    line("Label status correct", lambda rs: pct(sum(bool(r["label_correct"]) for r in rs),
                                                 sum(r["label_correct"] is not None for r in rs)))
    line("Claims citing the wrong kind of source (per assessment)",
         lambda rs: f"{sum(r['citation_flags'] for r in rs) / max(len(rs), 1):.2f}")
    line("Assessments with causal wording", lambda rs: pct(sum(r["causal_flags"] > 0 for r in rs), len(rs)))
    line("Failed runs", lambda rs: str(sum(r["classification"] is None for r in rs)))
    line("Mean cost per case", lambda rs: f"${sum(r['cost_usd'] for r in rs) / max(len(rs), 1):.4f}")
    line("Mean time per case", lambda rs: f"{sum(r['seconds'] for r in rs) / max(len(rs), 1):.0f} s")
    line("Mean model calls", lambda rs: f"{sum(r['llm_calls'] for r in rs) / max(len(rs), 1):.1f}")
    line("Total cost", lambda rs: f"${sum(r['cost_usd'] for r in rs):.3f}")

    if "critic" in by_system:
        rs = by_system["critic"]
        revised = [r for r in rs if r["revisions"] > 0]
        out += ["", f"Critic: asked for revisions on {pct(len(revised), len(rs))}; "
                    f"final verdict approve on {pct(sum(r['critic_verdicts'][-1:] == ['approve'] for r in rs), len(rs))}."]

    out += ["", "Expected vs answered (rows: expected; columns: answered)", ""]
    for s in systems:
        grid = Counter((r["expected"], r["classification"] or "failed") for r in by_system[s])
        cols = [*CLASSES, "failed"]
        out += [f"**{SYSTEM_NAMES[s]}**", "", "| expected | " + " | ".join(c.replace("_", " ") for c in cols) + " |",
                "|---|" + "---|" * len(cols)]
        for exp in CLASSES:
            if any(e == exp for e, _ in grid):
                out.append(f"| {exp.replace('_', ' ')} | " + " | ".join(str(grid.get((exp, c), "")) for c in cols) + " |")
        out.append("")

    wrong = [r for r in rows if not r["correct"]]
    if wrong:
        out += ["Misses", "", "| Case | System | Pair | Expected | Answered |", "|---|---|---|---|---|"]
        out += [f"| {r['case']} | {SYSTEM_NAMES[r['system']]} | {r['drug']} + {r['event']} | {r['expected']} | "
                f"{r['classification'] or 'failed: ' + '; '.join(r['errors'].values())[:60]} |"
                for r in sorted(wrong, key=lambda r: (r["case"], SYSTEMS.index(r["system"])))]
    return "\n".join(out) + "\n"


async def evaluate(args: argparse.Namespace) -> int:
    cases = load_sets(args.cases)
    if args.ids:
        wanted = set(args.ids.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    systems = args.systems.split(",")
    repeat_systems = set(args.repeat_systems.split(",")) if args.repeat_systems else set(systems)
    folder = Path(args.resume) if args.resume else RESULTS / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    results_path = folder / "results.jsonl"
    rows = [json.loads(x) for x in results_path.read_text(encoding="utf-8").splitlines()] if results_path.exists() else []
    if args.retry_failed:
        # Runs with no answer (credit errors, crashes) are dropped so they run again
        rows = [r for r in rows if r["classification"] is not None]
        results_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    done = {(r["case"], r["system"], r.get("rep", 0)) for r in rows}
    todo = [(c, s, k) for k in range(args.repeats) for c in cases for s in systems
            if (k == 0 or s in repeat_systems) and (c["id"], s, k) not in done]
    spent = sum(r["cost_usd"] for r in rows)
    print(f"{len(todo)} runs to do, {len(done)} already done; results in {folder}", flush=True)

    model_for = model_factory({"critic": args.critic_model} if args.critic_model else None)
    limiter = anyio.CapacityLimiter(args.concurrency)
    lock = anyio.Lock()

    async with Toolbox() as toolbox:
        async def one(case: dict[str, Any], system: str, rep: int) -> None:
            nonlocal spent
            async with limiter:
                if spent >= args.max_total_cost:
                    return
                trace = RunTrace(case["drug"], case["event"], max_cost_usd=args.max_cost_per_run)
                ctx = AgentContext(toolbox=toolbox, trace=trace, model_for=model_for)
                c = Case(drug=case["drug"], event=case["event"], synonyms=case.get("synonyms", []))
                result, error = None, None
                try:
                    result = await run_system(system, c, ctx)
                except Exception as exc:  # noqa: BLE001 - one bad run must not stop the evaluation
                    logging.exception("run %s/%s failed", case["id"], system)
                    error = f"{type(exc).__name__}: {exc}"
                row = score(case, system, result, trace, error, rep)
                trace.save()
                artifact.save(folder, artifact.build(case, system, rep, result))
                async with lock:
                    spent += row["cost_usd"]
                    rows.append(row)
                    with results_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(row) + "\n")
                mark = "ok " if row["correct"] else "MISS"
                print(f"[{mark}] {case['id']:<4} {system:<7} r{rep} {row['classification'] or 'failed':<22} "
                      f"(expected {case['expected']}) ${row['cost_usd']:.4f} {row['seconds']:.0f}s  "
                      f"total ${spent:.3f}", flush=True)

        async with anyio.create_task_group() as tg:
            for case, system, rep in todo:
                tg.start_soon(one, case, system, rep)

    if spent >= args.max_total_cost:
        print(f"Stopped: total cost ${spent:.3f} reached the ${args.max_total_cost:.2f} limit", flush=True)
    summary = summarize([r for r in rows if r.get("rep", 0) == 0])
    (folder / "summary.md").write_text(f"# Evaluation {folder.name}\n\n{summary}", encoding="utf-8")
    from pv_agents.evalkit.report import write_report

    path = write_report(folder)
    print(f"\nReport: {path}\nNext: pv-judge {folder}, then pv-eval-report {folder}")
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pv-eval", description="Score the systems on the reference set.")
    parser.add_argument("--systems", default=",".join(SYSTEMS), help="Comma-separated: single,multi,critic")
    parser.add_argument("--ids", help="Comma-separated case ids, e.g. K01,C01")
    parser.add_argument("--cases", default="dev", help="Case sets: dev, heldout, test, robustness, or paths")
    parser.add_argument("--repeats", type=int, default=1, help="Runs per case, to measure stability")
    parser.add_argument("--repeat-systems", help="Systems that get the extra repeats (default: all)")
    parser.add_argument("--resume", help="Results folder of an earlier run to continue")
    parser.add_argument("--retry-failed", action="store_true", help="With --resume, run again the runs that failed")
    parser.add_argument("--concurrency", type=int, default=3, help="Runs at the same time")
    parser.add_argument("--max-cost-per-run", type=float, default=0.15)
    parser.add_argument("--max-total-cost", type=float, default=2.50, help="Stop starting runs after this many dollars")
    parser.add_argument("--critic-model", help="OpenRouter model id for the critic only")
    parser.add_argument("--log-level", default="ERROR")
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level, stream=sys.stderr, force=True)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    telemetry.setup("eval")
    started = time.perf_counter()
    code = anyio.run(evaluate, args)
    print(f"Done in {time.perf_counter() - started:.0f}s")
    sys.exit(code)


if __name__ == "__main__":
    main()
