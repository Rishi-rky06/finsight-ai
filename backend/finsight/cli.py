"""One research run in the terminal:  uv run python -m finsight.cli "question" """

import argparse
import asyncio
import logging
import sys

import structlog

from finsight.config import get_settings
from finsight.db import connect, create_indexes
from finsight.graph.nodes import Deps
from finsight.llm.gateway import build_gateway
from finsight.schemas import ResearchRequest
from finsight.service import ResearchService, checkpoints
from finsight.tool_client import open_tools, server_parameters
from finsight_mcp.documents.cache import Cache


def print_report(report: dict) -> None:
    for s in report["sections"]:
        print(f"\n## {s['title']}\n{s['text']}")
    for t in report["tables"]:
        print(f"\n## {t['title']}\n  {'':54}" + "".join(f"{c:>20}" for c in t["columns"]))
        for r in t["rows"]:
            print(f"  {r['company'] + ' ' + r['name']:54}" + "".join(f"{c['text'] if c else '-':>20}" for c in r["cells"]))
    for title, items in (("Claims", [f"[{c['label']}] {c['text']}" for c in report["claims"]]),
                         ("Contradictions", report["contradictions"]), ("Unresolved", report["unresolved"]),
                         ("Limitations", report["limitations"]),
                         ("Sources", [f"[{s['n']}] {s['title']}{', page ' + str(s['page']) if s['kind'] == 'passage' and s['page'] else ''} {s.get('value', '')} {s['url'] or s.get('formula', '')}"
                                      for s in report["sources"]])):
        if items:
            print(f"\n## {title}\n" + "\n".join(f"- {i}" for i in items))
    print(f"\n{report['stop_reason']} {report['disclaimer']}")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--depth", choices=["quick", "standard"], default="standard")
    args = parser.parse_args()
    settings = get_settings()
    settings.require_llm()
    client, db = connect(settings)
    await create_indexes(db)
    gateway = build_gateway(db, settings)
    await gateway.load_today()
    async with open_tools(server_parameters(settings)) as tools, checkpoints(settings) as saver:
        service = ResearchService(Deps(db, gateway, tools, Cache(settings.cache_dir, settings.cache_max_bytes)), saver)
        sid = await service.create(ResearchRequest(question=args.question, depth=args.depth))
        run = asyncio.create_task(service.run(sid))
        seen = 0
        while True:
            finished = run.done()
            async for e in db.events.find({"session_id": sid, "seq": {"$gt": seen}}).sort("seq", 1):
                seen = e["seq"]
                print(f"{seen:3} {e['type']:16} {e['summary']}")
            if finished:
                break
            await asyncio.sleep(0.3)
        status = await run
        session = await db.sessions.find_one({"_id": sid})
        assert session is not None
        if session["report"]:
            print_report(session["report"])
        print(f"\nSession {sid}: {status}, {session['budget']['calls']} LLM calls, {session['budget']['tokens']} tokens")
    await client.close()
    return 0 if status == "done" else 1


if __name__ == "__main__":
    logging.disable(logging.INFO)
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))
    if isinstance(sys.stdout, __import__("io").TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(asyncio.run(main()))
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
