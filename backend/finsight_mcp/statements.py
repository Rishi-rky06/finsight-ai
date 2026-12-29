"""Statement facts for a company: filing first, then EDGAR, then Yahoo."""

from datetime import timedelta

from pymongo.asynchronous.database import AsyncDatabase

from finsight.config import ToolSettings
from finsight.schemas import FinancialFact, now
from finsight_mcp.analysis.metrics import previous
from finsight_mcp.companies import get_company
from finsight_mcp.documents.cache import Cache
from finsight_mcp.facts import groups, load_facts, save_facts
from finsight_mcp.sources import edgar, yahoo
from finsight_mcp.web.safe_fetch import FetchError


def latest_period() -> str:
    """The newest fiscal year likely to be published; Indian IT companies report in April."""
    today = now()
    return f"FY{today.year if today.month >= 5 else today.year - 1}"


def clean_periods(periods: list[str] | None) -> list[str]:
    """Valid, sorted periods. The default is the latest two years."""
    if not periods:
        return [previous(latest_period()), latest_period()]
    for p in periods:
        if len(p) != 6 or not p.startswith("FY") or not p[2:].isdigit():
            raise ValueError(f"Period {p!r} must look like FY2023")
    if len(set(periods)) > 8:
        raise ValueError("At most 8 periods")
    return sorted(set(periods))


async def statement_groups(db: AsyncDatabase, settings: ToolSettings, cache: Cache, company_id: str,
                           periods: list[str], basis: str) -> tuple[list[list[FinancialFact]], list[str]]:
    """Comparable fact sets for the periods and the year before each, best set first, plus notes."""
    company = get_company(company_id)
    wanted = sorted({*periods, *(previous(p) for p in periods)})
    notes: list[str] = []
    query = {"company_id": company_id, "period": {"$in": wanted}, "basis": {"$in": [basis, "unknown"]}}

    async def missing() -> set[str]:
        fresh = (now() - timedelta(days=1)).isoformat()
        have = [f for f in await load_facts(db, **query) if f.metric == ("net_profit" if company.lender else "operating_cash_flow") and
                (f.source != "yahoo" or f.retrieved_at > yahoo.ROWS_CHANGED) and
                (f.source == "filing" or f.period != latest_period() or f.retrieved_at.isoformat() > fresh)]
        one_set = [{f.period for f in g} for g in groups(have)]
        return set(wanted) - max(one_set, key=len, default=set())

    if basis == "consolidated":
        if await missing():
            try:
                await save_facts(db, await edgar.get_statements(company, wanted, cache, settings.sec_user_agent))
            except FetchError as e:
                notes.append(f"SEC EDGAR was not available for {company.name}: {e}")
        if await missing() & set(periods) and not company.sec_cik:
            try:
                await save_facts(db, await yahoo.get_statements(company, wanted))
            except Exception as e:  # yfinance raises many unrelated types
                notes.append(f"Yahoo Finance was not available for {company.name}: {type(e).__name__}")
    found = groups(await load_facts(db, **query))
    covered = {f.period for g in found for f in g}
    for p in periods:
        if p not in covered:
            notes.append(f"No {basis} statement figures found for {company.name} {p}")
    return found, notes
