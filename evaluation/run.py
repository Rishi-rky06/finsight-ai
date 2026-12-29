"""Evaluation from the command line, run from the project root:

  PYTHONPATH=backend uv run --project backend python -m evaluation.run --all            every run, then the table
  ... -m evaluation.run --items q01 q02                                                 only these questions
  ... -m evaluation.run --no-critic | --max-cycles 0 | --no-documents | --single-agent  one ablation on the subset
  ... -m evaluation.run --table                                                         rebuild the table, no LLM
  ... -m evaluation.run --check-dataset                                                 check pages and figures, no LLM

Finished items are skipped. When the daily quota ends the run stops cleanly; start it again the next day.
"""

import argparse
import asyncio
import json
import logging
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import structlog
import yaml

from evaluation.score import METRICS, score
from finsight.agents.profiles import PROMPT_VERSION
from finsight.config import ROOT, get_settings
from finsight.db import connect, create_indexes
from finsight.evidence.critic import check_passage
from finsight.graph.nodes import Deps, Nodes
from finsight.llm.gateway import build_gateway
from finsight.schemas import ResearchRequest, now
from finsight.service import ResearchService, checkpoints
from finsight.tool_client import open_tools, server_parameters
from finsight_mcp.documents.cache import Cache

HERE = Path(__file__).parent
RESULTS = HERE / "results"
SUBSET = ["q01", "q02", "q08", "q09", "q10", "q13", "q17", "q19"]
ABLATIONS: dict[str, dict[str, Any]] = {
    "no_replanning": {"max_cycles": 0}, "no_critic": {"no_critic": True}, "no_documents": {"no_documents": True},
    "single_agent": {"single_agent": True, "max_cycles": 0},
}
VARIANTS: dict[str, tuple[dict[str, Any], list[str] | None]] = {
    "baseline": ({}, None), "baseline_repeat": ({}, SUBSET), **{k: (v, SUBSET) for k, v in ABLATIONS.items()}}


EARLIER = ["before_fixes"]  # finished runs of an older version, kept to show what changed


def load_items(ids: list[str] | None = None) -> list[dict[str, Any]]:
    items = [yaml.safe_load(p.read_text("utf-8")) for p in sorted((HERE / "dataset").glob("*.yaml"))]
    return [i for i in items if ids is None or i["id"] in ids]


def git_commit() -> str:
    r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
    return r.stdout.strip() or "unknown"


async def run_item(service: ResearchService, item: dict[str, Any], options: dict[str, Any]) -> dict[str, Any] | None:
    """One question. None means the quota ran out, so it should be tried again later."""
    started = time.monotonic()
    sid = await service.create(ResearchRequest(question=item["question"]), options)
    try:
        status = await service.run(sid)
    except Exception as e:  # recorded as a failure in the results, not hidden
        status = f"failed: {type(e).__name__}"
    if status == "paused":
        return None
    db = service.db
    session = await db.sessions.find_one({"_id": sid}) or {}
    evidence = [r async for r in db.evidence.find({"session_id": sid})]
    events = [e async for e in db.events.find({"session_id": sid}).sort("seq", 1)]
    pages = await Nodes(service.deps)._pages({r["ref"]: r for r in evidence})
    pages_ok = {r["ref"]: check_passage(r, lambda d, n: pages.get((d, n))) is None for r in evidence
                if r["kind"] == "passage" and (r["document_id"], r["page"]) in pages}
    run = {"session": session, "evidence": evidence, "events": events, "pages_ok": pages_ok}
    return {"id": item["id"], "type": item["type"], "question": item["question"], "status": session["status"],
            "scores": score(item, run), "calls": session["budget"]["calls"], "tokens": session["budget"]["tokens"],
            "seconds": round(time.monotonic() - started, 1),
            "tool_failures": sum(e["type"] == "tool" and not e["data"]["ok"] for e in events),
            "providers": sorted({e["provider"] for e in events if e["type"] == "llm_attempt" and e.get("ok")}),
            "stop_reason": session["stop_reason"], "report": session["report"]}


async def run_variant(service: ResearchService, variant: str, items: list[dict[str, Any]], options: dict[str, Any],
                      results: Path) -> bool:
    """Run what is missing. False means the quota ended."""
    folder = results / variant
    folder.mkdir(parents=True, exist_ok=True)
    for item in items:
        path = folder / f"{item['id']}.json"
        if path.exists():
            continue
        result = await run_item(service, item, options)
        if result is None:
            print(f"{variant} {item['id']}: stopped, the model did not answer or the daily quota is used up. Run the same command later to continue.")
            return False
        meta = {"variant": variant, "options": options, "prompt_version": PROMPT_VERSION, "git_commit": git_commit(),
                "date": now().date().isoformat()}
        path.write_text(json.dumps({**meta, **result}, indent=1, ensure_ascii=False, default=str), "utf-8")
        print(f"{variant} {item['id']}: {result['status']}, {result['calls']} calls, {result['scores']}")
    return True


