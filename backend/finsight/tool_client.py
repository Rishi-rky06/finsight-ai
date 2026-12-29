"""MCP client: discover tools, call only allowed ones, and return errors as data."""

import asyncio
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client, StdioServerParameters

from finsight.config import BACKEND, ToolSettings

TOOL_GROUPS: dict[str, set[str]] = {
    "setup": {"resolve_company"},
    "financials": {"get_financial_statements", "calculate_metrics", "detect_anomalies"},
    "filings": {"discover_documents", "research_filings", "search_document", "read_pages", "extract_financial_tables"},
    "web": {"web_search", "fetch_webpage"},
}
SLOW_TOOLS = TOOL_GROUPS["filings"]
FAST_TIMEOUT, SLOW_TIMEOUT = 15.0, 240.0  # some company sites need minutes to send a report
_SYSTEM_ENV = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")


def server_parameters(settings: ToolSettings) -> StdioServerParameters:
    """The child process gets a hand-picked environment, so it never sees an LLM key."""
    env = {k: os.environ[k] for k in _SYSTEM_ENV if k in os.environ}
    env |= {"MONGO_URL": settings.mongo_url, "MONGO_DB": settings.mongo_db, "SEC_USER_AGENT": settings.sec_user_agent,
            "CACHE_DIR": str(settings.cache_dir), "CACHE_MAX_BYTES": str(settings.cache_max_bytes),
            "PYTHONIOENCODING": "utf-8"}
    if settings.tavily_api_key:
        env["TAVILY_API_KEY"] = settings.tavily_api_key.get_secret_value()
    return StdioServerParameters(command=sys.executable, args=["-m", "finsight_mcp.server"], env=env, cwd=str(BACKEND))


class ToolClient:
    def __init__(self, client: Client):
        self.client = client
        self.schemas: dict[str, dict] = {}
        self.descriptions: dict[str, str] = {}

    async def discover(self) -> None:
        for tool in (await self.client.list_tools()).tools:
            self.schemas[tool.name] = tool.input_schema
            self.descriptions[tool.name] = tool.description or ""

    def allowed(self, groups: set[str]) -> set[str]:
        """Tools the server really offers in these groups."""
        return {name for g in groups for name in TOOL_GROUPS[g]} & set(self.schemas)

    async def call(self, allowed: set[str], name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name not in allowed:
            return {"ok": False, "error": f"Tool not allowed: {name}"}
        known = self.schemas[name].get("properties", {})
        args = {k: v for k, v in args.items() if k in known}  # the flat ToolArgs may fill unrelated fields
        lacking = [k for k in self.schemas[name].get("required", []) if k not in args]
        if lacking:
            return {"ok": False, "error": f"{name} needs {', '.join(lacking)}"}
        timeout = SLOW_TIMEOUT if name in SLOW_TOOLS else FAST_TIMEOUT
        error = ""
        for _ in range(2):  # one automatic retry
            try:
                async with asyncio.timeout(timeout):
                    result = await self.client.call_tool(name, args)
            except TimeoutError:
                error = f"{name} took longer than {timeout:.0f} s"
                continue
            except Exception as e:  # a broken connection must not end the session
                error = f"{name}: {type(e).__name__}: {e}"
                continue
            if not result.is_error:
                return {"ok": True, "data": result.structured_content}
            error = getattr(result.content[0], "text", "tool error") if result.content else "tool error"
        return {"ok": False, "error": error[:400]}


@asynccontextmanager
async def open_tools(server: Any) -> AsyncIterator[ToolClient]:
    """`server` is StdioServerParameters in the app, or the server object itself in tests."""
    async with Client(server) as client:
        tools = ToolClient(client)
        await tools.discover()
        yield tools
