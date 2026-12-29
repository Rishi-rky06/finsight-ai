"""Company profiles. Three have a YAML file with checked filing links; the rest are rows in companies/nse.csv."""

import csv
import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

FOLDER = Path(__file__).resolve().parents[1] / "companies"
IDS = ("infosys", "tcs", "wipro")  # filing links and layouts checked by hand
MAX_COMPANIES = 3
# Balance sheets and cash flows of lenders and insurers do not work like those of other companies.
LENDERS = ("Banks", "Credit Services", "Insurance -", "Mortgage Finance", "Financial Conglomerates")


class KnownLink(BaseModel):
    type: str
    period: str
    basis: str = "unknown"
    title: str
    url: str


class Company(BaseModel):
    id: str
    name: str
    tickers: dict[str, str]
    aliases: list[str]
    domains: list[str]
    index_pages: list[str]
    sec_cik: str | None
    known_links: list[KnownLink] = []
    row_aliases: dict[str, list[str]] = {}  # metric -> extra row labels, when a layout needs them
    industry: str = ""

    @property
    def short(self) -> str:
        return self.name if self.id not in IDS else self.aliases[0]

    @property
    def holds_client_money(self) -> bool:
        """Lenders, and also brokers and asset managers."""
        return self.lender or self.industry.startswith(("Capital Markets", "Asset Management"))

    @property
    def insurer(self) -> bool:
        return self.industry.startswith("Insurance -")

    @property
    def lender(self) -> bool:
        """Banks, other lenders and insurers."""
        return self.industry.startswith(LENDERS)


@lru_cache
def load_companies() -> dict[str, Company]:
    found = [Company(**yaml.safe_load((FOLDER / f"{i}.yaml").read_text("utf-8"))) for i in IDS]
    with (FOLDER / "nse.csv").open(encoding="utf-8") as f:
        found += [_from_row(r) for r in csv.DictReader(f)]
    return {c.id: c for c in found}


def _from_row(r: dict[str, str]) -> Company:
    ticker = r["ticker"]
    return Company(id=re.sub(r"[^a-z0-9]", "", ticker.lower()), name=r["name"], industry=r["industry"],
                   tickers={"nse": ticker, "yahoo": f"{ticker}.NS"}, aliases=[a for a in r["aliases"].split("|") if a != "BSE"],
                   domains=[r["domain"]] if r["domain"] else [], index_pages=[], sec_cik=None)


def is_lender(company_id: str) -> bool:
    company = load_companies().get(company_id)
    return company is not None and company.lender


def get_company(company_id: str) -> Company:
    try:
        return load_companies()[company_id]
    except KeyError:
        raise ValueError(f"Unknown company {company_id!r}") from None
