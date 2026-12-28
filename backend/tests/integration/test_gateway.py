"""Gateway behaviour against faked HTTP. No quota is spent."""

import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from finsight.llm.gateway import BudgetExceeded, InvalidOutput, Prompt, ProvidersUnavailable, build_gateway
from finsight.llm.recording import RecordingProvider
from finsight.schemas import Budget, CriticOutput

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GROQ = "https://api.groq.com/openai/v1/chat/completions"
GOOD = {"verdicts": [{"claim_id": "a", "verdict": "supports", "reason": "r", "alternative": None}]}
PROMPT = Prompt("system", "body", ["passage"], "question")


def reply(content) -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 20}})


@pytest.fixture
def gateway(db, settings):
    settings.gemini_api_key, settings.groq_api_key = SecretStr("fake-g"), SecretStr("fake-q")
    g = build_gateway(db, settings)
    g.slept = []

    async def sleep(seconds):
        g.slept.append(seconds)
    g.sleep = sleep
    return g


async def events(db, type_):
    return [e async for e in db.events.find({"type": type_}).sort("seq", 1)]


@respx.mock
async def test_long_429_falls_back_and_logs_both_attempts(gateway, db):
    respx.post(GEMINI).mock(return_value=httpx.Response(429, headers={"retry-after": "3000"}))
    respx.post(GROQ).mock(return_value=reply(GOOD))
    budget = Budget()
    out = await gateway.complete("s", "critic", PROMPT, CriticOutput, budget)
    assert out.verdicts[0].verdict == "supports"
    attempts = await events(db, "llm_attempt")
    assert [(a["provider"].split(":")[0], a["ok"]) for a in attempts] == [("gemini", False), ("groq", True)]
    assert (budget.calls, budget.tokens) == (1, 120)


@respx.mock
async def test_short_429_waits_and_stays(gateway):
    groq = respx.post(GROQ)
    respx.post(GEMINI).mock(side_effect=[httpx.Response(429, headers={"retry-after": "7"}), reply(GOOD)])
    await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget())
    assert gateway.slept == [7.0] and not groq.called


@respx.mock
@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), httpx.Response(500)])
async def test_timeouts_and_500s_get_two_retries_then_fallback(gateway, failure):
    kind = "side_effect" if isinstance(failure, Exception) else "return_value"
    gemini = respx.post(GEMINI).mock(**{kind: failure})
    respx.post(GROQ).mock(return_value=reply(GOOD))
    await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget())
    assert gemini.call_count == 3 and gateway.slept == [2.0, 4.0]


@respx.mock
async def test_invalid_json_is_repaired_once_and_costs_budget(gateway):
    respx.post(GEMINI).mock(side_effect=[reply('{"verdicts": 3}'), reply(GOOD)])
    budget = Budget()
    await gateway.complete("s", "critic", PROMPT, CriticOutput, budget)
    assert budget.calls == 2


@respx.mock
async def test_invalid_json_twice_fails_clearly(gateway):
    respx.post(GEMINI).mock(return_value=reply("not json"))
    with pytest.raises(InvalidOutput):
        await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget())


@respx.mock
async def test_budget_is_checked_before_sending(gateway):
    gemini = respx.post(GEMINI)
    with pytest.raises(BudgetExceeded):
        await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget(calls=8))
    assert not gemini.called


@respx.mock
async def test_both_providers_down(gateway):
    respx.post(GEMINI).mock(return_value=httpx.Response(401))
    respx.post(GROQ).mock(return_value=httpx.Response(503))
    with pytest.raises(ProvidersUnavailable):
        await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget())


@respx.mock
async def test_daily_count_survives_a_restart(gateway, db, settings):
    respx.post(GEMINI).mock(return_value=reply(GOOD))
    await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget())
    restarted = build_gateway(db, settings)
    await restarted.load_today()
    assert restarted.quota()["gemini:gemini-3.5-flash-lite"]["requests_left"] == 499


@respx.mock
async def test_keys_never_reach_the_log(gateway, db):
    respx.post(GEMINI).mock(return_value=httpx.Response(400, text="bad key fake-g"))
    respx.post(GROQ).mock(return_value=reply(GOOD))
    await gateway.complete("s", "critic", PROMPT, CriticOutput, Budget())
    from finsight.db import redact
    assert "Bearer" not in str(await events(db, "llm_attempt"))
    assert redact("key gsk_" + "a" * 30) == "key [redacted]"


async def test_trimming_drops_the_lowest_ranked_passages():
    p = Prompt("s", "b", [f"P{i} " + "x" * 5000 for i in range(6)], "q").trimmed()
    assert [x[:2] for x in p.passages] == ["P0", "P1", "P2"] and p.tokens() <= 4500


def test_minute_limits():
    from finsight.llm.limits import Limits
    from finsight.llm.provider import PROVIDERS
    clock = [1000.0]
    limits = Limits(PROVIDERS["groq"], lambda: clock[0])
    limits.record(6000)
    assert limits.wait_seconds(1000) == 0
    assert limits.wait_seconds(6000) == 60
    clock[0] += 45
    assert limits.wait_seconds(6000) == 15


async def test_recordings_replay_by_prompt_hash(tmp_path):
    from finsight.llm.provider import LLMError, LLMResult

    class FakeInner:
        name, model, calls = "fake", "fake-model", 0

        async def complete(self, messages, schema, n):
            self.calls += 1
            return LLMResult(json.dumps(GOOD), 1, 1)
    inner = FakeInner()
    messages = PROMPT.messages()
    await RecordingProvider(tmp_path, inner).complete(messages, CriticOutput, 100)
    replayed = await RecordingProvider(tmp_path).complete(messages, CriticOutput, 100)
    assert json.loads(replayed.text) == GOOD and inner.calls == 1
    with pytest.raises(LLMError):
        await RecordingProvider(tmp_path).complete([*messages, messages[0]], CriticOutput, 100)


NVIDIA = "https://integrate.api.nvidia.com/v1/chat/completions"


@respx.mock
async def test_nvidia_answers_when_gemini_and_groq_cannot(gateway, db, settings):
    settings.nvidia_api_key = SecretStr("fake-n")
    trio = build_gateway(db, settings)
    respx.post(GEMINI).mock(return_value=httpx.Response(401))
    respx.post(GROQ).mock(return_value=httpx.Response(401))
    nvidia = respx.post(NVIDIA).mock(return_value=reply(GOOD))
    await trio.complete("s", "critic", Prompt("system", "body"), CriticOutput, Budget())
    sent = json.loads(nvidia.calls[0].request.content)
    assert sent["max_tokens"] == 1500 and "max_completion_tokens" not in sent
    assert sent["response_format"]["type"] == "json_schema"
    assert sent["chat_template_kwargs"] == {"enable_thinking": False}
    assert [a["provider"].split(":")[0] for a in await events(db, "llm_attempt")] == ["gemini", "groq", "nvidia"]


def test_nvidia_alone_is_enough(settings):
    settings.nvidia_api_key = SecretStr("fake-n")
    settings.require_llm()
    assert list(build_gateway(None, settings).quota()) == ["nvidia:nvidia/nemotron-3.5-lightning-30b-a3b"]


def test_nvidia_key_is_redacted():
    from finsight.db import redact
    assert redact("key nvapi-" + "a-B_" * 10) == "key [redacted]"
