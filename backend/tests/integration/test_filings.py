"""Registry, filing tools and web tools through MCP, with downloads served from the cut test pages."""

from pathlib import Path

import httpx
import pytest
import respx
from pydantic import SecretStr

from finsight.tool_client import TOOL_GROUPS
from finsight_mcp.documents import discovery, registry
from finsight_mcp.documents.cache import Cache
from finsight_mcp.server import build_server
from finsight_mcp.web import search as web
from finsight_mcp.web.safe_fetch import Fetched, FetchError

PAGES = Path(__file__).resolve().parents[1] / "data" / "pages"
ALL = set().union(*TOOL_GROUPS.values())
TABLES = {"company_ids": ["infosys"], "periods": ["FY2022", "FY2023"]}


@pytest.fixture
def site(monkeypatch):
    """Serves the cut pages for the real addresses and counts downloads."""
    state = {"files": {"consol-fy23": "infosys_fy2023_cash_flow", "infosys-ar-23": "infosys_ar_fy2023_p77"}, "downloads": []}

    async def fetch(url, **_):
        if url.endswith(".html"):
            return Fetched(url, b'<a href="/r/infosys-ar-23.pdf">PDF</a>', "text/html", None)
        state["downloads"].append(url)
        for part, name in state["files"].items():
            if part in url:
                return Fetched(url, (PAGES / f"{name}.pdf").read_bytes(), "application/pdf", '"e"')
        raise FetchError("HTTP 404")
    monkeypatch.setattr(registry, "safe_fetch", fetch)
    monkeypatch.setattr(discovery, "safe_fetch", fetch)
    return state


@pytest.fixture
async def tools(db, settings, site, open_server):
    return await open_server(build_server(settings, db))


async def test_tables_become_facts_and_a_second_run_downloads_nothing(tools, site, db):
    first = await tools.call(ALL, "extract_financial_tables", TABLES)
    assert first["ok"], first
    fact = next(f for f in first["data"]["facts"] if f["metric"] == "operating_cash_flow" and f["period"] == "FY2023")
    assert (fact["value"], fact["currency"], fact["unit"], fact["basis"], fact["source"]) == \
        ("22467", "INR", "crore", "consolidated", "filing")
    assert fact["document_id"] == "infosys-statements-fy2023" and fact["url"].endswith(f"#page={fact['page']}")
    effects = {c["metric"]: c["value"] for c in first["data"]["calculations"] if c["period"] == "FY2023"}
    assert effects["change_receivables_effect"] == "861" and effects["change_other_liabilities_effect"] == "-2819"
    second = await tools.call(ALL, "extract_financial_tables", TABLES)
    assert (first["data"]["downloads"], second["data"]["downloads"], len(site["downloads"])) == (1, 0, 1)


async def test_research_filings_returns_cited_passages(tools):
    r = await tools.call(ALL, "research_filings", {"query": "why did operating cash flow decrease", **TABLES})
    top = r["data"]["passages"][0]
    assert top["document_id"] == "infosys-ar-fy2023" and "higher income tax payments" in " ".join(top["text"].split())
    assert any(d["decision"].startswith("Selected") for d in r["data"]["documents"])
    pages = await tools.call(ALL, "read_pages", {"document_id": "infosys-ar-fy2023", "start_page": 1})
    assert pages["ok"]
    assert not (await tools.call(ALL, "read_pages", {"document_id": "infosys-ar-fy2023", "start_page": 1, "end_page": 9}))["ok"]
    assert not (await tools.call(ALL, "search_document", {"document_id": "nope", "query": "x"}))["ok"]


async def test_discovery_downloads_nothing(tools, site):
    r = await tools.call(ALL, "discover_documents", TABLES)
    assert r["data"]["documents"] and site["downloads"] == []


async def test_failed_download_is_a_note(tools, site):
    site["files"].clear()
    r = await tools.call(ALL, "extract_financial_tables", TABLES)
    assert r["ok"] and r["data"]["facts"] == [] and "could not be read" in " ".join(r["data"]["notes"])


