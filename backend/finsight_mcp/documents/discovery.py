"""Collect links to filings from a company's profile and investor pages. Nothing is downloaded here."""

import re
from html import unescape
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from finsight_mcp.companies import Company
from finsight_mcp.results import DocumentRef
from finsight_mcp.web.safe_fetch import FetchError, safe_fetch

TYPE_NAMES = {"annual_report": "ar", "financial_statements": "statements", "form_20f": "20f"}
_OTHER = re.compile(r"notice|proceedings|voting|subsidiar|sustainab|esg|secretarial|newspaper|disclosure|annual-return|"
                    r"transcript|assurance|mapping|additional-information|governance|exhibit|abridged", re.I)
OLDEST = 2016


def guess_type(url: str, text: str) -> str | None:
    both = f"{url} {text}"
    if re.search(r"20-?f\b|form-?20-?f", both, re.I):
        return "form_20f"
    name = url.rsplit("/", 1)[-1]
    if _OTHER.search(name):
        return None
    if re.search(r"annual[-_ ]?report|-ar-\d\d\b", name, re.I):
        return "annual_report"
    if re.search(r"fin-?statement|financial-statements", name, re.I):
        return "financial_statements"
    return None


def guess_period(url: str, text: str) -> str | None:
    """The fiscal year a file name or link text points at; `2022-23` and `ar-23` both mean FY2023."""
    for source in (url.rsplit("/", 1)[-1], text, url):
        m = re.search(r"20(\d\d)\s*[-–_]\s*(?:20)?(\d\d)(?!\d)", source)
        if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
            return f"FY20{m.group(2)}"
        m = re.search(r"(?:fy|ar)[-_ ]?(\d\d)-(\d\d)(?!\d)", source, re.I) or \
            re.search(r"(?:fy|ar-|20f-)()(?:20)?(\d\d)(?!\d)", source, re.I)
        if m:
            return f"FY20{m.group(2)}"
    return None


_REPORT = re.compile(r"annual[-_ ]*report|annualrep|integrated[-_ ]*(annual[-_ ]*)?report|report[-_ ]*(and|&)[-_ ]*accounts|annual[-_ ]*accounts", re.I)
_PART = re.compile(r"annexure|board|index|snapshot|presentation|release|chapter|extract|intimation|letter|addendum|corrigendum|half|quarter|q[1-4]\b", re.I)


def guess_report(url: str, title: str) -> str | None:
    """The fiscal year of a full annual report found by a search, or None when it is something else.

    File names vary far more than on the investor pages that parse_links reads, so this accepts more
    names; verify_report then checks the text of the file."""
    path = unquote(urlsplit(url).path)
    name = path.rsplit("/", 1)[-1]
    if not name.lower().endswith(".pdf") or "subsidiar" in path.lower() or _OTHER.search(name) or _PART.search(name):
        return None
    if not _REPORT.search(name):
        return None
    period = guess_period(name, "") or guess_period(path, title)
    if period is None:
        years = re.findall(r"(?<!\d)20\d\d(?!\d)", name) or re.findall(r"(?<!\d)20\d\d(?!\d)", path)
        period = f"FY{years[-1]}" if years else None
    return period if period and int(period[2:]) >= OLDEST else None


def verify_report(company: Company, period: str, pages: list[dict[str, Any]]) -> None:
    """A searched report must be this company's, for this year. Its own text decides, not its file name."""
    text = " ".join(" ".join(p["text"].lower().split()) for p in pages)
    names = {re.sub(r" (limited|ltd\.?)$", "", n.lower()) for n in [company.name, *company.aliases]}
    if max(text.count(form) for n in names for form in (n, n.replace("&", "and"))) < 3:
        raise ValueError(f"the file does not look like a report of {company.name}")
    year = int(period[2:])
    counts = {y: len(re.findall(rf"march,? (?:31(?:st)?,? )?{y}\b", text)) + len(re.findall(rf"\b{y - 1}[-\u2013]{y % 100:02d}\b", text))
              for y in range(year - 2, year + 3)}
    best = max(counts, key=lambda y: counts[y])
    if best != year or counts[year] < 10:
        raise ValueError(f"the file does not look like the report for {period}")
    if len(pages) < 40:
        raise ValueError("the file is too short to be a full annual report")


def make_document(company: Company, doc_type: str, period: str, basis: str, title: str, url: str) -> DocumentRef:
    suffix = "-standalone" if basis == "standalone" else ""
    year = int(period[2:])
    return DocumentRef(id=f"{company.id}-{TYPE_NAMES[doc_type]}-{period.lower()}{suffix}", company_id=company.id,
                       title=title[:200], doc_type=doc_type, periods=[f"FY{year - 1}", period], basis=basis, url=url,
                       status="discovered")


def parse_links(company: Company, page_url: str, html: str) -> list[DocumentRef]:
    out: dict[str, DocumentRef] = {}
    for href, inner in re.findall(r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
        url = urljoin(page_url, unescape(href).strip())
        if not urlsplit(url).path.lower().endswith(".pdf") or not on_domain(url, company):
            continue
        text = " ".join(unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        doc_type, period = guess_type(url, text), guess_period(url, text)
        if doc_type is None or period is None or int(period[2:]) < OLDEST:
            continue
        kind = "Annual Report" if doc_type == "annual_report" else "Form 20-F" if doc_type == "form_20f" else "Financial statements"
        doc = make_document(company, doc_type, period, "consolidated", f"{company.name} {kind} {period}", url)
        out.setdefault(doc.id, doc)  # the first link on the page is the main one
    return list(out.values())


def on_domain(url: str, company: Company) -> bool:
    host = urlsplit(url).hostname or ""
    return any(host == d or host.endswith("." + d) for d in company.domains)


async def discover(company: Company) -> tuple[list[DocumentRef], list[str]]:
    found = {d.id: d for d in (make_document(company, k.type, k.period, k.basis, k.title, k.url)
                               for k in company.known_links)}
    notes = []
    for page_url in company.index_pages:
        try:
            page = await safe_fetch(page_url, seconds=20)
        except FetchError as e:
            notes.append(f"{company.name} investor page was not available: {e}")
            continue
        for doc in parse_links(company, page.url, page.content.decode("utf-8", "replace")):
            found.setdefault(doc.id, doc)
    return list(found.values()), notes
