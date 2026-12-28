"""Record real responses to disk and replay them, keyed by a hash of the prompt and schema."""

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel

from finsight.llm.provider import LLMError, LLMProvider, LLMResult, Message, json_schema


class RecordingProvider:
    """Wraps a real provider and saves each answer. With no inner provider it only replays."""

    def __init__(self, folder: Path, inner: LLMProvider | None = None, name: str = "replay", model: str = "recorded"):
        self.folder, self.inner = folder, inner
        self.name = inner.name if inner else name
        self.model = inner.model if inner else model

    def path(self, messages: list[Message], schema: type[BaseModel]) -> Path:
        key = json.dumps([messages, json_schema(schema)], sort_keys=True)
        return self.folder / f"{schema.__name__}-{hashlib.sha256(key.encode()).hexdigest()[:20]}.json"

    async def complete(self, messages: list[Message], schema: type[BaseModel], max_output_tokens: int) -> LLMResult:
        path = self.path(messages, schema)
        if path.exists():
            saved = json.loads(path.read_text("utf-8"))
            return LLMResult(saved["text"], saved["input_tokens"], saved["output_tokens"])
        if self.inner is None:
            raise LLMError(f"no recording at {path.name}")
        result = await self.inner.complete(messages, schema, max_output_tokens)
        self.folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"provider": self.name, "model": self.model, **vars(result)}, indent=1), "utf-8")
        return result
