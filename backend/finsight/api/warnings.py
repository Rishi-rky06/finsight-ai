"""Scans, the list of warnings, company pages, cases and the watch list."""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from finsight.api.models import ErrorOut, SessionSummary, Started
from finsight.api.research import service_of
from finsight.scan import last_scans, ranked
from finsight.service import current_period
from finsight_mcp.analysis.flags import TITLES
from finsight_mcp.companies import load_companies

router = APIRouter(prefix="/api", responses={"4XX": {"model": ErrorOut}, "5XX": {"model": ErrorOut}})
CompanyId = Annotated[str, Path(pattern=r"^[a-z0-9]{1,20}$")]
Period = Annotated[str, Field(pattern=r"^FY\d{4}$")]


class ScanStart(BaseModel):
    investigate: int = Field(default=0, ge=0, le=5)


class ScanState(BaseModel):
    id: str
    status: Literal["running", "done", "failed"]
    done: int
    total: int
    created_at: datetime
    failed: list[str]
    cases: list[str]


class Flag(BaseModel):
    rule: str
    title: str
    text: str
    points: int
    trend: Literal["new", "worse", "better", "same", "resolved"]
    case_id: str | None = None


class Warnings(BaseModel):
    company: str
    name: str
    industry: str
    period: str
    source: str
    points: int
    flags: list[Flag]
    resolved: list[Flag]
    changes: list[str]
    watched: bool


class WarningList(BaseModel):
    scan: ScanState | None  # the newest one, which may still be running
    period: str | None
    periods: list[str]
    rules: dict[str, str]
    industries: list[str]
    matching: int
    rows: list[Warnings]


class CompanyPage(BaseModel):
    id: str
    name: str
    industry: str
    watched: bool
    years: list[Warnings]
    sessions: list[SessionSummary]


class CaseStart(BaseModel):
    company_id: str
    period: Period
    rule: str
    again: bool = False


@router.post("/scans", status_code=201)
async def start_scan(body: ScanStart, request: Request) -> Started:
    try:
        await service_of(request).start_scan(body.investigate)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return Started(id=None, goto="/warnings")


@router.get("/warnings")
async def warnings(request: Request, period: Annotated[str | None, Query(pattern=r"^FY\d{4}$")] = None, rule: str = "", trend: str = "",
                   industry: str = "", watched: bool = False, limit: Annotated[int, Query(ge=1, le=220)] = 25) -> WarningList:
    """The ranked list. `rule` and `trend` take several values with commas, and `industry` the start of a name."""
    db = service_of(request).db
    newest = await db.scans.find_one({}, {"rows": 0}, sort=[("created_at", -1)])
    latest, earlier = await last_scans(db)
    state = ScanState(**newest, id=newest["_id"]) if newest else None
    if latest is None:
        return WarningList(scan=state, period=None, periods=[], rules=TITLES, industries=[], matching=0, rows=[])
    chosen = period or current_period(latest)
    if chosen not in latest["periods"]:
        raise HTTPException(422, f"The last scan covers {latest['periods'][0]} to {latest['periods'][-1]}.")
    on = {w["_id"] async for w in db.watched.find()}
    rules, trends = {r for r in rule.split(",") if r}, {t for t in trend.split(",") if t}
    rows = []
    for row in ranked(latest, earlier, chosen):
        def fits(f: dict[str, Any]) -> bool:
            return (not rules or f["rule"] in rules) and (not trends or f["trend"] in trends)
        hits = [f for f in [*row["flags"], *row["resolved"]] if fits(f)]
        if not hits or not row["industry"].startswith(industry) or (watched and row["company"] not in on):
            continue
        if not row["flags"] and "resolved" not in trends and not watched:
            continue
        # With a rule chosen, its size decides the order; otherwise all warnings together do.
        rows.append((sum(f["points"] for f in hits) if rules or trends else row["points"], row))
    rows.sort(key=lambda r: (-r[0], -r[1]["points"], r[1]["name"]))
    if watched:
        rows.sort(key=lambda r: not r[1]["changes"])
    shown = [r for _, r in rows[:limit]]
    cases = await _cases(db, [r["company"] for r in shown])
    return WarningList(scan=state, period=chosen, periods=latest["periods"], rules=TITLES, matching=len(rows),
                       industries=sorted({c.industry for c in load_companies().values() if c.industry}),
                       rows=[_row(r, cases, on) for r in shown])


@router.get("/companies/{company_id}")
async def company(company_id: CompanyId, request: Request) -> CompanyPage:
    db, known = service_of(request).db, load_companies().get(company_id)
    if known is None:
        raise HTTPException(404, "This company is not covered.")
    latest, earlier = await last_scans(db)
    cases = await _cases(db, [company_id])
    on = {w["_id"] async for w in db.watched.find({"_id": company_id})}
    years = [_row(r, cases, on) for p in reversed(latest["periods"] if latest else [])
             for r in (ranked({**latest, "rows": {company_id: latest["rows"][company_id]}}, earlier, p) if latest and company_id in latest["rows"] else [])]
    sessions = db.sessions.find({"company_ids": company_id}, {"question": 1, "status": 1, "created_at": 1}).sort("created_at", -1).limit(20)
    return CompanyPage(id=company_id, name=known.short, industry=known.industry, watched=bool(on), years=years,
                       sessions=[SessionSummary(**s, id=s["_id"]) async for s in sessions])


@router.post("/cases", status_code=201)
async def open_case(body: CaseStart, request: Request) -> Started:
    try:
        sid = await service_of(request).open_case(body.company_id, body.period, body.rule, body.again)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return Started(id=sid, goto=f"/run/{sid}")


@router.put("/watched/{company_id}", status_code=204)
async def watch(company_id: CompanyId, request: Request) -> None:
    await _set_watch(request, company_id, True)


@router.delete("/watched/{company_id}", status_code=204)
async def unwatch(company_id: CompanyId, request: Request) -> None:
    await _set_watch(request, company_id, False)


async def _set_watch(request: Request, company_id: str, on: bool) -> None:
    try:
        await service_of(request).watch(company_id, on)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


async def _cases(db: Any, companies: list[str]) -> dict[tuple[str, str, str, str], str]:
    """(company, year, rule, wording) -> the newest case about it. A changed warning has a new wording, so no case yet."""
    out = {}
    async for s in db.sessions.find({"company_ids": {"$in": companies}, "options.mode": "case", "options.anomaly": {"$exists": True},
                                     "status": {"$nin": ["failed", "cancelled"]}}, {"options": 1}).sort("created_at", 1):
        a = s["options"]["anomaly"]
        out[a["company_id"], a["period"], a["rule"], a["message"]] = s["_id"]
    return out


def _row(r: dict[str, Any], cases: dict[tuple[str, str, str, str], str], watched: set[str]) -> Warnings:
    found = [{**f, "case_id": cases.get((r["company"], r["period"], f["rule"], f["text"]))} for f in r["flags"]]
    return Warnings(**{**r, "flags": found}, watched=r["company"] in watched)
