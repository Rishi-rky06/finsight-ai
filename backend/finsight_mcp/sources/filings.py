"""Work on company filings: choose them, search them, and turn statement pages into facts."""

import re
from decimal import Decimal

from pymongo.asynchronous.database import AsyncDatabase

from finsight.config import ToolSettings
from finsight.schemas import FinancialFact
from finsight_mcp.analysis import metrics
from finsight_mcp.analysis.anomalies import detect
from finsight_mcp.companies import Company, get_company
from finsight_mcp.documents import ranking
from finsight_mcp.documents.cache import Cache
from finsight_mcp.documents.discovery import guess_period, guess_type, make_document, on_domain
from finsight_mcp.documents.extract import readable_text
from finsight_mcp.documents.registry import Registry, downloaded
from finsight_mcp.documents.search import Hit, search
from finsight_mcp.documents.tables import Statement, read_statements
from finsight_mcp.facts import groups, make_fact, save_facts
from finsight_mcp.results import DocumentRef, Passage, ToolOutput
from finsight_mcp.statements import latest_period
from finsight_mcp.web.safe_fetch import FetchError
from finsight_mcp.web.search import web_search

MAX_PASSAGES = 6
MAX_READ_PAGES = 3
TO_CRORE = {"crore": Decimal(1), "million": Decimal("0.1"), "lakh": Decimal("0.01")}


