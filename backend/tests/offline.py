"""Real cut filing pages and cut EDGAR data served at their real addresses, so nothing touches the network."""

import json
from pathlib import Path

import pymupdf

from finsight_mcp.documents import discovery, registry
from finsight_mcp.documents.cache import Cache
from finsight_mcp.sources import yahoo
from finsight_mcp.web.safe_fetch import Fetched, FetchError
from tests.fakes import scripted_yahoo

DATA = Path(__file__).resolve().parent / "data"


def merged(*names):
    out = pymupdf.open()
    for n in names:
        out.insert_pdf(pymupdf.open(DATA / "pages" / f"{n}.pdf"))
    return out.tobytes()


def install(replace):
    """Patch downloads. `replace(module, name, value)` is monkeypatch.setattr in tests. Returns the switchboard."""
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
    replace(registry, "safe_fetch", fetch)
    replace(discovery, "safe_fetch", fetch)
    replace(yahoo, "_download", scripted_yahoo)
    return state


def fill_edgar(cache: Cache) -> None:
    for company, cik in (("infosys", "0001067491"), ("wipro", "0001123799")):
        cache.put_json("web", f"edgar-{cik}", json.loads((DATA / f"edgar_{company}.json").read_text()))
