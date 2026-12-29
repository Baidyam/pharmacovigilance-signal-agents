"""pv-assess: run the multi-agent assessment for one drug-event pair.

    pv-assess "Farxiga" "Fournier's gangrene" --synonym "necrotizing fasciitis"

Prints the Markdown report and saves the report, the JSON record and the
trace log under runs/ (git-ignored).
"""

from __future__ import annotations

import argparse
import logging
import sys

import anyio

from pv_agents import config, telemetry
from pv_agents.agents.base import AgentContext, Case
from pv_agents.agents.graph import assess
from pv_agents.agents.single_agent import assess_single
from pv_agents.agents.report import save_run, to_markdown
from pv_agents.agents.toolbox import Toolbox
from pv_agents.agents.trace import RunTrace
from pv_agents.llm import model_factory


async def run(args: argparse.Namespace) -> int:
    case = Case(drug=args.drug, event=args.event, synonyms=args.synonym or [], brand=args.brand)
    trace = RunTrace(args.drug, args.event, max_cost_usd=args.max_cost)
    model_for = model_factory({"critic": args.critic_model} if args.critic_model else None)

    toolbox = Toolbox.stdio() if args.stdio else Toolbox()
    async with toolbox:
        ctx = AgentContext(toolbox=toolbox, trace=trace, model_for=model_for)
        if args.single:
            result = await assess_single(case, ctx)
        else:
            result = await assess(case, ctx, use_critic=not args.no_critic)

    path = save_run(result, trace)
    report = path.with_suffix(".md").read_text(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(report)
    print(f"Saved: {path.with_suffix('.md').name}, .json and .jsonl trace in {path.parent}")
    if trace.trace_url:
        print(f"Langfuse trace: {trace.trace_url}")
    return 0 if result.assessment else 1


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pv-assess", description="Multi-agent signal assessment for one drug and event.")
    parser.add_argument("drug", help="Brand or generic name, e.g. Farxiga")
    parser.add_argument("event", help="Adverse event, e.g. \"Fournier's gangrene\"")
    parser.add_argument("--synonym", action="append", help="Another name for the event (repeatable)")
    parser.add_argument("--brand", help="Brand name, to pick that label")
    parser.add_argument("--max-cost", type=float, default=None,
                        help=f"Stop calling models after this many dollars (default {config.max_cost_usd():.2f})")
    parser.add_argument("--critic-model", help="OpenRouter model id for the critic only")
    parser.add_argument("--no-critic", action="store_true", help="Skip the critic review")
    parser.add_argument("--single", action="store_true", help="Baseline: one agent with every tool, no specialists")
    parser.add_argument("--stdio", action="store_true", help="Start the MCP server as a subprocess instead of in memory")
    parser.add_argument("--log-level", default="WARNING")
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level, stream=sys.stderr, force=True)
    telemetry.setup("cli")  # metrics only when PV_OTLP_ENDPOINT is set; Langfuse only with its keys
    sys.exit(anyio.run(run, args))


if __name__ == "__main__":
    main()
