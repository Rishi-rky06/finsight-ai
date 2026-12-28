import httpx

from finsight.llm.gateway import build_gateway
from finsight.main import app


async def test_health_reports_database_and_quota(db, settings):
    app.state.db, app.state.gateway = db, build_gateway(db, settings.model_copy(update={"groq_api_key": _key()}))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as c:
        body = (await c.get("/api/health")).json()
    assert body["database"] == "ok"
    assert body["quota"]["groq:openai/gpt-oss-120b"]["requests_left"] == 100


def _key():
    from pydantic import SecretStr
    return SecretStr("fake")
