import asyncio
import os
import uuid

import pytest

from finsight.config import Settings
from finsight.db import connect, create_indexes
from finsight.tool_client import open_tools


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings that ignore the developer's .env, so no test can reach a live LLM."""
    return Settings(_env_file=None, mongo_db=f"finsight_test_{uuid.uuid4().hex[:10]}", cache_dir=tmp_path / "cache",
                    mongo_url=os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27017"),
                    gemini_api_key=None, groq_api_key=None, tavily_api_key=None, openrouter_api_key=None)


@pytest.fixture
async def db(settings):
    client, database = connect(settings)
    await create_indexes(database)
    yield database
    await client.drop_database(settings.mongo_db)
    await client.close()


@pytest.fixture
async def open_server():
    """Open an MCP client inside one task, because pytest sets up and tears down in different ones."""
    stop, tasks = asyncio.Event(), []

    async def start(server):
        ready: asyncio.Future = asyncio.get_running_loop().create_future()

        async def hold():
            try:
                async with open_tools(server) as tools:
                    ready.set_result(tools)
                    await stop.wait()
            except Exception as e:
                if not ready.done():
                    ready.set_exception(e)
                raise
        tasks.append(asyncio.create_task(hold()))
        return await ready
    yield start
    stop.set()
    await asyncio.gather(*tasks)