async def test_revised_filing_makes_a_new_version_and_marks_old_facts_stale(tools, site, db, settings):
    await tools.call(ALL, "extract_financial_tables", TABLES)
    for folder in ("pdf", "text"):
        for f in (settings.cache_dir / folder).iterdir():
            f.unlink()
    site["files"]["consol-fy23"] = "infosys_fy2023_profit_and_loss"
    await tools.call(ALL, "extract_financial_tables", TABLES)
    new = await db.documents.find_one({"_id": "infosys-statements-fy2023-v2"})
    assert new["supersedes"] == "infosys-statements-fy2023" and new["version"] == 2
    assert (await db.facts.find_one({"metric": "operating_cash_flow"}))["stale"] is True


async def test_same_file_under_two_addresses_is_read_once(tools, db, settings):
    await tools.call(ALL, "extract_financial_tables", TABLES)
    original = await db.documents.find_one({"_id": "infosys-statements-fy2023"})
    copy = {**original, "_id": "infosys-copy", "url": original["url"] + "?copy"}
    copy.pop("sha256")
    await db.documents.insert_one(copy)
    r = await tools.call(ALL, "search_document", {"document_id": "infosys-copy", "query": "cash flow"})
    assert r["ok"] and len(list((settings.cache_dir / "text").iterdir())) == 1


async def test_web_search_without_a_key_says_so(tools):
    r = await tools.call(ALL, "web_search", {"query": "Infosys news"})
    assert not r["ok"] and "TAVILY_API_KEY" in r["error"]


@respx.mock
async def test_web_search_and_page_reading(tmp_path, monkeypatch):
    respx.post(web.URL).mock(return_value=httpx.Response(200, json={"results": [
        {"title": "T", "url": "https://e.example/a", "content": "text", "published_date": "2026-01-01"}]}))
    assert (await web.web_search("q", SecretStr("fake")))[0]["url"] == "https://e.example/a"

    async def fetch(url, **_):
        body = "<html><body><article><h1>Big deal</h1>" + "<p>The company signed a large contract with a client.</p>" * 8
        return Fetched(url, (body + "</article></body></html>").encode(), "text/html", None)
    monkeypatch.setattr(web, "safe_fetch", fetch)
    page = await web.fetch_webpage("https://e.example/a", web.Cache(tmp_path))
    assert "large contract" in page["text"]


async def test_a_searched_report_that_fails_is_replaced_by_the_next_one(db, tmp_path, monkeypatch):
    """The first hit is another document; the second is the report. The result says a filing was read."""
    from finsight.config import ToolSettings
    from finsight_mcp.documents import registry
    from finsight_mcp.sources import filings
    from finsight_mcp.web.safe_fetch import Fetched
    base, searches = "https://www.titancompany.in/", []

    async def search(query, key, domains, limit):
        searches.append(query)
        assert domains == ["titancompany.in"]
        return [{"title": "", "url": base + n} for n in ("Annual-Report-2023-24.pdf", "Titan-Annual-Report-2023-24.pdf",
                                                         "subsidiaries/Annual-Report-2023-24.pdf")] + \
            [{"title": "", "url": "https://elsewhere.example/Titan-Annual-Report-2023-24.pdf"}]

    async def fetch(url, **_):
        return Fetched(url, url.encode(), "application/pdf", None)

    def extract(data):
        name = "Titan Company Limited" if b"Titan-" in data else "Somebody Else"
        text = f"{name} revenue grew because of jewellery demand in the year ended March 31, 2024. "
        return {"unreadable": [], "pages": [{"n": n, "printed": None, "section": None, "text": text, "rows": [text]} for n in range(1, 51)]}
    monkeypatch.setattr(filings, "web_search", search)
    monkeypatch.setattr(registry, "safe_fetch", fetch)
    monkeypatch.setattr(registry, "extract_pdf", extract)
    service = filings.Filings(db, ToolSettings(), Cache(tmp_path))
    out = await service.research("why did revenue grow", ["titan"], ["FY2024"], "consolidated", None)
    assert out.passages and out.passages[0].url.startswith(base + "Titan-Annual-Report-2023-24.pdf")
    again = await service.research("why did revenue grow", ["titan"], ["FY2024"], "consolidated", None)
    assert again.downloads == 0 and len(searches) == 1