class Filings:
    def __init__(self, db: AsyncDatabase, settings: ToolSettings, cache: Cache):
        self.db, self.settings = db, settings
        self.registry = Registry(db, cache)

    async def choose(self, company: Company, periods: list[str], query: str, purpose: ranking.Purpose, basis: str,
                     doc_types: list[str] | None = None) -> tuple[list[DocumentRef], list[DocumentRef], list[str]]:
        docs, notes = await self.registry.documents(company, periods, latest_period())
        if not set(periods) <= {p for d in docs for p in d.periods}:
            notes += await self._search_official_site(company, periods)
            docs, _ = await self.registry.documents(company, periods, latest_period())
        selected, considered = ranking.select(docs, company.id, periods, query, purpose, basis, doc_types)
        if not selected:
            notes.append(f"No filing found for {company.name} covering {', '.join(periods)}")
        return selected, considered, notes

    async def _search_official_site(self, company: Company, periods: list[str]) -> list[str]:
        """Fallback when the investor pages do not cover the years: search the company's own domains."""
        try:
            hits = await web_search(f"{company.name} annual report {' '.join(periods)} pdf", self.settings.tavily_api_key,
                                    company.domains)
        except FetchError as e:
            return [str(e)]
        for h in hits:
            doc_type, period = guess_type(h["url"], h["title"]), guess_period(h["url"], h["title"])
            if doc_type and period and h["url"].lower().endswith(".pdf") and on_domain(h["url"], company):
                await self.registry.add(make_document(company, doc_type, period, "consolidated", h["title"], h["url"]))
        return []

    async def research(self, query: str, company_ids: list[str], periods: list[str], basis: str,
                       doc_types: list[str] | None) -> ToolOutput:
        out = ToolOutput()
        fetched: list[str] = []
        downloaded.set(fetched)
        share = max(2, MAX_PASSAGES // len(company_ids))
        for company_id in company_ids:
            company = get_company(company_id)
            selected, considered, notes = await self.choose(company, periods, query, "narrative", basis, doc_types)
            out.documents += considered
            out.notes += notes
            contents, refs = {}, {}
            for doc in selected:
                try:
                    ref, pages = await self.registry.content(doc.id)
                except FetchError as e:
                    out.notes.append(str(e))
                    continue
                contents[ref.id], refs[ref.id] = pages, ref
                out.notes += unreadable_note(ref, pages)
            out.passages += [passage(refs[h.document_id], h) for h in search(contents, query, share)]
        out.downloads = len(fetched)
        return out

    async def search_one(self, document_id: str, query: str) -> ToolOutput:
        ref, pages = await self.registry.content(document_id)
        return ToolOutput(documents=[ref], passages=[passage(ref, h) for h in search({ref.id: pages}, query, MAX_PASSAGES)],
                          notes=unreadable_note(ref, pages))

    async def read_pages(self, document_id: str, start: int, end: int) -> ToolOutput:
        if end < start or end - start >= MAX_READ_PAGES:
            raise ValueError(f"Read between 1 and {MAX_READ_PAGES} pages at a time")
        ref, content = await self.registry.content(document_id)
        chosen = [p for p in content["pages"] if start <= p["n"] <= end]
        if not chosen:
            raise ValueError(f"{document_id} has {len(content['pages'])} pages")
        return ToolOutput(documents=[ref], passages=[
            passage(ref, Hit(ref.id, p["n"], p["printed"], p["section"], readable_text(p)[:6000], 0)) for p in chosen])

    async def extract_tables(self, document_id: str | None, company_ids: list[str] | None, periods: list[str],
                             basis: str) -> ToolOutput:
        out = ToolOutput()
        fetched: list[str] = []
        downloaded.set(fetched)
        chosen: list[DocumentRef] = []
        if document_id:
            chosen = [await self.registry.get(document_id)]
        for company_id in [] if document_id else company_ids or []:
            selected, considered, notes = await self.choose(get_company(company_id), periods, "", "tables", basis)
            chosen += selected
            out.documents += considered
            out.notes += notes
        if not chosen and not out.notes:
            raise ValueError("Give document_id, or company_ids with periods")
        for doc in chosen:
            try:
                ref, content = await self.registry.content(doc.id)
            except FetchError as e:
                out.notes.append(str(e))
                continue
            if document_id:
                out.documents.append(ref)
            default = "standalone" if ref.doc_type == "annual_report" else ref.basis
            statements = read_statements(content["pages"], default, get_company(ref.company_id).row_aliases)
            facts = [f for s in statements if s.ok and s.basis == basis for f in statement_facts(ref, s)]
            out.notes += [f"{ref.title}: the {s.kind.replace('_', ' ')} on page {s.pages[0]} was not used, because "
                          f"{'; '.join(s.problems) or 'its totals could not be checked'}"
                          for s in statements if not s.ok and s.basis == basis]
            if not facts:
                out.notes.append(f"{ref.title}: no checked {basis} statement was found")
            await save_facts(self.db, facts)
            out.facts += facts
        for group in groups(out.facts):
            facts_by_key = metrics.index(group)
            for period in sorted({f.period for f in group}):
                anomalies, _ = detect(facts_by_key, period)
                out.anomalies += anomalies
                out.calculations += [c for c in metrics.calculate(facts_by_key, period) if c.value is not None]
        out.downloads = len(fetched)
        return out


def statement_facts(ref: DocumentRef, s: Statement) -> list[FinancialFact]:
    """Rupee figures are stored in crore; the printed figure and unit are kept beside them."""
    scale, unit = (TO_CRORE[s.unit], "crore") if s.currency == "INR" else (Decimal(1), s.unit)
    return [make_fact(company_id=ref.company_id, metric=f.metric, value=f.value * scale, currency=s.currency, unit=unit,
                      period=f.period, basis=s.basis, source="filing", source_ref=f"{ref.id}:p{f.page}",
                      reported_value=f.value, reported_unit=s.unit, label=f.label, document_id=ref.id, page=f.page,
                      url=f"{ref.url}#page={f.page}") for f in s.figures]


def passage(ref: DocumentRef, h: Hit) -> Passage:
    return Passage(document_id=ref.id, title=ref.title, url=f"{ref.url}#page={h.page}", page=h.page, printed_page=h.printed,
                   section=h.section, text=h.text, score=h.score, company_id=ref.company_id, period=ref.periods[-1])


def unreadable_note(ref: DocumentRef, content: dict) -> list[str]:
    pages = content["unreadable"]
    return [f"{ref.title}: pages {', '.join(map(str, pages[:8]))} have no readable text"] if pages else []


def web_passages(page: dict, query: str) -> list[Passage]:
    """The most relevant parts of a web page."""
    text = re.sub(r"[ \t]+", " ", page["text"])
    content = {"pages": [{"n": 1, "rows": [], "text": text, "printed": None, "section": None}]}
    hits = search({page["url"]: content}, query or page["title"], 3)
    return [Passage(document_id=None, title=page["title"], url=page["url"], page=None, text=h.text, score=h.score,
                    published_at=page["published_at"]) for h in hits]
