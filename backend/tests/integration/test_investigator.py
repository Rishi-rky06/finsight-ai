"""Scans, cases, challenges, plans and watching, with cut filings, made-up provider figures and a scripted model."""

import re

import pytest

from finsight import promises, scan
from finsight.evidence import report
from finsight.evidence.explanations import AGAINST
from finsight.graph import nodes
from finsight.schemas import ResearchRequest
from finsight_mcp import companies
from finsight_mcp.sources import yahoo
from tests.fakes import ScriptedLLM


@pytest.fixture
def four_companies(monkeypatch):
    """A scan of four companies is enough here. Titan's stock and cash flow get worse in the made-up figures."""
    import pandas as pd
    known = {c: companies.load_companies()[c] for c in ("infosys", "titan", "itc", "hdfcbank")}
    monkeypatch.setattr(scan, "load_companies", lambda: known)
    monkeypatch.setattr(scan, "latest_period", lambda: "FY2023")

    def download(symbol):
        bad = symbol == "TITAN.NS"

        def frame(**rows):
            return pd.DataFrame({pd.Timestamp(f"{y}-03-31"): {k.replace("_", " "): v[i] for k, v in rows.items()}
                                 for i, y in enumerate((2021, 2022, 2023))})
        if symbol == "ITC.NS":
            raise RuntimeError("no answer")
        return {"currency": "INR",
                "income": frame(Total_Revenue=(1e12, 1.1e12, 1.2e12), Net_Income_Including_Noncontrolling_Interests=(1e11, 1.1e11, 1.3e11),
                                Pretax_Income=(1.3e11, 1.4e11, 1.7e11), Operating_Income=(1.2e11, 1.3e11, 1.5e11)),
                "cash": frame(Operating_Cash_Flow=(1.2e11, 1.3e11, 2e10 if bad else 1.5e11), Change_In_Inventory=(-1e9, -1e9, -1.1e11 if bad else -1e9),
                              Change_In_Receivables=(-1e9, -1e9, 1e9)),
                "balance": frame(Total_Assets=(9e11, 9e11, 9e11), Inventory=(1e11, 1.1e11, 2.2e11 if bad else 1.2e11))}
    monkeypatch.setattr(yahoo, "_download", download)


async def scanned(service, investigate=0):
    await service.start_scan(investigate)
    await service.scan_task
    return (await scan.last_scans(service.db))[0]


async def test_a_scan_ranks_companies_and_survives_one_that_fails(make_service, four_companies):
    service = make_service()
    done = await scanned(service)
    assert done["done"] == done["total"] == 4 and done["failed"] == ["itc"] and not service.llm.calls
    rows = scan.ranked(done, None, "FY2023")
    assert rows[0]["company"] == "titan"
    assert {"profit_up_cash_down", "weak_cash_conversion", "inventory_outgrows_revenue"} <= {f["rule"] for f in rows[0]["flags"]}


async def test_scan_and_investigate_opens_one_case_and_remembers_it(make_service, four_companies, db):
    service = make_service()
    done = await scanned(service, investigate=1)
    [sid] = done["cases"]
    assert await service.run(sid) == "done"
    session = await db.sessions.find_one({"_id": sid})
    report = session["report"]
    assert session["question"] == "Why did Titan Company's operating cash flow fall in FY2023 while its net profit grew?"
    assert service.llm.calls[0] == "AnalystOutput"  # the first plan costs no call
    assert session["budget"]["calls"] <= 8 and any(p["reason"] for p in session["plans"])
    tests = {t["name"]: t["verdict"] for t in report["tests"]}
    assert tests["More money was tied up in inventory"] == "Fits the figures"
    assert tests["Customers paid more slowly"] == "Ruled out by the figures"
    assert any("EXPLANATIONS ALREADY TESTED" in p for p in service.llm.prompts)
    # The same warning is not investigated twice, unless the user asks for it.
    warning = done["rows"]["titan"]["years"]["FY2023"]["flags"][0]
    assert await service.open_case("titan", "FY2023", warning["rule"]) == sid
    assert await service.open_case("titan", "FY2023", warning["rule"], again=True) != sid
    assert (await service.ask(ResearchRequest(question="Investigate Titan and tell me what looks odd")))[0].startswith("/run/")


