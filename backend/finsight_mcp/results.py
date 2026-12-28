"""The one shape every tool returns, so the backend can turn any result into evidence."""

from pydantic import BaseModel

from finsight.schemas import FinancialFact


class Calculation(BaseModel):
    id: str
    company_id: str
    metric: str
    period: str
    basis: str
    currency: str | None
    value: str | None  # decimal as text; None means not available
    unit: str
    formula: str
    input_ids: list[str]
    warning: str | None = None


class Anomaly(BaseModel):
    rule: str
    company_id: str
    period: str
    message: str
    input_ids: list[str]


class Passage(BaseModel):
    document_id: str | None
    title: str
    url: str
    page: int | None
    printed_page: str | None = None
    section: str | None = None
    text: str
    score: float = 0
    published_at: str | None = None
    company_id: str | None = None
    period: str | None = None


class DocumentRef(BaseModel):
    id: str
    company_id: str
    title: str
    doc_type: str
    periods: list[str]
    basis: str
    url: str
    status: str
    score: float | None = None
    decision: str | None = None  # why it was selected or rejected


class CompanyInfo(BaseModel):
    id: str
    name: str
    tickers: dict[str, str]
    aliases: list[str]


class ToolOutput(BaseModel):
    facts: list[FinancialFact] = []
    calculations: list[Calculation] = []
    anomalies: list[Anomaly] = []
    passages: list[Passage] = []
    documents: list[DocumentRef] = []
    notes: list[str] = []
    downloads: int = 0
