"""Trace log and spending limit for one assessment run.

Every model call and tool call is recorded with its timing, tokens and cost.
The trace is the audit trail: it shows which agent did what, in which order,
and what it cost. It is saved as JSON Lines under ``runs/`` (git-ignored).

The budget is checked before every model call, so a run that loops or grows
stops instead of spending more.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pv_agents import config, telemetry
from pv_agents.schemas import ToolEnvelope


class BudgetExceeded(RuntimeError):
    pass


class RunTrace:
    def __init__(self, drug: str, event: str, max_cost_usd: float | None = None, max_tool_calls: int = 60):
        self.drug = drug
        self.event = event
        self.max_cost_usd = config.max_cost_usd() if max_cost_usd is None else max_cost_usd
        self.max_tool_calls = max_tool_calls
        self.started = datetime.now(UTC)
        self._t0 = time.perf_counter()
        self.events: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._budget_reported = False
        self.trace_url: str | None = None  # the run's Langfuse trace, when tracing is on

    # --- recording ---------------------------------------------------------------

    def _add(self, record: dict[str, Any]) -> None:
        record["t"] = round(time.perf_counter() - self._t0, 3)
        with self._lock:
            self.events.append(record)

    def step(self, agent: str, message: str) -> None:
        self._add({"kind": "step", "agent": agent, "message": message})

    def llm_call(self, agent: str, usage: dict[str, Any], seconds: float, tool_calls: list[str]) -> None:
        self._add({"kind": "llm", "agent": agent, **usage, "seconds": round(seconds, 2), "tool_calls": tool_calls})
        telemetry.llm_call(agent, usage.get("model"), seconds, usage.get("input_tokens", 0),
                           usage.get("output_tokens", 0), usage.get("cost_usd", 0.0))

    def tool_call(self, agent: str, tool: str, args: dict[str, Any], envelope: ToolEnvelope[Any], seconds: float) -> None:
        self._add({
            "kind": "tool", "agent": agent, "tool": tool, "args": args, "status": envelope.status,
            "summary": envelope.summary, "evidence_ids": envelope.evidence_ids,
            "from_cache": envelope.provenance.from_cache, "seconds": round(seconds, 2),
        })

    # --- totals and limits ---------------------------------------------------------

    @property
    def cost_usd(self) -> float:
        return sum(e.get("cost_usd", 0.0) for e in self.events if e["kind"] == "llm")

    @property
    def tool_calls(self) -> int:
        return sum(e["kind"] == "tool" for e in self.events)

    def check_budget(self) -> None:
        if self.cost_usd >= self.max_cost_usd:
            self._report_budget_stop("cost")
            raise BudgetExceeded(f"run cost ${self.cost_usd:.4f} reached the ${self.max_cost_usd:.2f} limit")
        if self.tool_calls >= self.max_tool_calls:
            self._report_budget_stop("tool_calls")
            raise BudgetExceeded(f"run made {self.tool_calls} tool calls, the limit is {self.max_tool_calls}")

    def _report_budget_stop(self, kind: str) -> None:
        # Every agent still running hits the limit on its next turn: count the run once
        if not self._budget_reported:
            self._budget_reported = True
            telemetry.budget_stop(kind)

    def totals(self) -> dict[str, Any]:
        llm = [e for e in self.events if e["kind"] == "llm"]
        per_agent: dict[str, dict[str, float]] = {}
        for e in self.events:
            if e["kind"] in ("llm", "tool"):
                a = per_agent.setdefault(e["agent"], {"llm_calls": 0, "tool_calls": 0, "cost_usd": 0.0})
                a[f"{e['kind']}_calls"] += 1
                a["cost_usd"] += e.get("cost_usd", 0.0)
        return {
            "seconds": round(time.perf_counter() - self._t0, 1),
            "llm_calls": len(llm),
            "tool_calls": self.tool_calls,
            "input_tokens": sum(e.get("input_tokens", 0) for e in llm),
            "output_tokens": sum(e.get("output_tokens", 0) for e in llm),
            "cost_usd": round(self.cost_usd, 5),
            "models": sorted({e["model"] for e in llm if e.get("model")}),
            "per_agent": {k: {**v, "cost_usd": round(v["cost_usd"], 5)} for k, v in per_agent.items()},
        }

    def save(self, folder: Path | None = None) -> Path:
        folder = folder or config.PROJECT_ROOT / "runs"
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", f"{self.drug} {self.event}".lower()).strip("-")[:60]
        path = folder / f"{self.started:%Y%m%d-%H%M%S}-{slug}.jsonl"
        with path.open("w", encoding="utf-8") as f:
            f.write(json.dumps({"kind": "run", "drug": self.drug, "event": self.event,
                                "started": self.started.isoformat(), "totals": self.totals(),
                                "trace_url": self.trace_url}) + "\n")
            for e in self.events:
                f.write(json.dumps(e, default=str) + "\n")
        return path
