"""Runs sessions one at a time, and pauses, resumes and cancels them."""

import asyncio
import contextlib
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import structlog
from langgraph.checkpoint.mongodb import MongoDBSaver
from pymongo import MongoClient

from finsight import promises, scan
from finsight.config import ToolSettings
from finsight.db import log_event
from finsight.evidence import store
from finsight.graph.nodes import Cancelled, Deps, make_report
from finsight.graph.state import initial_state
from finsight.graph.workflow import build_graph
from finsight.llm.gateway import ProvidersUnavailable
from finsight.questions import Job, sort_question
from finsight.schemas import Budget, ResearchRequest, now
from finsight_mcp.analysis.flags import QUESTIONS
from finsight_mcp.analysis.metrics import previous
from finsight_mcp.companies import MAX_COMPANIES, load_companies
from finsight_mcp.names import named_companies, suggest

ACTIVE = ("queued", "running")
CLEANUP_SECONDS = 1800
CALLS_PER_CASE = 8
RESCAN_AFTER = timedelta(days=7)


class ResearchService:
    def __init__(self, deps: Deps, checkpointer: Any):
        self.deps, self.db = deps, deps.db
        self.graph = build_graph(deps, checkpointer)
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.scan_task: asyncio.Task[None] | None = None

    async def ask(self, request: ResearchRequest) -> tuple[str, str | None]:
        """Do what the question asks for. Returns the page that shows the result, and the session ID if there is one."""
        self._check_known(request.company_ids)
        job = sort_question(request.question, request.company_ids)
        one = job.companies[0] if len(job.companies) == 1 else None
        if job.kind == "find":
            return "/warnings" + ("?" + urlencode(job.filters) if job.filters else ""), None
        if job.kind == "scan":
            await self.start_scan(job.investigate)
            return "/warnings", None
        if job.kind in ("watch", "unwatch"):
            for company_id in job.companies:
                await self.watch(company_id, job.kind == "watch")
            return f"/company/{one}" if one else "/warnings?watched=1", None
        if job.kind == "company" and one:
            return f"/company/{one}", None
        if job.kind == "promises" and not one:
            raise ValueError("Check the plans of one company at a time.")
        if job.kind == "investigate" and one and (sid := await self._case_from_scan(one, request)):
            return f"/run/{sid}", sid
        sid = await self.create(request, self._options(job, one))
        await self.start(sid)
        return f"/run/{sid}", sid

    @staticmethod
    def _options(job: Job, one: str | None) -> dict[str, Any] | None:
        mode = {"promises": "promises", "challenge": "challenge", "investigate": "case", "reasons": "case"}.get(job.kind)
        return {"mode": mode} if mode and (one or mode == "challenge") else None

    async def _case_from_scan(self, company_id: str, request: ResearchRequest) -> str | None:
        """The heaviest warning of the last scan, for the year asked about or the latest one."""
        latest, _ = await scan.last_scans(self.db)
        years = latest["rows"].get(company_id, {}).get("years", {}) if latest else {}
        asked = request.periods or named_periods(request.question)
        for period in [asked[-1]] if asked else sorted(years, reverse=True):
            if found := years.get(period, {}).get("flags"):
                return await self.open_case(company_id, period, found[0]["rule"])
        return None

    async def open_case(self, company_id: str, period: str, rule: str, again: bool = False) -> str:
        """Start a case from a warning of the last scan, or return the one that already covers the same warning."""
        self._check_known([company_id])
        latest, _ = await scan.last_scans(self.db)
        year = (latest or {}).get("rows", {}).get(company_id, {}).get("years", {}).get(period, {})
        warning = next((f for f in year.get("flags", []) if f["rule"] == rule), None)
        if warning is None:
            raise ValueError("The last scan has no such warning.")
        old = await self.db.sessions.find_one({"company_ids": [company_id], "options.mode": "case", "options.anomaly.rule": rule,
                                               "options.anomaly.period": period, "options.anomaly.message": warning["text"],
                                               "status": {"$nin": ["failed", "cancelled"]}}, sort=[("created_at", -1)])
        if old and not again:
            return old["_id"]
        name = load_companies()[company_id].short.removesuffix(" Limited")
        sid = await self.create(
            ResearchRequest(question=QUESTIONS[rule].format(name=name, period=period), company_ids=[company_id], periods=[previous(period), period]),
            {"mode": "case", "anomaly": {"rule": rule, "company_id": company_id, "period": period, "message": warning["text"]}})
        await self.start(sid)
        return sid

    # ---- Scans and watching -------------------------------------------------------------------

    async def start_scan(self, investigate: int = 0) -> str:
        """Scan in the background. Afterwards the heaviest warnings become cases, as far as the model quota allows."""
        try:
            sid = await scan.new_scan(self.db, investigate)
        except RuntimeError as e:
            raise ValueError(str(e)) from None
        self.scan_task = asyncio.create_task(self._scan(sid, investigate))
        return sid

    async def _scan(self, sid: str, investigate: int) -> None:
        try:
            done = await scan.run_scan(self.db, self.deps.tools, sid)
            cases = []
            period = current_period(done)
            left = sum(q["requests_left"] for q in self.deps.gateway.quota().values())
            for row in [r for r in scan.ranked(done, None, period) if r["flags"]][:investigate]:
                if left < CALLS_PER_CASE:
                    break
                left -= CALLS_PER_CASE
                cases.append(await self.open_case(row["company"], period, row["flags"][0]["rule"]))
            await self.db.scans.update_one({"_id": sid}, {"$set": {"cases": cases}})
        except Exception as e:
            structlog.get_logger().error("scan_failed", scan_id=sid, error=repr(e))
            await self.db.scans.update_one({"_id": sid}, {"$set": {"status": "failed", "finished_at": now()}})

    async def stop_scan(self) -> None:
        if self.scan_task and not self.scan_task.done():
            self.scan_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.scan_task

    async def watch(self, company_id: str, on: bool) -> None:
        self._check_known([company_id])
        if on:
            await self.db.watched.update_one({"_id": company_id}, {"$setOnInsert": {"since": now()}}, upsert=True)
        else:
            await self.db.watched.delete_one({"_id": company_id})

    async def scan_if_due(self) -> None:
        """At start-up: watched companies deserve a fresh scan once a week. It costs no model call."""
        latest, _ = await scan.last_scans(self.db)
        if await self.db.watched.find_one({}) and (latest is None or now() - latest["created_at"] > RESCAN_AFTER):
            await self.start_scan()

    @staticmethod
    def _check_known(company_ids: list[str]) -> None:
        unknown = set(company_ids) - set(load_companies())
        if unknown:
            raise ValueError(f"Unknown company: {', '.join(sorted(unknown))}")

    # ---- Sessions -----------------------------------------------------------------------------

    async def create(self, request: ResearchRequest, options: dict[str, Any] | None = None) -> str:
        sid = uuid.uuid4().hex[:12]
        self._check_known(request.company_ids)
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
        if session["options"].get("mode") == "promises":
            return await self._run_promises(session)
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

    async def _run_promises(self, session: dict[str, Any]) -> str:
        """Short enough to start again after a pause. Filings already read come from the cache."""
        sid = session["_id"]
        await self._status(sid, "running", "Started", error=None)
        fresh = Budget.for_depth(session["depth"]).model_dump()
        await self.db.sessions.update_one({"_id": sid}, {"$set": {"budget": fresh}})
        try:
            await promises.run(self.deps, {**session, "budget": fresh, "periods": session["periods"] or named_periods(session["question"])})
        except Cancelled:
            return await self._status(sid, "cancelled", "Cancelled")
        except ProvidersUnavailable as e:
            return await self._status(sid, "paused", "Paused: no language model is available now. Resume later.", error=str(e))
        except Exception as e:
            await self._status(sid, "failed", f"Failed: {type(e).__name__}", error=f"{type(e).__name__}: {str(e)[:300]}")
            raise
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
        await self.db.scans.update_many({"status": "running"}, {"$set": {"status": "failed", "finished_at": now()}})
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


def current_period(done: dict[str, Any]) -> str:
    """The newest year that at least half of the companies have reported."""
    rows = list(done["rows"].values())
    return next((p for p in reversed(done["periods"]) if 2 * sum(p in r["years"] for r in rows) >= len(rows)), done["periods"][-1])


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
