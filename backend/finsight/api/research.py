"""Research sessions: start, list, read, follow, resume and cancel."""

import asyncio
from collections.abc import AsyncIterable
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Path, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pymongo.asynchronous.database import AsyncDatabase

from finsight.api.models import (
    CompanyOut,
    ErrorOut,
    EventOut,
    Evidence,
    Options,
    Session,
    SessionSummary,
    Started,
)
from finsight.schemas import ResearchRequest
from finsight.service import ACTIVE, ResearchService
from finsight_mcp.companies import load_companies
from finsight_mcp.statements import latest_period

POLL_SECONDS = 0.3
router = APIRouter(prefix="/api", responses={"4XX": {"model": ErrorOut}, "5XX": {"model": ErrorOut}})
SessionId = Annotated[str, Path(pattern=r"^[0-9a-f]{12}$")]


def service_of(request: Request) -> ResearchService:
    return request.app.state.service


async def session_of(db: AsyncDatabase, sid: str) -> dict[str, Any]:
    found = await db.sessions.find_one({"_id": sid})
    if found is None:
        raise HTTPException(404, "There is no session with this ID")
    return {**found, "id": sid}


@router.get("/options")
async def options() -> Options:
    last = int(latest_period()[2:])
    return Options(companies=[CompanyOut(id=c.id, name=c.short) for c in load_companies().values()],
                   periods=[f"FY{y}" for y in range(last, last - 5, -1)])


@router.post("/research", status_code=201)
async def start(body: ResearchRequest, request: Request) -> Started:
    service = service_of(request)
    try:
        goto, sid = await service.ask(body)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return Started(id=sid, goto=goto)


@router.get("/research")
async def sessions(request: Request) -> list[SessionSummary]:
    rows = service_of(request).db.sessions.find({}, {"question": 1, "status": 1, "created_at": 1}).sort("created_at", -1).limit(30)
    return [SessionSummary(**r, id=r["_id"]) async for r in rows]


@router.get("/research/{sid}")
async def read(sid: SessionId, request: Request) -> Session:
    db = service_of(request).db
    found = await session_of(db, sid)
    models = await db.events.distinct("provider", {"session_id": sid, "type": "llm_attempt", "ok": True})
    return Session(**found, models=models)


@router.get("/research/{sid}/evidence/{ref}")
async def evidence(sid: SessionId, ref: Annotated[str, Path(pattern=r"^[FCP]\d{1,4}$")], request: Request) -> Evidence:
    found = await service_of(request).db.evidence.find_one({"session_id": sid, "ref": ref})
    if found is None:
        raise HTTPException(404, "There is no evidence with this ID")
    return Evidence(**found)


@router.get("/research/{sid}/events", response_class=EventSourceResponse)
async def events(sid: SessionId, request: Request, last_event_id: Annotated[int, Header(ge=0)] = 0
                 ) -> AsyncIterable[ServerSentEvent]:
    """Every event after `Last-Event-ID`, then new ones as they happen, then one `end` event."""
    db, after = service_of(request).db, last_event_id
    while True:
        async for e in db.events.find({"session_id": sid, "seq": {"$gt": after}}).sort("seq", 1):
            after = e["seq"]
            data = {**{k: e[k] for k in ("provider", "role", "ok", "tokens", "seconds") if k in e}, **e.get("data", {})}
            yield ServerSentEvent(data=EventOut(**{**e, "data": data}), id=str(after), event="step")
        last = await db.events.find_one({"session_id": sid}, sort=[("seq", -1)])
        # The log itself says whether the run is over, so its last event can never be missed.
        if last is None or (last["seq"] == after and last["type"] == "status" and last["data"]["status"] not in ACTIVE):
            yield ServerSentEvent(data={"status": last["data"]["status"] if last else None}, event="end")
            return
        await asyncio.sleep(POLL_SECONDS)


@router.post("/research/{sid}/resume", status_code=202)
async def resume(sid: SessionId, request: Request) -> Started:
    service = service_of(request)
    found = await session_of(service.db, sid)
    if found["status"] != "paused":
        raise HTTPException(409, f"Only a paused session can be resumed. This one is {found['status']}.")
    await service.resume(sid)
    return Started(id=sid, goto=f"/run/{sid}")


@router.post("/research/{sid}/cancel", status_code=202)
async def cancel(sid: SessionId, request: Request) -> Started:
    service = service_of(request)
    found = await session_of(service.db, sid)
    if found["status"] not in (*ACTIVE, "paused"):
        raise HTTPException(409, f"This session is already {found['status']}.")
    await service.cancel(sid)
    return Started(id=sid, goto=f"/run/{sid}")