def table(results: Path) -> str:
    """The results as markdown, with counts and every target marked met or missed."""
    runs = {v: [json.loads(p.read_text("utf-8")) for p in sorted((results / v).glob("*.json"))] for v in [*EARLIER, *VARIANTS]}
    runs = {v: r for v, r in runs.items() if r}
    if not runs:
        return "No evaluation has been run yet."

    def total(rows: list[dict[str, Any]], metric: str) -> tuple[int, int]:
        scores = [r["scores"][metric] for r in rows if r["scores"].get(metric)]
        return sum(s[0] for s in scores), sum(s[1] for s in scores)
    lines = ["| Metric | Target | " + " | ".join(f"{v} ({len(r)})" for v, r in runs.items()) + " |",
             "| --- | --- |" + " --- |" * len(runs)]
    for metric, (_, name, target) in METRICS.items():
        cells = []
        for v, rows in runs.items():
            good, all_ = total(rows, metric)
            mark = "" if v != "baseline" or not all_ else (", met" if good / all_ >= target else ", missed")
            cells.append(f"{good} of {all_}{mark}" if all_ else "-")
        lines.append(f"| {name} | {target:.0%} | " + " | ".join(cells) + " |")
    for name, key in (("LLM calls per question", "calls"), ("Tokens per question", "tokens"), ("Seconds per question", "seconds")):
        lines.append(f"| {name} | - | " + " | ".join(f"{sum(r[key] for r in rows) / len(rows):,.1f}" for rows in runs.values()) + " |")
    lines.append("| Runs that failed | - | " + " | ".join(str(sum(r["status"] != "done" for r in rows)) for rows in runs.values()) + " |")
    all_rows = [r for rows in runs.values() for r in rows]
    models = sorted({p for r in all_rows for p in r["providers"]})
    lines += ["", f"Models: {', '.join(models) or 'none'}. Prompts: {', '.join(sorted({r['prompt_version'] for r in all_rows}))}. "
              f"Commits: {', '.join(sorted({r['git_commit'] for r in all_rows}))}. Dates: {min(r['date'] for r in all_rows)} to "
              f"{max(r['date'] for r in all_rows)}.",
              "Eight-question runs show a direction, not proof. Interpretation quality also needs a human sample of 30."]
    if len(models) > 1:
        lines.append("**More than one model answered, so differences between columns may come from the model.**")
    return "\n".join(lines)


def write_table(results: Path = RESULTS, readme: Path = ROOT / "README.md") -> str:
    text = table(results)
    (results / "SUMMARY.md").write_text(f"# Evaluation results\n\n{text}\n", "utf-8")
    page = readme.read_text("utf-8")
    new = re.sub(r"(<!-- results:start -->\n).*?(<!-- results:end -->)", lambda m: f"{m[1]}{text}\n{m[2]}", page, flags=re.S)
    readme.write_text(new, "utf-8")
    return text


async def check_dataset() -> int:
    """Is every expected figure and key sentence printed on the page the dataset names? Plain text matching."""
    from finsight_mcp.companies import get_company
    from finsight_mcp.documents.registry import Registry
    settings = get_settings()
    client, db = connect(settings)
    await create_indexes(db)
    registry, bad = Registry(db, Cache(settings.cache_dir, settings.cache_max_bytes)), 0
    items = load_items()
    for company in ("infosys", "tcs", "wipro"):
        await registry.documents(get_company(company), [], "")
    names = {e["document"] for i in items for e in [*i["expected_figures"], *(i.get("key_evidence") or [])]}
    contents = dict(zip(names, await asyncio.gather(*(registry.content(n) for n in names)), strict=True))
    for item in items:
        for e in [*item["expected_figures"], *(item.get("key_evidence") or [])]:
            page = contents[e["document"]][1]["pages"][e["page"] - 1]
            text = " ".join([*page["rows"], page["text"]])
            wanted = str(e.get("value") or e["text"])
            ok = _squash(wanted) in _squash(text)
            bad += not ok
            print(f"{'ok  ' if ok else 'BAD '} {item['id']} {e['document']} page {e['page']}: {wanted[:70]}")
    await client.close()
    print(f"{bad} problems")
    return 1 if bad else 0


def _squash(text: str) -> str:
    return re.sub(r"[\s,]", "", text.lower())


async def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--all", action="store_true")
    p.add_argument("--items", nargs="+")
    p.add_argument("--table", action="store_true")
    p.add_argument("--check-dataset", action="store_true")
    p.add_argument("--no-critic", action="store_true")
    p.add_argument("--no-documents", action="store_true")
    p.add_argument("--single-agent", action="store_true")
    p.add_argument("--max-cycles", type=int, choices=[0])
    a = p.parse_args()
    if a.check_dataset:
        return await check_dataset()
    chosen = [n for n, on in (("no_critic", a.no_critic), ("no_documents", a.no_documents), ("single_agent", a.single_agent),
                              ("no_replanning", a.max_cycles == 0)) if on]
    if not (a.all or a.items or a.table or chosen):
        p.print_help()
        return 2
    if not a.table:
        settings = get_settings()
        settings.require_llm()
        settings.llm_fallback = ""  # one model for every run, otherwise the runs compare models and not designs
        settings.require_llm()
        client, db = connect(settings)
        await create_indexes(db)
        gateway = build_gateway(db, settings)
        await gateway.load_today()
        async with open_tools(server_parameters(settings)) as tools, checkpoints(settings) as saver:
            service = ResearchService(Deps(db, gateway, tools, Cache(settings.cache_dir, settings.cache_max_bytes)), saver)
            for variant in list(VARIANTS) if a.all else chosen or ["baseline"]:
                options, ids = VARIANTS[variant]
                if not await run_variant(service, variant, load_items(a.items or ids), options, RESULTS):
                    break
        await client.close()
    print(write_table())
    return 0


if __name__ == "__main__":
    logging.disable(logging.INFO)
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(asyncio.run(main()))
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
