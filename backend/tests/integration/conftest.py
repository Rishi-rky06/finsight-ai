"""A whole research service on real cut filings, cut EDGAR data and a scripted model."""

import json
from pathlib import Path

import pymupdf
import pytest

from finsight.graph.nodes import Deps
from finsight.llm.gateway import Gateway
from finsight.service import ResearchService, checkpoints
from finsight_mcp.documents import discovery, registry
from finsight_mcp.documents.cache import Cache
from finsight_mcp.server import build_server
from finsight_mcp.sources import yahoo
from finsight_mcp.web.safe_fetch import Fetched, FetchError
from tests.fakes import ScriptedLLM, scripted_yahoo

DATA = Path(__file__).resolve().parents[1] / "data"


def merged(*names):
    out = pymupdf.open()
    for n in names:
        out.insert_pdf(pymupdf.open(DATA / "pages" / f"{n}.pdf"))
    return out.tobytes()


@pytest.fixture
def filings_site(monkeypatch):
    """Real pages at the real addresses: the statement PDF has three statements, the report two pages."""
    state = {"downloads": [], "broken": False,
             "consol-fy23": merged("infosys_fy2023_balance_sheet", "infosys_fy2023_profit_and_loss", "infosys_fy2023_cash_flow"),
             "infosys-ar-23": merged("infosys_ar_fy2023_p73", "infosys_ar_fy2023_p77")}

    async def fetch(url, **_):
        if state["broken"]:
            raise FetchError("HTTP 503 from www.infosys.com")
        if url.endswith(".html"):
            return Fetched(url, b'<a href="/r/infosys-ar-23.pdf">PDF</a>', "text/html", None)
        state["downloads"].append(url)
        for part in ("consol-fy23", "infosys-ar-23"):
            if part in url:
                return Fetched(url, state[part], "application/pdf", None)
        raise FetchError("HTTP 404")
    monkeypatch.setattr(registry, "safe_fetch", fetch)
    monkeypatch.setattr(discovery, "safe_fetch", fetch)
    monkeypatch.setattr(yahoo, "_download", scripted_yahoo)
    return state


@pytest.fixture
async def make_service(db, settings, filings_site, open_server):
    cache = Cache(settings.cache_dir)
    for company, cik in (("infosys", "0001067491"), ("wipro", "0001123799")):
        cache.put_json("web", f"edgar-{cik}", json.loads((DATA / f"edgar_{company}.json").read_text()))
    tools = await open_server(build_server(settings, db))

    async def no_sleep(_):
        return None
    async with checkpoints(settings) as saver:
        def make(llm=None):
            llm = llm or ScriptedLLM()
            service = ResearchService(Deps(db, Gateway(db, [llm], sleep=no_sleep), tools, cache), saver)
            service.llm = llm
            return service
        yield make
