"""Company profiles, one YAML file each. Adding a company is a configuration change."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

FOLDER = Path(__file__).resolve().parents[1] / "companies"
IDS = ("infosys", "tcs", "wipro")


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


@lru_cache
def load_companies() -> dict[str, Company]:
    found = [Company(**yaml.safe_load((FOLDER / f"{i}.yaml").read_text("utf-8"))) for i in IDS]
    return {c.id: c for c in found}


def get_company(company_id: str) -> Company:
    try:
        return load_companies()[company_id]
    except KeyError:
        raise ValueError(f"Unknown company {company_id!r}. Known: {', '.join(IDS)}") from None


def find_company(text: str) -> Company | None:
    needle = text.strip().lower()
    for c in load_companies().values():
        names = {c.id, c.name.lower(), *(a.lower() for a in c.aliases), *(t.lower() for t in c.tickers.values())}
        if needle in names:
            return c
    return None
