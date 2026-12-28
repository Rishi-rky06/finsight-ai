"""Send one small schema to each configured provider and check that valid JSON comes back.

Spends at most one live call per provider:  uv run --project backend python scripts/smoke_llm.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from finsight.config import get_settings  # noqa: E402
from finsight.llm.provider import LLMError, build_provider  # noqa: E402
from finsight.schemas import ResearchPlan  # noqa: E402

MESSAGES = [
    {"role": "system", "content": "Return a ResearchPlan as JSON with one step that uses the tool "
     "get_financial_statements. Set unused args to null."},
    {"role": "user", "content": "Question: Give an overview of Wipro for FY2024."},
]


async def main() -> int:
    settings = get_settings()
    failed = 0
    for spec in filter(None, [settings.llm_primary, settings.llm_fallback]):
        provider = build_provider(spec, settings)
        if provider is None:
            print(f"SKIP {spec}: no API key set")
            failed += 1
            continue
        try:
            result = await provider.complete(MESSAGES, ResearchPlan, 1500)
            plan = ResearchPlan.model_validate_json(result.text)
            print(f"OK   {spec}: {len(plan.steps)} step(s), {result.total_tokens} tokens")
        except (LLMError, ValueError) as e:
            print(f"FAIL {spec}: {type(e).__name__}: {str(e)[:300]}")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
