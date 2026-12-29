"""Full runs through the graph, the MCP tools and MongoDB, with a scripted model."""

import json
import re

import pytest

from finsight.llm.provider import LLMError
from finsight.schemas import ResearchRequest
from tests.fakes import ScriptedLLM

DEMO = "Why did Infosys's operating cash flow fall in FY2023 while revenue grew?"


async def run(service, question=DEMO, **kw):
    sid = await service.create(ResearchRequest(question=question, **kw))
    status = await service.run(sid)
    return sid, status, await service.db.sessions.find_one({"_id": sid})


async def events(db, sid, type_):
    return [e async for e in db.events.find({"session_id": sid, "type": type_}).sort("seq", 1)]


def body(report):
    return " ".join(s["text"] for s in report["sections"])


async def test_demo_question_replans_to_the_filing_and_cites_it(make_service, db):
    service = make_service()
    sid, status, session = await run(service)
    assert status == "done", session["error"]
    assert service.llm.calls == ["ResearchPlan", "AnalystOutput", "ResearchPlan", "AnalystOutput", "CriticOutput", "ReportDraft"]
    (replan,) = await events(db, sid, "replan")
    assert "Revenue grew while operating cash flow fell" in replan["data"]["anomalies"]
    report = session["report"]
    assert "₹23,885 crore" in body(report) and "₹22,467 crore" in body(report)
    for s in report["sources"]:
        assert s["url"] or s["kind"] == "calculation" and s["inputs"]
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", body(report))}
    assert cited and cited <= {s["n"] for s in report["sources"]}
    drivers = next(t for t in report["tables"] if t["title"].startswith("What moved"))
    assert drivers["rows"][0]["name"] == "Other liabilities and provisions"
    assert {c["kind"] for c in report["charts"]} == {"trend", "drivers"}


async def test_overview_uses_3_calls_and_no_replan(make_service, db):
    service = make_service()
    sid, status, session = await run(service, "Give an overview of TCS for FY2023")
    assert status == "done" and session["budget"]["calls"] == 3
    assert await events(db, sid, "replan") == []
    assert any("Yahoo" in x for x in session["report"]["limitations"])
    assert {c["label"] for c in session["report"]["claims"]} == {"Provider data, not confirmed in a filing"}


async def test_comparison_keeps_companies_apart(make_service):
    _, status, session = await run(make_service(), "Compare TCS, Infosys and Wipro in FY2023")
    assert status == "done" and session["plan"]["intent"] == "compare"
    rows = session["report"]["tables"][0]["rows"]
    assert {r["company"] for r in rows} == {"infosys", "tcs", "wipro"}
    assert not any("US$" in c["text"] for r in rows for c in r["cells"] if c)  # Infosys files in dollars with the SEC


async def test_one_company_is_shown_in_rupees_too(make_service, db):
    """The SEC has Infosys in dollars only. Its own statements have rupees."""
    sid, status, session = await run(make_service(), "Give an overview of Infosys for FY2023")
    assert status == "done" and session["budget"]["calls"] == 3
    cells = [c["text"] for r in session["report"]["tables"][0]["rows"] for c in r["cells"] if c]
    assert any("₹" in c for c in cells) and not any("US$" in c for c in cells)


async def test_missing_year_in_a_comparison_leads_to_the_filing(make_service, db, monkeypatch):
    """Yahoo keeps only a few years. A missing one must be looked up, not left out in silence."""
    from finsight_mcp.sources import yahoo
    from tests.fakes import scripted_yahoo

    def one_year(symbol):
        return {k: v if isinstance(v, str) else v.iloc[:, 1:] for k, v in scripted_yahoo(symbol).items()}
    monkeypatch.setattr(yahoo, "_download", one_year)
    sid, status, session = await run(make_service(), "Compare TCS and Infosys in FY2023")
    assert status == "done" and session["budget"]["calls"] == 3 and await events(db, sid, "replan") == []
    looked = [e for e in await events(db, sid, "tool_start") if e["data"]["tool"] == "extract_financial_tables"]
    assert len(looked) == 1 and "tcs" in looked[0]["data"]["args"]["company_ids"]
    assert any("Tata Consultancy Services Limited FY2022" in u for u in session["report"]["unresolved"])  # no TCS filing on the test site


@pytest.mark.parametrize("critic", ["contradicts", "insufficient", "supports"])
async def test_a_stubborn_model_still_stops_within_8_calls(make_service, critic):
    service = make_service(ScriptedLLM(always_gap=True, critic=critic))
    _, status, session = await run(service)
    assert status == "done" and session["budget"]["calls"] <= 8 and len(service.llm.calls) <= 8
    assert session["report"]["stop_reason"]


async def test_quick_depth_uses_3_calls(make_service):
    _, status, session = await run(make_service(), depth="quick")
    assert status == "done" and session["budget"]["calls"] <= 3


