"""A role is a prompt file, an output schema and nothing else. Adding one is adding a profile."""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from finsight.schemas import AnalystOutput, ChallengeDraft, CriticOutput, ReportDraft, ResearchPlan

PROMPTS = Path(__file__).parent / "prompts"
PROMPT_VERSION = "2026-12-29.6"


@dataclass(frozen=True)
class Profile:
    name: str
    schema: type[BaseModel]


PLANNER = Profile("planner", ResearchPlan)
ANALYST = Profile("analyst", AnalystOutput)
CRITIC = Profile("critic", CriticOutput)
WRITER = Profile("writer", ReportDraft)
CHALLENGE_WRITER = Profile("writer_challenge", ChallengeDraft)


@lru_cache
def system_prompt(profile: Profile) -> str:
    return (PROMPTS / f"{profile.name}.md").read_text("utf-8").strip()


def tool_lines(descriptions: dict[str, str], schemas: dict[str, dict], allowed: set[str]) -> str:
    lines = []
    for name in sorted(allowed):
        required = schemas[name].get("required", [])
        args = [a if a in required else f"{a}?" for a in schemas[name].get("properties", {})]
        lines.append(f"- {name}({', '.join(args)}): {descriptions[name]}")
    return "\n".join(lines)


def as_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
