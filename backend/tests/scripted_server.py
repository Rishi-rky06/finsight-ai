"""The real API, graph, tools and database with a SCRIPTED model and cut filings. For UI work and the browser test.

  cd backend && uv run python -m tests.scripted_server        then open the frontend as usual

It is not a demo of the product: ScriptedLLM follows fixed rules. Sessions go to their own database.
"""

import os
import sys
import tempfile
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import uvicorn

from finsight import scan
from finsight.config import Settings
from finsight.db import connect, create_indexes
from finsight.llm.gateway import Gateway
from finsight.llm.provider import PROVIDERS
from finsight.main import create_app, running
from finsight_mcp.documents.cache import Cache
from finsight_mcp.server import build_server
from tests import offline
from tests.fakes import ScriptedLLM

DB = os.environ.get("SCRIPTED_DB", "finsight_scripted")


@asynccontextmanager
async def lifespan(app):
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(_env_file=None, mongo_db=DB, cache_dir=Path(folder), gemini_api_key=None, groq_api_key=None,
                            tavily_api_key=None, openrouter_api_key=None, nvidia_api_key=None)
        PROVIDERS["scripted"] = replace(PROVIDERS["openrouter"], rpm=1000, rpd=1000)  # nothing to protect here
        offline.install(setattr)
        scan.latest_period = lambda: "FY2023"  # the last year of the made-up figures
        offline.fill_edgar(Cache(settings.cache_dir))
        client, db = connect(settings)
        if not os.environ.get("SCRIPTED_KEEP"):  # set it to restart without losing sessions
            await client.drop_database(DB)
        await create_indexes(db)
        gateway = Gateway(db, [ScriptedLLM(delay=float(os.environ.get("SCRIPTED_DELAY", "0.8")))])
        async with running(app, settings, db, gateway, build_server(settings, db)):
            yield
        await client.close()


if __name__ == "__main__":
    uvicorn.run(create_app(lifespan), port=int(sys.argv[1]) if len(sys.argv) > 1 else 8000, log_level="warning")
