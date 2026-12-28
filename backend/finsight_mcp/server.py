"""The financial research MCP server. Run alone with: uv run python -m finsight_mcp.server"""

import functools
import logging
import sys
from collections.abc import Awaitable, Callable
from typing import Literal

import structlog
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pymongo.asynchronous.database import AsyncDatabase

from finsight.config import ToolSettings
from finsight.db import connect
from finsight.schemas import FinancialFact
from finsight_mcp.analysis import metrics
from finsight_mcp.analysis.anomalies import detect
from finsight_mcp.companies import find_company, get_company, load_companies
from finsight_mcp.documents.cache import Cache
from finsight_mcp.results import Calculation, CompanyInfo, Passage, ToolOutput
from finsight_mcp.sources.filings import Filings, web_passages
from finsight_mcp.statements import clean_periods, statement_groups
from finsight_mcp.web import search as web
from finsight_mcp.web.safe_fetch import FetchError

BasisArg = Literal["consolidated", "standalone"]
MAX_SETS = 2  # comparable fact sets returned per company, for example rupee filing and dollar EDGAR


def readable_errors[**P, R](tool: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """The SDK hides the text of ordinary exceptions; the Planner needs to read ours."""
    @functools.wraps(tool)
    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await tool(*args, **kwargs)
        except (ValueError, FetchError) as e:
            raise ToolError(str(e)) from e
    return wrapped


def build_server(settings: ToolSettings, db: AsyncDatabase) -> MCPServer:
    server = MCPServer("finsight-research", log_level="WARNING",
                       instructions="Financial statements, filings and metrics for Infosys, TCS and Wipro.")
    cache = Cache(settings.cache_dir, settings.cache_max_bytes)
    filings = Filings(db, settings, cache)

    async def sets_for(company_ids: list[str], periods: list[str], basis: str) -> tuple[list[list[FinancialFact]], list[str]]:
        found, notes = [], []
        for company_id in dict.fromkeys(company_ids):
            groups, more = await statement_groups(db, settings, cache, company_id, periods, basis)
            found += groups[:MAX_SETS]
            notes += more
        return found, notes

    @server.tool()
    @readable_errors
    async def resolve_company(query: str) -> CompanyInfo:
        """Find a covered company by name, alias or ticker."""
        company = find_company(query)
        if company is None:
            raise ValueError(f"{query!r} is not covered. Covered: {', '.join(c.name for c in load_companies().values())}")
        return CompanyInfo(**company.model_dump(include={"id", "name", "tickers", "aliases"}))

    @server.tool()
    @readable_errors
    async def get_financial_statements(company_ids: list[str], periods: list[str] | None = None,
                                       basis: BasisArg = "consolidated",
                                       metrics: list[str] | None = None) -> ToolOutput:
        """Statement figures by fiscal year (like FY2023), quick first look. Also returns the year before each period."""
        years = clean_periods(periods)
        sets, notes = await sets_for(company_ids, years, basis)
        facts = [f for s in sets for f in s if not metrics or f.metric in metrics]
        if metrics and not facts:
            facts = [f for s in sets for f in s]
        return ToolOutput(facts=facts, notes=notes)

    @server.tool()
    @readable_errors
    async def calculate_metrics(company_ids: list[str], periods: list[str] | None = None,
                                basis: BasisArg = "consolidated") -> ToolOutput:
        """Growth, CAGR, margins, cash conversion, receivable days, returns, leverage, and the year-on-year cash effect of each cash flow line."""
        years = clean_periods(periods)
        sets, notes = await sets_for(company_ids, years, basis)
        out: list[Calculation] = []
        for s in sets:
            facts = _metrics.index(s)
            for period in years:
                out += _metrics.calculate(facts, period)
            for metric in ("revenue", "net_profit", "operating_cash_flow"):
                c = _metrics.cagr(facts, metric, years[0], years[-1])
                out += [c] if c else []
        return ToolOutput(facts=[f for s in sets for f in s], calculations=out, notes=notes)

    @server.tool()
    @readable_errors
    async def detect_anomalies(company_ids: list[str], periods: list[str] | None = None,
                               basis: BasisArg = "consolidated") -> ToolOutput:
        """Rules that flag unexpected movements, such as revenue rising while operating cash flow falls."""
        years = clean_periods(periods)
        sets, notes = await sets_for(company_ids, years, basis)
        out = ToolOutput(facts=[f for s in sets for f in s], notes=notes)
        for s in sets:
            facts = _metrics.index(s)
            for period in years:
                found, calcs = detect(facts, period)
                out.anomalies += found
                out.calculations += calcs
        return out

    @server.tool()
    @readable_errors
    async def discover_documents(company_ids: list[str], periods: list[str] | None = None, query: str = "",
                                 basis: BasisArg = "consolidated") -> ToolOutput:
        """List ranked filings for a company and years, with the reason each was chosen or skipped. Downloads nothing."""
        out = ToolOutput()
        for company_id in dict.fromkeys(company_ids):
            _, considered, notes = await filings.choose(get_company(company_id), clean_periods(periods), query, "narrative", basis)
            out.documents += considered
            out.notes += notes
        return out

    @server.tool()
    @readable_errors
    async def research_filings(query: str, company_ids: list[str], periods: list[str] | None = None,
                               basis: BasisArg = "consolidated", doc_types: list[str] | None = None) -> ToolOutput:
        """Find management commentary: picks the best 1 to 3 filings, reads them and returns the passages that match the query, with page numbers."""
        return await filings.research(query, list(dict.fromkeys(company_ids))[:3], clean_periods(periods), basis, doc_types)

    @server.tool()
    @readable_errors
    async def search_document(document_id: str, query: str) -> ToolOutput:
        """Search one known filing for a question."""
        return await filings.search_one(document_id, query)

    @server.tool()
    @readable_errors
    async def read_pages(document_id: str, start_page: int, end_page: int | None = None) -> ToolOutput:
        """Read up to 3 pages of a known filing, by PDF page number."""
        return await filings.read_pages(document_id, start_page, end_page or start_page)

    @server.tool()
    @readable_errors
    async def extract_financial_tables(document_id: str | None = None, company_ids: list[str] | None = None,
                                       periods: list[str] | None = None, basis: BasisArg = "consolidated") -> ToolOutput:
        """Read the balance sheet, profit and loss and every cash flow line from the official filing as checked figures, with calculations. Give company_ids and periods, or a document_id."""
        return await filings.extract_tables(document_id, company_ids, clean_periods(periods), basis)

    @server.tool()
    @readable_errors
    async def web_search(query: str, company_ids: list[str] | None = None) -> ToolOutput:
        """Search the web for recent developments. Returns titles, addresses and short extracts."""
        hits = await web.web_search(query, settings.tavily_api_key)
        company = company_ids[0] if company_ids and len(company_ids) == 1 else None
        return ToolOutput(passages=[Passage(document_id=None, page=None, company_id=company, **h) for h in hits])

    @server.tool()
    @readable_errors
    async def fetch_webpage(url: str, query: str = "") -> ToolOutput:
        """Read one web page as clean text with its publication date."""
        return ToolOutput(passages=web_passages(await web.fetch_webpage(url, cache), query))

    return server


_metrics = metrics  # `metrics` is also a tool argument name


def main() -> None:
    # stdout carries the protocol, so every log line goes to stderr.
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(sys.stderr))
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    logging.getLogger("bm25s").setLevel(logging.WARNING)
    settings = ToolSettings()
    _, db = connect(settings)
    build_server(settings, db).run("stdio")


if __name__ == "__main__":
    main()
