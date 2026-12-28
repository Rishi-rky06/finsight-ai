"""FastAPI application. Start with: uv run uvicorn finsight.main:app"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from finsight.api import health
from finsight.config import get_settings
from finsight.db import connect, create_indexes
from finsight.llm.gateway import build_gateway
from finsight.tool_client import open_tools, server_parameters


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.require_llm()
    client, db = connect(settings)
    await create_indexes(db)
    app.state.db = db
    app.state.gateway = build_gateway(db, settings)
    await app.state.gateway.load_today()
    async with open_tools(server_parameters(settings)) as tools:
        app.state.tools = tools
        yield
    await client.close()


app = FastAPI(title="FinSight AI", lifespan=lifespan)
app.include_router(health.router)
