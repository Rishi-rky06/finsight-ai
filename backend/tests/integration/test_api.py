"""Each endpoint, over HTTP, with the scripted model."""

import asyncio
import json

import httpx
import pytest

from finsight.main import create_app
from finsight.schemas import ResearchRequest
from tests.integration.test_research import DEMO


@pytest.fixture
async def api(make_service, db):
    app = create_app(None)
    app.state.service = service = make_service()
    app.state.db, app.state.gateway, app.state.tools = db, service.deps.gateway, service.deps.tools
    worker = asyncio.create_task(service.work())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://test") as client:
        client.service = service
        yield client
    worker.cancel()


def parse(text):
    """SSE text -> [(event, id, data)]"""
    out = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "data" in fields:
            out.append((fields.get("event"), int(fields.get("id", 0)), json.loads(fields["data"])))
    return out


async def follow(api, sid, after=0):
    r = await api.get(f"/api/research/{sid}/events", headers={"Last-Event-ID": str(after)}, timeout=30)
    assert r.headers["content-type"].startswith("text/event-stream")
    return parse(r.text)


async def test_full_path(api):
    r = await api.post("/api/research", json={"question": DEMO})
    assert r.status_code == 201
    sid = r.json()["id"]
    events = await follow(api, sid)  # returns when the run ends
    assert events[-1][0] == "end" and events[-1][2] == {"status": "done"}
    assert [i for _, i, _ in events[:-1]] == list(range(1, len(events)))
    assert "replan" in [e["type"] for _, _, e in events[:-1]]
    chosen = [d for _, _, e in events[:-1] for d in e["data"].get("documents", [])]
    assert any(d["decision"].startswith("Selected") for d in chosen)

    session = (await api.get(f"/api/research/{sid}")).json()
    assert session["status"] == "done" and session["models"] == ["scripted:scripted-test-double"]
    for s in session["report"]["sources"]:
        e = await api.get(f"/api/research/{sid}/evidence/{s['ref']}")
        assert e.status_code == 200, e.text
    passage = next(s for s in session["report"]["sources"] if s["kind"] == "passage")
    e = (await api.get(f"/api/research/{sid}/evidence/{passage['ref']}")).json()
    assert e["passage"] and e["page"] and e["url"].endswith(f"#page={e['page']}") and e["checks"]
    assert [s["id"] for s in (await api.get("/api/research")).json()] == [sid]


async def test_reconnecting_loses_and_repeats_nothing(api):
    sid = (await api.post("/api/research", json={"question": DEMO})).json()["id"]
    whole = await follow(api, sid)
    for cut in (1, 7, len(whole) - 2, len(whole) - 1):
        assert await follow(api, sid, after=cut) == whole[cut:]


async def test_one_session_at_a_time(api, db):
    ids = [(await api.post("/api/research", json={"question": q})).json()["id"] for q in (DEMO, "Give an overview of TCS for FY2023")]
    await asyncio.gather(*(follow(api, i) for i in ids))
    span = [[e["ts"] async for e in db.events.find({"session_id": i, "type": "status"}).sort("seq", 1)] for i in ids]
    assert span[0][-1] <= span[1][0]


@pytest.mark.parametrize("method,path,body,status,code", [
    ("GET", "/api/research/000000000000", None, 404, "not_found"),
    ("GET", "/api/research/not-an-id", None, 422, "invalid_request"),
    ("GET", "/api/research/000000000000/evidence/F1", None, 404, "not_found"),
    ("POST", "/api/research/000000000000/resume", None, 404, "not_found"),
    ("POST", "/api/research", {"question": "hm"}, 422, "invalid_request"),
    ("POST", "/api/research", {"question": DEMO, "company_ids": ["acme"]}, 422, "invalid_request"),
    ("POST", "/api/research", {"question": DEMO, "periods": ["2023"]}, 422, "invalid_request"),
])
async def test_errors_have_one_shape(api, method, path, body, status, code):
    r = await api.request(method, path, json=body)
    assert r.status_code == status and set(r.json()) == {"code", "message", "retryable"} and r.json()["code"] == code


async def test_resume_and_cancel(api, db):
    sid = await api.service.create(ResearchRequest(question=DEMO))
    await api.service.pause_interrupted()  # as if the server had just restarted
    assert (await follow(api, sid))[-1][2] == {"status": "paused"}
    assert (await api.post(f"/api/research/{sid}/resume")).status_code == 202
    assert (await follow(api, sid))[-1][2] == {"status": "done"}
    r = await api.post(f"/api/research/{sid}/cancel")
    assert r.status_code == 409 and r.json()["code"] == "conflict"
    other = await api.service.create(ResearchRequest(question=DEMO))
    assert (await api.post(f"/api/research/{other}/cancel")).status_code == 202
    assert (await api.get(f"/api/research/{other}")).json()["status"] == "cancelled"
    assert (await api.post(f"/api/research/{other}/resume")).status_code == 409


async def test_options(api):
    body = (await api.get("/api/options")).json()
    assert [c["id"] for c in body["companies"]][:3] == ["infosys", "tcs", "wipro"] and len(body["periods"]) == 5
    assert len(body["companies"]) > 200


@pytest.mark.parametrize("question, says", [
    ("What was the revenue of Relience Industries?", "Did you mean Reliance Industries Limited?"),
    ("How did Tata Motors do in FY2025?", "Tata Motors can mean"),
    ("Compare TCS, Infosys, Wipro and Coforge", "at most 3 companies")])
async def test_a_question_without_clear_companies_is_refused_before_any_model_call(api, question, says):
    r = await api.post("/api/research", json={"question": question})
    assert r.status_code == 422 and says in r.json()["message"]