async def test_resume_after_a_kill_does_not_repeat_the_planner(make_service, db):
    class Killed(BaseException):
        pass
    service = make_service(ScriptedLLM(overrides={"AnalystOutput": [Killed()]}))
    sid = await service.create(ResearchRequest(question=DEMO))
    with pytest.raises(Killed):
        await service.run(sid)
    assert (await db.sessions.find_one({"_id": sid}))["status"] == "running"

    restarted = make_service()  # a new process: new graph object, same database
    await restarted.pause_interrupted()
    assert (await db.sessions.find_one({"_id": sid}))["status"] == "paused"
    assert await restarted.run(sid) == "done"
    assert restarted.llm.calls[0] == "AnalystOutput"
    assert len(await events(db, sid, "plan")) == 1


async def test_a_failed_tool_is_shown_to_the_planner(make_service, filings_site):
    filings_site["broken"] = True
    service = make_service()
    _, status, session = await run(service)
    assert status == "done"
    assert any("503" in x for x in session["report"]["limitations"])
    assert session["report"]["unresolved"]


async def test_default_plan_when_planning_fails_twice(make_service, db):
    service = make_service(ScriptedLLM(overrides={"ResearchPlan": ["nonsense", "still nonsense"]}))
    sid, status, session = await run(service)
    assert status == "done" and session["budget"]["calls"] <= 8
    assert session["plans"][0]["intent"] == "investigate" and await events(db, sid, "plan_default")


async def test_unknown_tools_in_a_plan_are_dropped(make_service):
    plan = ScriptedLLM().ResearchPlan("Years: FY2022, FY2023. Question: " + DEMO)
    plan["steps"].append({**plan["steps"][0], "id": "x", "tool": "delete_everything"})
    service = make_service(ScriptedLLM(overrides={"ResearchPlan": [json.dumps(plan)]}))
    _, status, session = await run(service)
    assert status == "done" and "delete_everything" not in str(session["plans"])


async def test_no_provider_pauses_with_a_partial_report_and_resumes(make_service, db):
    service = make_service(ScriptedLLM(overrides={"CriticOutput": [LLMError("quota")]}))
    sid, status, session = await run(service)
    assert status == "paused" and session["report"]["partial"] and session["report"]["written_by"] == "code"
    assert "₹22,467 crore" in body(session["report"])
    await db.sessions.update_one({"_id": sid}, {"$set": {"status": "queued"}})
    before = len(service.llm.calls)
    assert await service.run(sid) == "done"
    assert service.llm.calls[before:] == ["CriticOutput", "ReportDraft"]


async def test_cancel_stops_before_the_next_step(make_service, db):
    service = make_service()
    sid = await service.create(ResearchRequest(question=DEMO))
    await db.sessions.update_one({"_id": sid}, {"$set": {"cancel_requested": True}})
    assert await service.run(sid) == "cancelled" and service.llm.calls == []


async def test_second_run_downloads_nothing(make_service, filings_site):
    service = make_service()
    await run(service)
    first = len(filings_site["downloads"])
    await run(service)
    assert first == 2 and len(filings_site["downloads"]) == first


async def test_every_prompt_fits_the_limit(make_service):
    service = make_service(ScriptedLLM(always_gap=True))
    await run(service)
    await run(service, "Compare TCS, Infosys and Wipro in FY2023")
    from finsight.agents import profiles as p
    from finsight.llm.gateway import MAX_INPUT_TOKENS, estimate_tokens
    longest = max(estimate_tokens(p.system_prompt(x)) for x in (p.PLANNER, p.ANALYST, p.CRITIC, p.WRITER, p.CHALLENGE_WRITER))
    assert longest + max(map(estimate_tokens, service.llm.prompts)) <= MAX_INPUT_TOKENS + longest
    assert max(map(estimate_tokens, service.llm.prompts)) <= MAX_INPUT_TOKENS


async def test_a_year_without_results_is_unresolved(make_service):
    _, status, session = await run(make_service(), "What was Infosys's operating cash flow in FY2035?")
    assert status == "done" and session["report"]["unresolved"]
    assert session["report"]["claims"] == [] and session["report"]["tables"] == []


async def test_an_overview_question_the_evidence_cannot_answer_is_unresolved(make_service, db):
    answer = {"possible_explanations": [], "findings": [], "gaps": [
        {"key": "crypto", "question": "How much came from cryptocurrency trading?", "why_it_matters": "It is the question",
         "suggested_source": "filing", "critical": True}]}
    service = make_service(ScriptedLLM(overrides={"AnalystOutput": [json.dumps(answer)]}))
    sid, status, session = await run(service, "How much did Wipro earn from cryptocurrency trading in FY2023?")
    assert status == "done" and session["report"]["unresolved"] == ["How much came from cryptocurrency trading?"]
    assert await events(db, sid, "replan") == [] and "does not answer" in session["report"]["stop_reason"]


async def test_run_continues_on_the_fallback_provider(make_service, db):
    """The first provider refuses every call, as if it were blocked."""
    class Blocked(ScriptedLLM):
        name = "scripted-blocked"

        async def complete(self, messages, schema, max_output_tokens):
            raise LLMError("blocked")
    service = make_service()
    gateway = service.deps.gateway
    service.deps.gateway = type(gateway)(db, [Blocked(), service.llm], sleep=gateway.sleep)
    sid, status, session = await run(service)
    assert status == "done" and session["budget"]["calls"] <= 8 and session["report"]["written_by"] == "model"
    assert await events(db, sid, "llm_fallback")
