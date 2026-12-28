import asyncio
import os

import pytest
from pymongo import MongoClient

from finsight.config import Settings
from finsight.db import connect, create_indexes
from finsight.tool_client import open_tools

MONGO = os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27017")
TEST_DB = f"finsight_test_{os.getpid()}"  # one database per test process; building indexes takes a second


@pytest.fixture(scope="session")
def test_database():
    def reset():
        with MongoClient(MONGO) as client:
            client.drop_database(TEST_DB)
    reset()

    async def build():
        client, database = connect(Settings(_env_file=None, mongo_db=TEST_DB, mongo_url=MONGO))
        await create_indexes(database)
        await client.close()
    asyncio.run(build())
    yield TEST_DB
    reset()


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings that ignore the developer's .env, so no test can reach a live LLM."""
    return Settings(_env_file=None, mongo_db=TEST_DB, cache_dir=tmp_path / "cache", mongo_url=MONGO,
                    gemini_api_key=None, groq_api_key=None, tavily_api_key=None, openrouter_api_key=None, nvidia_api_key=None)


@pytest.fixture
async def db(settings, test_database):
    """The test process's database, emptied before every test."""
    client, database = connect(settings)
    for name in await database.list_collection_names():
        await database[name].delete_many({})
    yield database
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
