"""Company profiles. Three have a YAML file with checked filing links; the rest are rows in companies/nse.csv."""

import csv
import difflib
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
# Tickers that are also ordinary words: found only when written in capitals, or not at all.
CAPITALS_ONLY = {"SAIL", "GAIL", "REC", "HAL", "BEL", "LT", "ACC"}
NOT_NAMES = {"IDEA", "OIL", "BSE"}
# Names that are also ordinary words: "Persistent" is a company, "a persistent fall" is not.
NEEDS_CAPITALS = {"persistent", "eternal", "prestige", "mankind", "escorts", "astral", "titan", "indian bank", "union bank"}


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
        raise ValueError(f"Unknown company {company_id!r}. {suggest(company_id)}") from None


def _plain(text: str) -> str:
    return " ".join(text.lower().replace("\u2019", "'").replace("&", " and ").replace(".", "").replace("-", " ").split())


@lru_cache
def _names() -> dict[str, list[str]]:
    """Every way to write a company, in plain form -> the companies it can mean."""
    out: dict[str, list[str]] = {}
    for c in load_companies().values():
        ticker = c.tickers["nse"]
        tickers = [] if ticker in CAPITALS_ONLY | NOT_NAMES else [ticker]
        for name in dict.fromkeys(_plain(n) for n in [c.name, *c.aliases, *tickers]):
            if name.upper() not in CAPITALS_ONLY:
                out.setdefault(name, []).append(c.id)
    return out


def find_company(text: str) -> Company | None:
    """One company by ID, name, alias or ticker."""
    known = load_companies()
    for c in known.values():
        if text.strip().lower() in (c.id, c.tickers["nse"].lower(), c.tickers["yahoo"].lower()):
            return c
    ids = _names().get(_plain(text), [])
    return known[ids[0]] if len(ids) == 1 else None


def named_companies(question: str) -> list[str]:
    """Companies written in a question, in order. The longest name wins, so "SBI Life" is not also "SBI"."""
    text = _plain(question)
    found: dict[tuple[int, int], str] = {}
    as_written = " ".join(question.split())
    for name in sorted(_names(), key=len, reverse=True):
        if name not in text or (name in NEEDS_CAPITALS and name.title() not in as_written and name.upper() not in as_written):
            continue
        for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            if any(m.start() < end and start < m.end() for start, end in found):
                continue
            ids = _names()[name]
            if len(ids) > 1:
                raise ValueError(f"{name.title()} can mean {' or '.join(load_companies()[i].name for i in ids)}. Say which one.")
            found[m.start(), m.end()] = ids[0]
    ids = [found[span] for span in sorted(found)]
    ids += [c.id for c in load_companies().values()
            if c.tickers["nse"] in CAPITALS_ONLY and re.search(rf"\b{c.tickers['nse']}\b", question)]
    return list(dict.fromkeys(ids))


def suggest(text: str) -> str:
    """The covered names closest to a misspelt one."""
    words = _plain(text).split()
    close: dict[str, float] = {}
    for size in (1, 2):
        for i in range(len(words) - size + 1):
            part = " ".join(words[i:i + size])
            for name in difflib.get_close_matches(part, _names(), 2, 0.8) if len(part) > 3 else []:
                close[_names()[name][0]] = max(close.get(_names()[name][0], 0), difflib.SequenceMatcher(None, part, name).ratio())
    best = [c for c in sorted(close, key=lambda c: -close[c]) if close[c] > max(close.values()) - 0.05][:3]
    return f"Did you mean {' or '.join(load_companies()[c].name for c in best)}?" if best else \
        f"FinSight covers {len(load_companies())} large NSE companies whose fiscal years end in March."
