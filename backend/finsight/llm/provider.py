"""One adapter for every provider that offers an OpenAI-style chat endpoint."""

import copy
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import BaseModel

from finsight.config import Settings

Message = dict[str, str]
TIMEOUT_SECONDS = 60


class LLMError(Exception):
    """The provider cannot answer this request; trying again will not help."""


class TransientError(LLMError):
    """Timeout or 5xx."""


class RateLimited(LLMError):
    def __init__(self, retry_after: float | None):
        super().__init__(f"rate limited, retry after {retry_after}")
        self.retry_after = retry_after


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMProvider(Protocol):
    name: str
    model: str

    async def complete(self, messages: list[Message], schema: type[BaseModel],
                       max_output_tokens: int) -> LLMResult: ...


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    rpm: int
    rpd: int
    tpm: int
    tpd: int
    timezone: str
    extra: dict[str, Any]
    output_limit_field: str = "max_completion_tokens"


# Free-tier limits from docs/ARCHITECTURE.md section 13. The Gemini figures are third-party
# reports: check yours in AI Studio and change them here.
PROVIDERS: dict[str, ProviderConfig] = {
    "gemini": ProviderConfig("https://generativelanguage.googleapis.com/v1beta/openai/",
                             10, 500, 250_000, 10**9, "America/Los_Angeles", {"reasoning_effort": "low"}),
    "groq": ProviderConfig("https://api.groq.com/openai/v1/",
                           10, 100, 8_000, 200_000, "UTC", {"reasoning_effort": "low"}),
    "openrouter": ProviderConfig("https://openrouter.ai/api/v1/", 20, 50, 10**9, 10**9, "UTC", {}),
    # NVIDIA publishes no daily figure and says limits vary by model. 40 a minute is what users report;
    # 500 a day is our own guard. Thinking is off because it would use up the 1,500 output tokens.
    "nvidia": ProviderConfig("https://integrate.api.nvidia.com/v1/", 30, 500, 10**9, 10**9, "UTC",
                             {"chat_template_kwargs": {"enable_thinking": False}}, "max_tokens"),
}


def json_schema(model: type[BaseModel]) -> dict:
    """The model's schema with references inlined and decoration removed, which every provider accepts."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return clean(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
        out = {}
        for key, value in node.items():
            if key == "properties":
                out[key] = {name: clean(sub) for name, sub in value.items()}
            elif key not in ("title", "description", "default"):
                out[key] = clean(value)
        return out

    return clean(schema)


class ChatProvider:
    def __init__(self, name: str, model: str, api_key: str, config: ProviderConfig):
        self.name, self.model, self.config = name, model, config
        self._key = api_key

    async def complete(self, messages: list[Message], schema: type[BaseModel],
                       max_output_tokens: int) -> LLMResult:
        body = {
            "model": self.model,
            "messages": messages,
            self.config.output_limit_field: max_output_tokens,
            "temperature": 0.1,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": schema.__name__, "strict": True, "schema": json_schema(schema)}},
            **self.config.extra,
        }
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                r = await client.post(self.config.base_url + "chat/completions", json=body,
                                      headers={"Authorization": f"Bearer {self._key}"})
        except httpx.TransportError as e:
            raise TransientError(f"{self.name}: {type(e).__name__}") from e
        if r.status_code == 429:
            raise RateLimited(_retry_after(r))
        if r.status_code >= 500:
            raise TransientError(f"{self.name}: HTTP {r.status_code}")
        if r.status_code >= 400:
            # Groq reports output that broke the schema as a 400. That text is worth one repair.
            failed = _failed_generation(r)
            if failed is not None:
                return LLMResult(failed, 0, len(failed) // 4)
            raise LLMError(f"{self.name}: HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        usage = data.get("usage") or {}
        text = data["choices"][0]["message"].get("content") or ""
        return LLMResult(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        return None


def _failed_generation(r: httpx.Response) -> str | None:
    try:
        return r.json()["error"]["failed_generation"]
    except (ValueError, KeyError, TypeError):
        return None


def build_provider(spec: str, settings: Settings) -> ChatProvider | None:
    """`provider:model` to a provider, or None when that provider has no key."""
    name, _, model = spec.partition(":")
    key = settings.key_for(name)
    return ChatProvider(name, model, key.get_secret_value(), PROVIDERS[name]) if key else None