async def test_no_case_is_opened_without_enough_quota(make_service, four_companies):
    service = make_service()
    service.deps.gateway.quota = lambda: {"scripted": {"requests_left": 7}}
    assert (await scanned(service, investigate=3))["cases"] == []


async def test_only_one_scan_at_a_time(make_service, four_companies):
    service = make_service()
    await service.start_scan()
    with pytest.raises(ValueError, match="already running"):
        await service.start_scan()
    await service.scan_task


async def test_watching_costs_nothing_and_leads_to_a_weekly_scan(make_service, four_companies, db):
    service = make_service()
    await service.scan_if_due()
    assert service.scan_task is None  # nobody is watched
    assert (await service.ask(ResearchRequest(question="Watch Titan and ITC")))[0] == "/warnings?watched=1"
    await service.scan_if_due()
    await service.scan_task
    first = service.scan_task
    await service.scan_if_due()
    assert service.scan_task is first  # the last scan is recent
    await service.ask(ResearchRequest(question="Stop watching Titan"))
    assert [w["_id"] async for w in db.watched.find()] == ["itc"] and not service.llm.calls


async def test_an_opinion_is_tested_against_the_figures_and_the_filing(make_service, db):
    service = make_service()
    goto, sid = await service.ask(ResearchRequest(question="I think Infosys got stronger in FY2023. Prove me wrong"))
    assert goto == f"/run/{sid}" and await service.run(sid) == "done"
    session = await db.sessions.find_one({"_id": sid})
    verdicts = {t["name"]: t["verdict"] for t in session["report"]["tests"]}
    assert verdicts["Operating cash flow fell"] == "Goes against your view" and verdicts["Revenue rose"] == "Supports your view"
    assert len(session["plans"]) > 1  # it went on to read the filing
    assert "Evidence for your view" in {s["title"] for s in session["report"]["sections"]}


async def test_plans_need_quotes_that_are_really_in_the_reports(make_service, db, monkeypatch):
    monkeypatch.setattr(promises, "latest_period", lambda: "FY2025")
    service = make_service()

    def passages(period, text):
        return {"ok": True, "data": {"passages": [
            {"document_id": f"infosys-ar-{period.lower()}", "title": f"Report {period}", "url": "https://www.infosys.com/x.pdf", "page": n, "printed_page": None,
             "section": None, "text": f"{text} number {n} of the {period} annual report for shareholders", "score": 1.0, "company_id": "infosys",
             "period": period, "published_at": None} for n in (1, 2)]}}

    async def call(allowed, name, args):
        if name != "research_filings":
            return {"ok": False, "error": "not needed here"}
        return passages(args["periods"][0], "We plan to open a new campus and hire people, item")
    monkeypatch.setattr(service.deps.tools, "call", call)
    _, sid = await service.ask(ResearchRequest(question="What did Infosys plan in FY2023, and did it happen?"))
    assert await service.run(sid) == "done"
    session = await db.sessions.find_one({"_id": sid})
    rows = session["report"]["promises"]
    assert [r["outcome"] for r in rows] == ["Partly done", promises.NOT_FOUND]
    assert rows[0]["outcome_quote"] and rows[1]["outcome_quote"] is None and "dropped" in rows[1]["reason"]
    assert "moon" not in str(rows) and session["budget"]["calls"] == 2
    assert any("left out" in x for x in session["report"]["limitations"])


async def test_a_challenge_puts_each_side_in_its_own_section(make_service, db):
    class TwoSided(ScriptedLLM):
        def ChallengeDraft(self, text):
            claims = re.findall(r"^- \[[^\]]+\] (.*?) \(evidence:", text, re.M)
            return {"summary": claims[0], "evidence_against": claims[0], "evidence_for": claims[1], "risks": ""}
    service = make_service(TwoSided())
    _, sid = await service.ask(ResearchRequest(question="I think Infosys got stronger in FY2023. Prove me wrong"))
    assert await service.run(sid) == "done" and "ReportDraft" not in service.llm.calls
    sections = {s["title"]: s["text"] for s in (await db.sessions.find_one({"_id": sid}))["report"]["sections"]}
    assert list(sections)[:3] == ["Summary", "Evidence against your view", "Evidence for your view"]
    assert sections["Evidence against your view"] == sections["Summary"] != sections["Evidence for your view"]


