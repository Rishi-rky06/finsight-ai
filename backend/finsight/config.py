"""Typed settings read from the environment or the .env file in the project root."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


class ToolSettings(BaseSettings):
    """What the MCP server process needs. It has no LLM keys on purpose."""

    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", env_ignore_empty=True)

    tavily_api_key: SecretStr | None = None
    sec_user_agent: str = "FinSightAI/0.1 (research)"
    mongo_url: str = "mongodb://127.0.0.1:27017"
    mongo_db: str = "finsight"
    cache_dir: Path = ROOT / "data" / "cache"
    cache_max_bytes: int = 2 * 1024**3


class Settings(ToolSettings):
    llm_primary: str = "gemini:gemini-3.5-flash-lite"
    llm_fallback: str = "groq:openai/gpt-oss-120b,nvidia:nvidia/nemotron-3.5-lightning-30b-a3b"  # tried in this order
    llm_writer: str = ""
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    nvidia_api_key: SecretStr | None = None

    @model_validator(mode="after")
    def _known_providers(self) -> "Settings":
        for spec in filter(None, [*self.llm_specs, self.llm_writer]):
            name, _, model = spec.partition(":")
            if name not in ("gemini", "groq", "openrouter", "nvidia") or not model:
                raise ValueError(f"LLM setting {spec!r} must look like provider:model")
        return self

    @property
    def llm_specs(self) -> list[str]:
        """The primary model, then the fallbacks."""
        return [s.strip() for s in f"{self.llm_primary},{self.llm_fallback}".split(",") if s.strip()]

    def key_for(self, provider: str) -> SecretStr | None:
        return getattr(self, f"{provider}_api_key")

    def require_llm(self) -> None:
        """The API refuses to start without a usable model; tests and MCP tools do not need one."""
        specs = self.llm_specs
        if not any(self.key_for(s.split(":")[0]) for s in specs):
            names = " or ".join(f"{s.split(':')[0].upper()}_API_KEY" for s in specs)
            raise RuntimeError(f"No LLM key found. Set {names} in {ROOT / '.env'} (see .env.example).")


@lru_cache
def get_settings() -> Settings:
    return Settings()
