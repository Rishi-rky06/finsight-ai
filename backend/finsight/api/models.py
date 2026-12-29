"""What the API returns. The frontend's TypeScript types are generated from these."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from finsight.schemas import Budget

Status = Literal["queued", "running", "paused", "done", "failed", "cancelled"]


class ErrorOut(BaseModel):
    code: str
    message: str
    retryable: bool


class Started(BaseModel):
    id: str | None  # none when the question is answered by a page, such as the list of warnings
    goto: str


class CompanyOut(BaseModel):
    id: str
    name: str


class Options(BaseModel):
    companies: list[CompanyOut]
    periods: list[str]


class Section(BaseModel):
    title: str
    text: str


class Claim(BaseModel):
    text: str
    label: str
    reason: str | None
    refs: list[int]


class Cell(BaseModel):
    text: str
    n: int


class Row(BaseModel):
    company: str
    name: str
    cells: list[Cell | None]


class Table(BaseModel):
    title: str
    columns: list[str]
    rows: list[Row]
    note: str | None = None


class TrendPoint(BaseModel):
    period: str
    revenue: float | None
    operating_cash_flow: float


class Driver(BaseModel):
    name: str
    effect: float


class TrendChart(BaseModel):
    kind: Literal["trend"]
    company: str
    title: str
    unit: str
    data: list[TrendPoint]


class DriversChart(BaseModel):
    kind: Literal["drivers"]
    company: str
    title: str
    unit: str
    data: list[Driver]


class Input(BaseModel):
    ref: str
    text: str
    title: str
    url: str | None


class Source(BaseModel):
    n: int
    ref: str
    kind: Literal["fact", "calculation", "passage"]
    title: str
    url: str | None
    page: int | None
    source: str
    company_id: str | None
    period: str | None
    value: str | None = None
    metric: str | None = None
    formula: str | None = None
    warning: str | None = None
    inputs: list[Input] = []
    label: str | None = None
    basis: str | None = None
    printed_as: str | None = None


class RejectedClaim(BaseModel):
    text: str
    reasons: list[str]


class RemovedSentence(BaseModel):
    text: str
    reason: str


class Audit(BaseModel):
    rejected_claims: list[RejectedClaim]
    removed_sentences: list[RemovedSentence]


class Coverage(BaseModel):
    company: str
    name: str
    level: Literal["filing", "edgar", "yahoo", "web"]
    text: str


class Test(BaseModel):
    """An explanation, or a signal for or against an opinion, tested against the figures by code."""
    name: str
    verdict: str
    text: str


class PromiseRow(BaseModel):
    promise: str
    quote: str
    n: int
    period: str
    outcome: str
    outcome_quote: str | None
    outcome_n: int | None
    reason: str
    figures: str | None


class Report(BaseModel):
    question: str
    written_by: Literal["model", "code"]
    partial: bool = False
    sections: list[Section]
    claims: list[Claim]
    tables: list[Table]
    charts: list[TrendChart | DriversChart]
    contradictions: list[str]
    unresolved: list[str]
    tests: list[Test] = []
    promises: list[PromiseRow] = []
    coverage: list[Coverage] = []  # older reports have none
    limitations: list[str]
    stop_reason: str
    sources: list[Source]
    audit: Audit
    disclaimer: str


class SessionSummary(BaseModel):
    id: str
    question: str
    status: Status
    created_at: datetime


class Session(SessionSummary):
    company_ids: list[str]
    periods: list[str]
    depth: str
    budget: Budget
    stop_reason: str | None
    error: str | None
    report: Report | None
    models: list[str]


class Check(BaseModel):
    claim: str
    label: str
    reason: str | None


class Evidence(BaseModel):
    """What the panel shows for one citation."""
    ref: str
    kind: Literal["fact", "calculation", "passage"]
    title: str
    url: str | None = None
    page: int | None = None
    printed_page: str | None = None
    section: str | None = None
    published_at: str | None = None
    passage: str | None = None
    stale: bool
    checks: list[Check] = []
    contradicts: list[str] = []


class EventOut(BaseModel):
    seq: int
    ts: datetime
    type: str
    summary: str
    data: dict[str, Any] = {}
