"""Every tool through a real MCP round trip. EDGAR data is a cut of the real file; Yahoo is stubbed."""

import json
from pathlib import Path

import pandas as pd
import pytest

from finsight.config import Settings
from finsight.tool_client import TOOL_GROUPS, open_tools, server_parameters
from finsight_mcp.documents.cache import Cache
from finsight_mcp.server import build_server
from finsight_mcp.sources import yahoo

DATA = Path(__file__).resolve().parents[1] / "data"
ALL = set().union(*TOOL_GROUPS.values())


@pytest.fixture
async def tools(db, settings, monkeypatch, open_server):
    cache = Cache(settings.cache_dir)
    for company, cik in (("infosys", "0001067491"), ("wipro", "0001123799")):
        cache.put_json("web", f"edgar-{cik}", json.loads((DATA / f"edgar_{company}.json").read_text()))
    monkeypatch.setattr(yahoo, "_download", stub_yahoo)
    return await open_server(build_server(settings, db))


def stub_yahoo(symbol):
    """Made-up round numbers, only to test the mapping."""
    def frame(**rows):
        return pd.DataFrame({pd.Timestamp("2023-03-31"): {k.replace("_", " "): v[1] for k, v in rows.items()},
                             pd.Timestamp("2022-03-31"): {k.replace("_", " "): v[0] for k, v in rows.items()}})
    return {"currency": "INR", "income": frame(Total_Revenue=(1e10, 2e10)),
            "cash": frame(Operating_Cash_Flow=(3e9, 4e9)), "balance": frame(Total_Assets=(9e10, float("nan")))}


async def test_demo_anomaly_in_dollars(tools):
    r = await tools.call(ALL, "detect_anomalies", {"company_ids": ["infosys"], "periods": ["FY2023"]})
    assert r["ok"], r
    assert "revenue_up_cash_down" in {a["rule"] for a in r["data"]["anomalies"]}
    calc = next(c for c in r["data"]["calculations"] if c["metric"] == "operating_cash_flow_growth")
    assert (calc["value"], calc["currency"]) == ("-14.7", "USD")


async def test_statements_keep_currency_and_unit(tools):
    r = await tools.call(ALL, "get_financial_statements", {"company_ids": ["infosys", "wipro"], "periods": ["FY2023"]})
    got = {(f["company_id"], f["currency"], f["unit"]): f["value"] for f in r["data"]["facts"]
           if f["metric"] == "operating_cash_flow" and f["period"] == "FY2023"}
    assert got == {("infosys", "USD", "million"): "2853", ("wipro", "INR", "crore"): "13060.1"}


async def test_yahoo_is_used_only_where_edgar_has_nothing(tools, db):
    r = await tools.call(ALL, "calculate_metrics", {"company_ids": ["tcs"], "periods": ["FY2023"]})
    assert next(c for c in r["data"]["calculations"] if c["metric"] == "revenue_growth")["value"] == "100.0"
    assert {f["source"] for f in r["data"]["facts"]} == {"yahoo"}
    assert {f["basis"] for f in r["data"]["facts"]} == {"unknown"}
    assert not any(f["metric"] == "total_assets" and f["period"] == "FY2023" for f in r["data"]["facts"])


async def test_facts_are_stored_once(tools, db):
    for _ in range(2):
        await tools.call(ALL, "get_financial_statements", {"company_ids": ["wipro"], "periods": ["FY2023"]})
    count = await db.facts.count_documents({"metric": "revenue", "period": "FY2023"})
    assert count == 1


async def test_resolve_company(tools):
    r = await tools.call(ALL, "resolve_company", {"query": "infy"})
    assert r["data"]["id"] == "infosys"
    r = await tools.call(ALL, "resolve_company", {"query": "Acme"})
    assert not r["ok"] and "not covered" in r["error"]


async def test_errors_are_data(tools):
    blocked = await tools.call({"resolve_company"}, "calculate_metrics", {"company_ids": ["tcs"]})
    assert blocked == {"ok": False, "error": "Tool not allowed: calculate_metrics"}
    assert "needs company_ids" in (await tools.call(ALL, "calculate_metrics", {}))["error"]
    bad = await tools.call(ALL, "calculate_metrics", {"company_ids": ["tcs"], "periods": ["2023"]})
    assert not bad["ok"] and "FY2023" in bad["error"]
    wrong_type = await tools.call(ALL, "calculate_metrics", {"company_ids": 7})
    assert not wrong_type["ok"]


async def test_real_stdio_server_gets_no_llm_keys(settings, db):
    s = Settings(**{**settings.model_dump(), "gemini_api_key": "secret-g"}, _env_file=None)
    params = server_parameters(s)
    assert "secret-g" not in str(params.env)
    async with open_tools(params) as t:
        assert {"get_financial_statements", "calculate_metrics", "detect_anomalies", "resolve_company"} <= set(t.schemas)
        assert (await t.call(ALL, "resolve_company", {"query": "TCS"}))["ok"]
