import os
import uuid

import pytest

from finsight.config import Settings
from finsight.db import connect, create_indexes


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
