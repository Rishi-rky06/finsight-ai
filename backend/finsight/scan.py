"""The scanner: calculates every covered company's figures, applies the warning rules and remembers each scan.

No model is called. The figures come through the same MCP tool that a research session uses.
"""

import asyncio
import uuid
from collections import Counter
from decimal import Decimal
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from finsight.schemas import now
from finsight.tool_client import ToolClient
from finsight_mcp.analysis import flags
from finsight_mcp.companies import load_companies
from finsight_mcp.statements import latest_period

PARALLEL = 5
YEARS = 3
KEEP = 20  # scans kept for comparison


def scan_periods() -> list[str]:
    last = int(latest_period()[2:])
    return [f"FY{y}" for y in range(last - YEARS + 1, last + 1)]


def read_company(data: dict[str, Any], periods: list[str], finance: bool = False) -> dict[str, Any]:
    """Values and warnings per year, from the one source that has most of them, so that sources never mix."""
    sources = Counter(tuple(c["id"].split(":")[-3:]) for c in data["calculations"] if c["value"] is not None)
    if not sources:
        return {"source": None, "years": {}}
    best = max(sources, key=lambda s: (sources[s], s))
    years: dict[str, Any] = {}
    for p in periods:
        values = {c["metric"]: c["value"] for c in data["calculations"]
                  if c["value"] is not None and c["period"] == p and tuple(c["id"].split(":")[-3:]) == best
                  and not (finance and c["metric"].startswith(flags.NOT_FOR_FINANCE))}
        if values:
            years[p] = {"flags": flags.find({k: Decimal(v) for k, v in values.items()}), "values": values}
    return {"source": best[-1], "years": years}


async def new_scan(db: AsyncDatabase, investigate: int) -> str:
    if await db.scans.find_one({"status": "running"}):
        raise RuntimeError("A scan is already running.")
    sid = uuid.uuid4().hex[:12]
    await db.scans.insert_one({"_id": sid, "status": "running", "created_at": now(), "finished_at": None, "done": 0,
                               "total": len(load_companies()), "periods": scan_periods(), "investigate": investigate,
                               "failed": [], "rows": {}, "cases": []})
    return sid


async def run_scan(db: AsyncDatabase, tools: ToolClient, sid: str) -> dict[str, Any]:
    """Fills in the scan and returns it. A company that fails is listed, and the scan goes on."""
    gate, allowed = asyncio.Semaphore(PARALLEL), tools.allowed({"financials"})
    periods = scan_periods()

    async def one(company_id: str) -> None:
        async with gate:
            result = await tools.call(allowed, "calculate_metrics", {"company_ids": [company_id], "periods": periods})
        row = read_company(result["data"], periods, load_companies()[company_id].holds_client_money) if result["ok"] else None
        change: dict[str, Any] = {"$inc": {"done": 1}}
        if row and row["years"]:
            change["$set"] = {f"rows.{company_id}": row}
        else:
            change["$push"] = {"failed": company_id}
        await db.scans.update_one({"_id": sid}, change)
    await asyncio.gather(*(one(c) for c in load_companies()))
    await db.scans.update_one({"_id": sid}, {"$set": {"status": "done", "finished_at": now()}})
    old = [s["_id"] async for s in db.scans.find({"status": "done"}, {"_id": 1}).sort("created_at", -1).skip(KEEP)]
    if old:
        await db.scans.delete_many({"_id": {"$in": old}})
    done = await db.scans.find_one({"_id": sid})
    assert done is not None
    return done


async def last_scans(db: AsyncDatabase) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The latest finished scan and the one before it."""
    found = [s async for s in db.scans.find({"status": "done"}).sort("created_at", -1).limit(2)]
    return (found + [None, None])[0], (found + [None, None])[1]


def ranked(scan: dict[str, Any], earlier: dict[str, Any] | None, period: str) -> list[dict[str, Any]]:
    """Companies with a warning now or resolved since the year before, most points first."""
    out, before = [], flags_before(scan, period)
    companies = load_companies()
    for company_id, row in scan["rows"].items():
        year = row["years"].get(period)
        if year is None or company_id not in companies:
            continue
        marked, resolved = flags.trend(before.get(company_id, []), year["flags"])
        if marked or resolved:
            out.append({"company": company_id, "name": companies[company_id].short, "industry": companies[company_id].industry,
                        "period": period, "source": row["source"], "points": sum(f["points"] for f in marked),
                        "flags": marked, "resolved": resolved, "changes": changes(earlier, company_id, period, year["flags"])})
    return sorted(out, key=lambda r: (-r["points"], r["name"]))


def flags_before(scan: dict[str, Any], period: str) -> dict[str, list[dict[str, Any]]]:
    prior = f"FY{int(period[2:]) - 1}"
    return {c: row["years"].get(prior, {}).get("flags", []) for c, row in scan["rows"].items()}


def changes(earlier: dict[str, Any] | None, company_id: str, period: str, current: list[dict[str, Any]]) -> list[str]:
    """What is different from the scan before, for the same company. Empty when that scan did not have it."""
    row = (earlier or {}).get("rows", {}).get(company_id)
    if row is None:
        return []
    old_year = row["years"].get(period)
    if old_year is None:
        return [f"{period} results are new since the last scan"]
    marked, resolved = flags.trend(old_year["flags"], current)
    return [f"{f['trend'].capitalize()} since the last scan: {f['title']}" for f in [*marked, *resolved] if f["trend"] != "same"]
