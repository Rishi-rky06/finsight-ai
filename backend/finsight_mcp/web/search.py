"""Web search through Tavily, and clean text from a page."""

import hashlib
from typing import Any

import httpx
import trafilatura
from pydantic import SecretStr

from finsight_mcp.documents.cache import Cache
from finsight_mcp.web.safe_fetch import FetchError, safe_fetch

URL = "https://api.tavily.com/search"


async def web_search(query: str, key: SecretStr | None, domains: list[str] | None = None, limit: int = 5) -> list[dict[str, Any]]:
    if key is None:
        raise FetchError("Web search is off: TAVILY_API_KEY is not set")
    body = {"query": query[:400], "max_results": limit, "search_depth": "basic", "include_domains": domains or []}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(URL, json=body, headers={"Authorization": f"Bearer {key.get_secret_value()}"})
    except httpx.HTTPError as e:
        raise FetchError(f"Web search failed: {type(e).__name__}") from e
    if r.status_code != 200:
        raise FetchError(f"Web search failed: HTTP {r.status_code}")
    return [{"title": x["title"], "url": x["url"], "text": x.get("content", "")[:1000],
             "published_at": x.get("published_date")} for x in r.json()["results"]]


async def fetch_webpage(url: str, cache: Cache) -> dict[str, Any]:
    key = "page-" + hashlib.sha256(url.encode()).hexdigest()
    saved = cache.get_json("web", key)
    if saved:
        return saved
    page = await safe_fetch(url, max_bytes=5 * 1024 * 1024, seconds=12)
    if "html" not in page.content_type:
        raise FetchError(f"Not a web page ({page.content_type or 'unknown type'}); use the filing tools for PDFs")
    found: Any = trafilatura.bare_extraction(page.content.decode("utf-8", "replace"), url=page.url, with_metadata=True)
    data = found.as_dict() if found else {}
    if not data.get("text"):
        raise FetchError("No readable text on that page")
    result = {"title": data.get("title") or page.url, "url": page.url, "text": data["text"], "published_at": data.get("date")}
    cache.put_json("web", key, result)
    return result
