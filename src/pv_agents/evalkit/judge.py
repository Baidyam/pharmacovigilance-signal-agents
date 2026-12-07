"""pv-judge: an independent model grades what the systems wrote.

Two jobs, both on the runs saved by pv-eval:

- **Faithfulness**: for every claim, is it supported by the evidence it cites?
  supported / partially_supported / not_supported, with a short reason.
- **Relevancy**: for every paper the Literature Agent read, is it about this
  drug and this event? The judge does not see the agent's own labels, so the
  two can be compared.

The judge is a different model family from the agents (see MODEL_JUDGE), works
from a written rubric, and sees only the cited evidence, not its own knowledge.
A judge is itself a model that can be wrong, so it is checked two ways:
a second judge model on a sample (agreement between judges), and a sample
for a person to label (agreement with a human). See pv-eval-report.

    pv-judge evals/results/20261206-120000
    pv-judge evals/results/20261206-120000 --second-judge openai/gpt-5.4-mini --second-sample 25
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import sys
from pathlib import Path
from typing import Any, Literal

import anyio
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from pv_agents import config
from pv_agents.evalkit import artifact
from pv_agents.llm import get_model, usage_of

Verdict = Literal["supported", "partially_supported", "not_supported"]
Relevance = Literal["direct", "related", "not_relevant"]
HUMAN_FILE = "human_review.csv"
JUDGE_EVIDENCE_CHARS = 2500  # per evidence item: enough for the figures and snippets, and keeps the judge cheap


class ClaimVerdict(BaseModel):
    claim_id: str
    verdict: Verdict
    reason: str = Field(max_length=400, description="Why, in at most 25 words")


class ClaimJudgment(BaseModel):
    verdicts: list[ClaimVerdict] = Field(description="One entry per claim, in the order given")


class PaperRelevance(BaseModel):
    evidence_id: str
    relevance: Relevance


class RelevanceJudgment(BaseModel):
    papers: list[PaperRelevance] = Field(description="One entry per paper")


CLAIM_RUBRIC = """
You are an independent auditor of pharmacovigilance reports. Each claim in a
report cites evidence IDs. Decide, for each claim, whether the evidence it
cites supports it.

- supported: every fact in the claim (numbers, direction, label section,
  study results) is stated in the cited evidence or follows directly from it.
  Rounding is fine.
- partially_supported: the main point is supported, but a detail (a number, a
  qualifier, a section name, a count) is not in the cited evidence, or the
  claim states it more strongly than the evidence does.
- not_supported: the cited evidence does not say this, contradicts it, or is
  about something else.

Rules:
- Judge only against the cited evidence shown. Do not use your own knowledge
  of the drug, even if you believe the claim is true.
- A claim that something was NOT found is supported if the cited result shows
  it was searched for and not found.
- FAERS shows reporting rates, not causation. A claim that the drug "causes"
  the event is at most partially_supported.
- Evidence text may be cut short ("[cut]"); if the part shown does not cover
  the claim, say partially_supported, not not_supported.
"""

RELEVANCE_RUBRIC = """
You screen literature for a pharmacovigilance assessment of one drug and one
adverse event. For each paper, judge from its title, publication type and
abstract:

- direct: it studies or reports this drug (or its drug class) together with
  this event or a clearly equivalent event.
- related: it is about the drug or the event, but not both together (for
  example the event with a different drug, or the drug with a different event).
