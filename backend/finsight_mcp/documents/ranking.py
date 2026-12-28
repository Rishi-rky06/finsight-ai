"""Pick filings with code only: hard filters, a weighted score, then the fewest that cover the years."""

from typing import Literal
from urllib.parse import urlsplit

from finsight_mcp.companies import get_company
from finsight_mcp.documents.discovery import on_domain
from finsight_mcp.documents.search import tokenize
from finsight_mcp.results import DocumentRef

Purpose = Literal["narrative", "tables"]
TYPE_FIT: dict[str, dict[str, float]] = {
    "narrative": {"annual_report": 1.0, "form_20f": 0.8, "financial_statements": 0.5},
    "tables": {"financial_statements": 1.0, "annual_report": 0.9, "form_20f": 0.2},
}
BASIS_SCORE = {"consolidated": 1.0, "unknown": 0.5, "standalone": 0.2}
MAX_DOCUMENTS = 3


def score(doc: DocumentRef, periods: list[str], query: str, purpose: Purpose, basis: str) -> float:
    official = on_domain(doc.url, get_company(doc.company_id)) or (urlsplit(doc.url).hostname or "").endswith("sec.gov")
    words = set(tokenize(query))
    relevance = len(words & set(tokenize(doc.title))) / len(words) if words else 0
    matches_basis = 1.0 if doc.basis == basis else BASIS_SCORE["unknown" if doc.doc_type == "annual_report" else doc.basis]
    if basis == "standalone" and doc.basis == "consolidated" and doc.doc_type != "annual_report":
        matches_basis = 0.0
    return round(0.30 * TYPE_FIT[purpose].get(doc.doc_type, 0.2)
                 + 0.30 * len(set(periods) & set(doc.periods)) / len(periods)
                 + 0.15 * (1.0 if official else 0.3)
                 + 0.15 * relevance
                 + 0.10 * matches_basis, 3)


def select(docs: list[DocumentRef], company_id: str, periods: list[str], query: str = "", purpose: Purpose = "narrative",
           basis: str = "consolidated", doc_types: list[str] | None = None,
           limit: int = MAX_DOCUMENTS) -> tuple[list[DocumentRef], list[DocumentRef]]:
    """(selected, all considered). Every considered document says why it was or was not chosen."""
    considered: list[DocumentRef] = []
    for d in docs:
        d = d.model_copy()
        if d.company_id != company_id:
            continue
        if not set(d.periods) & set(periods):
            continue  # hundreds of old reports would drown the reasons that matter
        considered.append(d)
        d.score = score(d, periods, query, purpose, basis)
        if d.status == "failed":
            d.decision = "Rejected: could not be read earlier"
        elif doc_types and d.doc_type not in doc_types and any(x.doc_type in doc_types for x in docs):
            d.decision = "Rejected: not the requested type"
        elif purpose == "tables" and d.basis != basis and d.doc_type != "annual_report":
            d.decision = f"Rejected: {d.basis} figures, {basis} needed"
    # On a tie, a report for a year that was asked about beats a later one: it has that year's commentary.
    considered.sort(key=lambda d: (-(d.score or 0), d.periods[-1] not in periods, -int(d.periods[-1][2:])))
    wanted = set(periods)

    def adds(d: DocumentRef) -> set[str]:
        return (set(d.periods) & wanted) - covered

    selected: list[DocumentRef] = []
    covered: set[str] = set()
    while len(selected) < limit:
        # max() keeps the first of equals, and the list is already in score order.
        best = max((d for d in considered if not d.decision), key=lambda d: len(adds(d)), default=None)
        if best is None or not adds(best):
            break
        best.decision = f"Selected: covers {', '.join(sorted(adds(best)))}"
        covered |= adds(best)
        selected.append(best)
    for d in considered:
        if d.decision:
            continue
        same = next((s for s in selected if (s.doc_type, s.periods, s.basis) == (d.doc_type, d.periods, d.basis)), None)
        d.decision = f"Rejected: duplicate of {same.id}" if same else \
            "Skipped: document limit reached" if adds(d) else "Skipped: adds no new year"
    return selected, considered
