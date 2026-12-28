"""A whole research service on real cut filings, cut EDGAR data and a scripted model."""

import pytest

from finsight.graph.nodes import Deps
from finsight.llm.gateway import Gateway
from finsight.service import ResearchService, checkpoints
from finsight_mcp.documents.cache import Cache
from finsight_mcp.server import build_server
from tests import offline
from tests.fakes import ScriptedLLM


@pytest.fixture
def filings_site(monkeypatch):
    return offline.install(monkeypatch.setattr)


@pytest.fixture
async def make_service(db, settings, filings_site, open_server):
    cache = Cache(settings.cache_dir)
    offline.fill_edgar(cache)
    tools = await open_server(build_server(settings, db))

    async def no_sleep(_):
        return None
    async with checkpoints(settings) as saver:
        def make(llm=None):
            llm = llm or ScriptedLLM()
            service = ResearchService(Deps(db, Gateway(db, [llm], sleep=no_sleep), tools, cache), saver)
            service.llm = llm
            return service
        yield make
