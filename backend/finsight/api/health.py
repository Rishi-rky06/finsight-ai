from fastapi import APIRouter, Request
from pymongo.errors import PyMongoError

router = APIRouter()


@router.get("/api/health")
async def health(request: Request) -> dict:
    state = request.app.state
    try:
        await state.db.command("ping")
        database = "ok"
    except PyMongoError:
        database = "unavailable"
    tools = getattr(state, "tools", None)
    return {"status": "ok" if database == "ok" else "degraded", "database": database,
            "mcp_server": f"{len(tools.schemas)} tools" if tools else "not started",
            "quota": state.gateway.quota()}
