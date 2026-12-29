"""Contracts shared by the agents, the graph and the MCP server.

Models that an LLM fills in derive from Strict: every field is required and unknown fields are
refused, because Groq's strict JSON mode needs exactly that.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Basis = Literal["consolidated", "standalone", "unknown"]
Source = Literal["filing", "edgar", "yahoo"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FinancialFact(BaseModel):
    id: str
    company_id: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    value: Decimal
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    unit: str = Field(min_length=1)
    period: str = Field(pattern=r"^FY\d{4}$")
    basis: Basis
    source: Source
    source_ref: str = Field(min_length=1)
    retrieved_at: datetime
    # The figure exactly as printed, before unit normalisation, and where it was printed.
    reported_value: Decimal
    reported_unit: str
    label: str | None = None
    document_id: str | None = None
    page: int | None = None
    url: str | None = None
    stale: bool = False


class ToolArgs(Strict):
    company_ids: list[str] | None
    periods: list[str] | None
    basis: Literal["consolidated", "standalone"] | None
    metrics: list[str] | None
    doc_types: list[str] | None
    query: str | None
    document_id: str | None
    start_page: int | None
    end_page: int | None
    url: str | None

    def present(self) -> dict:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class PlanStep(Strict):
    id: str
    tool: str
    args: ToolArgs
    purpose: str


class ResearchPlan(Strict):
    company_ids: list[str]
    periods: list[str]
    intent: Literal["overview", "investigate", "compare"]
    steps: list[PlanStep]
    stop: bool
    reason: str


class Finding(Strict):
    text: str
    kind: Literal["fact", "calculation", "interpretation", "hypothesis"]
    evidence_ids: list[str]


class Gap(Strict):
    key: str
    question: str
    why_it_matters: str
    suggested_source: Literal["filing", "financials", "web"]
    critical: bool


class AnalystOutput(Strict):
    possible_explanations: list[str]
    findings: list[Finding]
    gaps: list[Gap]


class Verdict(Strict):
    claim_id: str
    verdict: Literal["supports", "partly", "contradicts", "insufficient"]
    reason: str
    alternative: str | None


class CriticOutput(Strict):
    verdicts: list[Verdict]


class ReportDraft(Strict):
    summary: str
    what_changed_and_why: str
    counter_arguments: str
    risks: str


class ChallengeDraft(Strict):
    summary: str
    evidence_against: str
    evidence_for: str
    risks: str


class Budget(BaseModel):
    """What one session may spend, and what it has spent so far."""

    max_calls: int = 8
    max_tokens: int = 48_000
    max_cycles: int = 2
    max_tool_calls: int = 18
    max_web_searches: int = 3
    max_seconds: int = 600
    calls: int = 0
    tokens: int = 0
    tool_calls: int = 0
    web_searches: int = 0
    seconds: float = 0

    @property
    def calls_left(self) -> int:
        """Calls that can still be made; zero once the token or time limit is reached."""
        if self.tokens >= self.max_tokens or self.seconds >= self.max_seconds:
            return 0
        return max(0, self.max_calls - self.calls)

    @classmethod
    def for_depth(cls, depth: str) -> "Budget":
        if depth == "quick":
            return cls(max_calls=3, max_tokens=18_000, max_cycles=0, max_tool_calls=6,
                       max_web_searches=1, max_seconds=180)
        return cls()


class ResearchRequest(BaseModel):
    question: str = Field(min_length=5, max_length=500)
    company_ids: list[str] = Field(default_factory=list, max_length=3)
    periods: list[str] = Field(default_factory=list, max_length=6)
    depth: Literal["quick", "standard"] = "standard"

    @field_validator("periods")
    @classmethod
    def _periods(cls, v: list[str]) -> list[str]:
        for p in v:
            if len(p) != 6 or not p.startswith("FY") or not p[2:].isdigit():
                raise ValueError("periods look like FY2023")
        return v


def now() -> datetime:
    return datetime.now(UTC)
