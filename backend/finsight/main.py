"""FastAPI application. Start with: uv run uvicorn finsight.main:app"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException

from finsight.api import health, research, warnings
from finsight.config import ToolSettings, get_settings
from finsight.db import connect, create_indexes
from finsight.graph.nodes import Deps
from finsight.llm.gateway import Gateway, build_gateway
from finsight.service import ResearchService, checkpoints
from finsight.tool_client import open_tools, server_parameters
from finsight_mcp.documents.cache import Cache

CODES = {404: "not_found", 409: "conflict", 422: "invalid_request"}


@asynccontextmanager
async def running(app: FastAPI, settings: ToolSettings, db: Any, gateway: Gateway, tool_server: Any) -> AsyncIterator[None]:
    """Everything between startup and shutdown. The browser test runs this with a scripted model."""
    cache = Cache(settings.cache_dir, settings.cache_max_bytes)
    cache.cleanup()
    async with open_tools(tool_server) as tools, checkpoints(settings) as saver:
        service = ResearchService(Deps(db, gateway, tools, cache), saver)
        await service.pause_interrupted()
        app.state.db, app.state.gateway, app.state.tools, app.state.service = db, gateway, tools, service
        worker = asyncio.create_task(service.work())
        await service.scan_if_due()
        yield
        await service.stop_scan()
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.require_llm()
    client, db = connect(settings)
    await create_indexes(db)
    gateway = build_gateway(db, settings)
    await gateway.load_today()
    async with running(app, settings, db, gateway, server_parameters(settings)):
        yield
    await client.close()


def create_app(lifespan: Any) -> FastAPI:
    app = FastAPI(title="FinSight AI", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(research.router)
    app.include_router(warnings.router)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException) -> JSONResponse:
        return _error(e.status_code, CODES.get(e.status_code, "http_error"), str(e.detail), e.status_code >= 500)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0]
        return _error(422, "invalid_request", f"{first['loc'][-1]}: {first['msg']}", False)

    @app.exception_handler(PyMongoError)
    async def database_error(_: Request, e: PyMongoError) -> JSONResponse:
        structlog.get_logger().error("database_error", error=type(e).__name__)
        return _error(503, "database_unavailable", "The database is not available. Is MongoDB running?", True)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception) -> JSONResponse:
        structlog.get_logger().error("unexpected_error", error=repr(e)[:300])
        return _error(500, "internal_error", "Something went wrong on the server. Its log has the details.", True)
    return app


def _error(status: int, code: str, message: str, retryable: bool) -> JSONResponse:
    return JSONResponse({"code": code, "message": message, "retryable": retryable}, status)


app = create_app(lifespan)