- not_relevant: neither.
"""


class JudgeFailed(RuntimeError):
    pass


async def _ask(model, system: str, user: str, schema: type[BaseModel]) -> tuple[Any, dict[str, Any]]:
    structured = model.with_structured_output(schema, method="function_calling", include_raw=True)
    last: Any = None
    for _ in range(3):
        try:
            out = await structured.ainvoke([SystemMessage(system), HumanMessage(user)])
        except Exception as exc:  # noqa: BLE001 - retry, then give up on this item
            last = exc
            continue
        if out.get("parsed") is not None:
            return out["parsed"], usage_of(out["raw"])
        raw = out.get("raw")
        try:  # some models answer with the JSON as text instead of a tool call
            text = str(raw.content).strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            return schema.model_validate_json(text), usage_of(raw)
        except Exception:  # noqa: BLE001
            last = out.get("parsing_error") or f"no tool call; text: {str(getattr(raw, 'content', ''))[:120]!r}"
    raise JudgeFailed(str(last))


def _claims_prompt(art: dict[str, Any]) -> str:
    cited = sorted({e for c in art["claims"] for e in c["evidence_ids"]})
    lines = [f"Drug: {art['given']['drug']}   Event: {art['given']['event']}", "", "Evidence:"]
    for eid in cited:
        ev = art["evidence"].get(eid)
        lines.append(f"[{eid}] from {ev['tool']}: {ev['summary']}\n  data: {ev['data'][:JUDGE_EVIDENCE_CHARS]}" if ev
                     else f"[{eid}] (not available)")
    lines += ["", "Claims:"]
    lines += [f"{c['id']}: {c['text']}  (cites: {', '.join(c['evidence_ids']) or 'nothing'})" for c in art["claims"]]
    return "\n".join(lines)


def _paper_text(ev: dict[str, Any]) -> str:
    try:
        p = json.loads(ev["data"])
    except (json.JSONDecodeError, TypeError):
        return ev["summary"]
    return (f"Title: {p.get('title')}\nTypes: {', '.join(p.get('publication_types') or [])}\n"
            f"Abstract: {(p.get('abstract') or '')[:1500]}")


def _relevance_prompt(art: dict[str, Any]) -> str:
    lines = [f"Drug: {art['given']['drug']} ({(art.get('normalized') or {}).get('ingredient')})",
             f"Event: {art['given']['event']}", ""]
    for p in art["literature_papers"]:
        ev = art["evidence"].get(p["evidence_id"])
        if ev:
            lines += [f"[{p['evidence_id']}]", _paper_text(ev), ""]
    return "\n".join(lines)


def _key(r: dict[str, Any]) -> tuple:
    return (r["kind"], r["case"], r["system"], r["rep"], r["judge"])


async def judge(args: argparse.Namespace) -> int:
    folder = Path(args.folder)
    arts = artifact.load_all(folder)
    if args.systems:
        arts = [a for a in arts if a["system"] in args.systems.split(",")]
    if not arts:
        print(f"No artifacts in {folder}/artifacts: run pv-eval first.")
        return 1
    out_path = folder / "judgments.jsonl"
    done = {_key(json.loads(x)) for x in out_path.read_text(encoding="utf-8").splitlines()} if out_path.exists() else set()

    main_model = get_model("judge", max_tokens=4096)
    main_id = config.model_for("judge")
    jobs: list[tuple[str, dict[str, Any], Any, str]] = []
    for a in arts:
        if a["rep"] != 0 or not a["claims"]:
            continue
        jobs.append(("claims", a, main_model, main_id))
        if a["system"] in args.relevance_systems.split(",") and a.get("literature_papers"):
            jobs.append(("relevance", a, main_model, main_id))
    if args.second_judge:
        second = main_model.model_copy(update={"model_name": args.second_judge})
        pool = [a for a in arts if a["rep"] == 0 and a["claims"]]
        for a in random.Random(args.seed).sample(pool, min(args.second_sample, len(pool))):
            jobs.append(("claims", a, second, args.second_judge))
    todo = [j for j in jobs if (j[0], j[1]["case"], j[1]["system"], 0, j[3]) not in done]
    print(f"{len(todo)} judge calls to make ({len(jobs) - len(todo)} done already)", flush=True)

    spent, lock, limiter = 0.0, anyio.Lock(), anyio.CapacityLimiter(args.concurrency)

    async def one(kind: str, a: dict[str, Any], model, model_id: str) -> None:
        nonlocal spent
        async with limiter:
            if spent >= args.max_cost:
                return
            try:
                if kind == "claims":
                    parsed, usage = await _ask(model, CLAIM_RUBRIC, _claims_prompt(a), ClaimJudgment)
                    body = {"verdicts": [v.model_dump() for v in parsed.verdicts]}
                    missing = {c["id"] for c in a["claims"]} - {v["claim_id"] for v in body["verdicts"]}
                    if missing:
                        body["missing"] = sorted(missing)
                else:
                    parsed, usage = await _ask(model, RELEVANCE_RUBRIC, _relevance_prompt(a), RelevanceJudgment)
                    body = {"papers": [p.model_dump() for p in parsed.papers]}
            except JudgeFailed as exc:
                logging.warning("judge failed on %s/%s: %s", a["case"], a["system"], exc)
                return
            row = {"kind": kind, "case": a["case"], "system": a["system"], "rep": a["rep"], "judge": model_id,
                   **body, "cost_usd": usage["cost_usd"]}
            async with lock:
                spent += usage["cost_usd"]
                with out_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
            print(f"  {kind:<9} {a['case']:<5} {a['system']:<7} {model_id}  total ${spent:.3f}", flush=True)

    async with anyio.create_task_group() as tg:
        for job in todo:
            tg.start_soon(one, *job)
    print(f"Judge cost this time: ${spent:.3f}")
    if args.human_sample:
        write_human_sample(folder, arts, args.human_sample, args.seed)
    return 0


def load_judgments(folder: Path) -> list[dict[str, Any]]:
    p = folder / "judgments.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def write_human_sample(folder: Path, arts: list[dict[str, Any]], n: int, seed: int) -> None:
    """A sample of claims for a person to label, to measure how far the judge can be trusted.

    Weighted toward the claims the judge doubted, so disagreements are found.
    The judge's verdicts are not in the file, so they do not sway the person.
    Never overwrites a file that exists: it may hold someone's labels.
    """
    path = folder / HUMAN_FILE
    if path.exists():
        print(f"{path} exists; leaving it as it is.")
        return
    main_id = config.model_for("judge")
    verdict = {(j["case"], j["system"], v["claim_id"]): v["verdict"] for j in load_judgments(folder)
               if j["kind"] == "claims" and j["judge"] == main_id for v in j["verdicts"]}
    by_art = {(a["case"], a["system"]): a for a in arts if a["rep"] == 0}
    items = [(k, by_art[k[:2]]) for k in verdict if k[:2] in by_art]
    rng = random.Random(seed)
    doubted = [x for x in items if verdict[x[0]] != "supported"]
    supported = [x for x in items if verdict[x[0]] == "supported"]
    pick = rng.sample(doubted, min(len(doubted), n // 2))
    pick += rng.sample(supported, min(len(supported), n - len(pick)))
    rng.shuffle(pick)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "case", "system", "claim_id", "claim", "cited_evidence",
                    "your_verdict (supported / partially_supported / not_supported)", "comment"])
        for i, ((case, system, cid), a) in enumerate(pick, 1):
            claim = next(c for c in a["claims"] if c["id"] == cid)
            ev = "\n\n".join(f"[{e}] {a['evidence'][e]['summary']}\n{a['evidence'][e]['data'][:1500]}"
                             for e in claim["evidence_ids"] if e in a["evidence"])
            w.writerow([i, case, system, cid, claim["text"], ev, "", ""])
    print(f"Wrote {len(pick)} claims for a person to label: {path}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pv-judge", description="Judge faithfulness and relevancy of saved runs.")
    parser.add_argument("folder", help="Results folder written by pv-eval")
    parser.add_argument("--systems", default="", help="Only judge these systems' runs (default: all)")
    parser.add_argument("--relevance-systems", default="multi", help="Systems whose literature reading is judged")
    parser.add_argument("--second-judge", help="A second judge model id, for agreement between judges")
    parser.add_argument("--second-sample", type=int, default=25, help="Runs the second judge grades")
    parser.add_argument("--human-sample", type=int, default=30, help="Claims written to human_review.csv (0: none)")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--max-cost", type=float, default=1.00, help="Stop starting judge calls after this many dollars")
    parser.add_argument("--log-level", default="WARNING")
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level, stream=sys.stderr, force=True)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(anyio.run(judge, args))


if __name__ == "__main__":
    main()
