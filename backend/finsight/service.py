"""Runs sessions one at a time, and pauses, resumes and cancels them."""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from langgraph.checkpoint.mongodb import MongoDBSaver
from pymongo import MongoClient

from finsight.config import ToolSettings
from finsight.db import log_event
from finsight.evidence import store
from finsight.graph.nodes import Cancelled, Deps, make_report
from finsight.graph.state import initial_state
from finsight.graph.workflow import build_graph
from finsight.llm.gateway import ProvidersUnavailable
from finsight.schemas import Budget, ResearchRequest, now
from finsight_mcp.companies import MAX_COMPANIES, load_companies, named_companies, suggest

ACTIVE = ("queued", "running")
CLEANUP_SECONDS = 1800


class ResearchService:
    def __init__(self, deps: Deps, checkpointer: Any):
        self.deps, self.db = deps, deps.db
        self.graph = build_graph(deps, checkpointer)
        self.queue: asyncio.Queue[str] = asyncio.Queue()

    async def create(self, request: ResearchRequest, options: dict[str, Any] | None = None) -> str:
        sid = uuid.uuid4().hex[:12]
        unknown = set(request.company_ids) - set(load_companies())
        if unknown:
            raise ValueError(f"Unknown company: {', '.join(sorted(unknown))}")
        # Settled before any model is called, so a question about no covered company costs nothing.
        companies = request.company_ids or named_companies(request.question)
        if not companies:
            raise ValueError(f"No covered company is named in the question. {suggest(request.question)}")
        if len(companies) > MAX_COMPANIES:
            raise ValueError(f"Ask about at most {MAX_COMPANIES} companies at a time. This question names {len(companies)}.")
        budget = Budget.for_depth(request.depth)
        if options and "max_cycles" in options:
            budget.max_cycles = options["max_cycles"]
        await self.db.sessions.insert_one({
            "_id": sid, **request.model_dump(), "company_ids": companies, "status": "queued", "created_at": now(), "plan": None, "plans": [],
            "budget": budget.model_dump(), "report": None, "stop_reason": None, "error": None, "cancel_requested": False,
            "options": options or {}})
        await log_event(self.db, sid, "queued", "Waiting to start")
        return sid

    async def start(self, sid: str) -> None:
        await self.queue.put(sid)

    async def work(self) -> None:
        """The queue. Free limits make parallel runs pointless, so there is one worker."""
        while True:
            try:
                sid = await asyncio.wait_for(self.queue.get(), CLEANUP_SECONDS)
            except TimeoutError:  # nothing to do for a while: remove expired files
                self.deps.cache.cleanup()
                continue
            try:
                await self.run(sid)
            except Exception as e:  # one broken session must not stop the queue
                structlog.get_logger().error("session_crashed", session_id=sid, error=repr(e))
            finally:
                self.queue.task_done()

    async def run(self, sid: str) -> str:
        """Run or continue a session until it is done, paused, cancelled or failed. Returns the status."""
        session = await self.db.sessions.find_one({"_id": sid})
        if session is None or session["status"] not in ("queued", "paused"):
            return session["status"] if session else "missing"
        config = {"configurable": {"thread_id": sid}, "recursion_limit": 40}
        saved = await self.graph.aget_state(config)
        await self._status(sid, "running", "Started" if not saved.next else f"Continuing at: {saved.next[0]}", error=None)
        start = None if saved.next else initial_state(
            sid, session["question"], session["company_ids"] or named_companies(session["question"]),
            session["periods"] or named_periods(session["question"]), session["budget"], session["options"])
        if saved.next and saved.values["calls_left"] < 3:  # resuming comes with a new budget
            fresh = Budget.for_depth(session["depth"])
            await self.graph.aupdate_state(config, {"budget": fresh.model_dump(), "calls_left": fresh.calls_left})
        try:
            await self.graph.ainvoke(start, config)
        except Cancelled:
            return await self._status(sid, "cancelled", "Cancelled")
        except ProvidersUnavailable as e:
            await self._partial_report(sid, config, str(e))
            return await self._status(sid, "paused", "Paused: no language model is available now. Resume later.", error=str(e))
        except Exception as e:
            await self._status(sid, "failed", f"Failed: {type(e).__name__}", error=f"{type(e).__name__}: {str(e)[:300]}")
            raise
        self.deps.cache.cleanup()
        return await self._status(sid, "done", "Finished")

    async def resume(self, sid: str) -> None:
        await self.db.sessions.update_one({"_id": sid}, {"$set": {"status": "queued", "cancel_requested": False}})
        await log_event(self.db, sid, "queued", "Waiting to resume")
        await self.start(sid)

    async def cancel(self, sid: str) -> None:
        """Stops after the current step. A session that is not running is cancelled at once."""
        session = await self.db.sessions.find_one({"_id": sid})
        await self.db.sessions.update_one({"_id": sid}, {"$set": {"cancel_requested": True}})
        if session and session["status"] in ("queued", "paused"):
            await self._status(sid, "cancelled", "Cancelled")

    async def pause_interrupted(self) -> None:
        """At startup, whatever was active when the last process stopped can be resumed."""
        async for s in self.db.sessions.find({"status": {"$in": ACTIVE}}):
            await self._status(s["_id"], "paused", "Paused: the server restarted")

    async def _partial_report(self, sid: str, config: dict, reason: str) -> None:
        saved = await self.graph.aget_state(config)
        if saved.values and saved.values["plan"]:
            evidence = await store.load(self.db, sid)
            await self.db.sessions.update_one({"_id": sid}, {"$set": {
                "report": {**make_report(saved.values, None, evidence, f"Paused: {reason}"), "partial": True}}})

    async def _status(self, sid: str, status: str, summary: str, **fields: Any) -> str:
        await self.db.sessions.update_one({"_id": sid}, {"$set": {"status": status, "updated_at": now(), **fields}})
        await log_event(self.db, sid, "status", summary, data={"status": status})
        return status


def named_periods(question: str) -> list[str]:
    """Fiscal years written in the question, with the year before a single one."""
    years = sorted({int(y) if len(y) == 4 else 2000 + int(y) for y in re.findall(r"\bFY ?'?(\d{4}|\d{2})\b", question, re.I)})
    if not years:
        return []
    first = years[0] - 1 if len(years) == 1 else years[0]
    return [f"FY{y}" for y in range(first, years[-1] + 1)][-6:]


@asynccontextmanager
async def checkpoints(settings: ToolSettings) -> AsyncIterator[MongoDBSaver]:
    client: MongoClient = MongoClient(settings.mongo_url)  # the library needs a synchronous client
    try:
        yield MongoDBSaver(client, db_name=settings.mongo_db)
    finally:
        client.close()