def test_an_empty_side_against_is_said_openly():
    def titles(tests):
        r = report.build("q", {"summary": "", "what_changed_and_why": "", "counter_arguments": "", "risks": ""}, [], {}, [], [], [], "", [], tests, True)
        return {s["title"]: s["text"] for s in r["sections"]}
    assert titles([])["Evidence against your view"] == report.NOTHING_AGAINST
    assert "Evidence against your view" not in titles([{"name": "Debt rose", "verdict": AGAINST, "text": "It rose."}])


def test_a_missing_filing_is_mentioned_even_when_provider_figures_exist():
    have = {"F1": {"kind": "fact", "company_id": "titan", "period": "FY2025"}}
    filing, figures = "No filing found for Titan Company Limited covering FY2025", "No yahoo figures found for Titan Company Limited FY2025"
    assert nodes._still_true([filing, figures], have) == [filing]


def test_plans_are_looked_for_in_passages_about_the_future():
    texts = {"P1": "RSUs vest on achievement of certain performance targets.", "P2": "The plant will be completed by 2030 and we aim to add another.",
             "P3": "Return on equity 34.0 30.2", "P4": "We plan to open a campus."}
    assert promises._looking_ahead(list(texts), {k: {"passage": v} for k, v in texts.items()}) == ["P2", "P4"]


def test_a_quote_may_be_split_at_a_line_end_but_not_changed():
    page = "We will open a new plant in the environ-\nment park by 2030, subject to approval."
    assert promises.is_quoted("open a new plant in the environment park", page)
    assert not promises.is_quoted("open a new plant in the business park", page)
    assert not promises.is_quoted("new plant by 2030, subject to approval", page)


def test_a_quote_joined_across_columns_is_cut_to_what_is_printed():
    page = "In this decade we aim to double the output Our offices are open of both plants by 2030."
    assert promises.cut_to_page("In this decade we aim to double the output of both plants by 2030.", page) == "In this decade we aim to double the output …"
    assert promises.cut_to_page("we aim to double the output", page) == "we aim to double the output"
    assert promises.cut_to_page("We plan to sell both plants by 2030", page) is None


async def test_the_api_lists_warnings_and_company_pages(make_service, four_companies):
    import httpx
    from fastapi import FastAPI

    from finsight.api import warnings
    service = make_service()
    app = FastAPI()
    app.include_router(warnings.router)
    app.state.service = service
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
        assert (await api.get("/api/warnings")).json()["scan"] is None
        assert (await api.post("/api/scans", json={})).json()["goto"] == "/warnings"
        assert (await api.get("/api/warnings")).json()["scan"]["total"] == 4
        await service.scan_task
        body = (await api.get("/api/warnings", params={"rule": "inventory_outgrows_revenue"})).json()
        assert [r["company"] for r in body["rows"]] == ["titan"] and body["period"] == "FY2023" and body["matching"] == 1
        assert (await api.get("/api/warnings", params={"industry": "Banks"})).json()["rows"] == []
        assert (await api.get("/api/warnings", params={"period": "FY2010"})).status_code == 422
        rule = body["rows"][0]["flags"][0]["rule"]
        case = await api.post("/api/cases", json={"company_id": "titan", "period": "FY2023", "rule": rule})
        assert case.status_code == 201
        assert (await api.post("/api/cases", json={"company_id": "titan", "period": "FY2023", "rule": "nothing"})).status_code == 422
        assert (await api.put("/api/watched/titan")).status_code == 204
        page = (await api.get("/api/companies/titan")).json()
        assert page["watched"] and page["years"][0]["flags"][0]["case_id"] == case.json()["id"] == page["sessions"][0]["id"]
        assert (await api.get("/api/warnings", params={"watched": True})).json()["rows"][0]["company"] == "titan"
        assert (await api.get("/api/companies/nobody")).status_code == 404
