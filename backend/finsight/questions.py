"""What kind of job a question is. Plain code decides, so sorting questions costs no model call."""

import re
from dataclasses import dataclass, field

from finsight.evidence.explanations import is_challenge
from finsight_mcp.names import named_companies

INDUSTRIES = {  # word in a question -> start of the industry name in the company list
    "auto": "Auto", "car": "Auto Manufacturers", "pharma": "Drug Manufacturers", "drug": "Drug Manufacturers", "bank": "Banks",
    "insurance": "Insurance", "it": "Information Technology", "software": "Software", "steel": "Steel", "cement": "Building Materials",
    "power": "Utilities", "energy": "Utilities", "oil": "Oil & Gas", "real estate": "Real Estate", "property": "Real Estate", "telecom": "Telecom",
    "hospital": "Medical", "chemical": "Specialty Chemicals", "defence": "Aerospace & Defense", "defense": "Aerospace & Defense",
    "retail": "Internet Retail",
}
RULES = (  # the first match wins
    (r"\bdebt|borrow|leverage", ["debt_jump"]),
    (r"customers?.*pay|paying|receivable|unpaid|collect", ["receivables_outgrow_revenue"]),
    (r"inventor|stock (build|pil|grew|grow)|unsold", ["inventory_outgrows_revenue"]),
    (r"one-?off|unusual items|sold (a )?business", ["one_off_profit"]),
    (r"margin", ["margin_fall"]),
    (r"(profit|earning)[^.?]*cash|cash[^.?]*(profit|earning)", ["profit_up_cash_down", "weak_cash_conversion"]),
    (r"revenue[^.?]*cash|cash[^.?]*(revenue|sales)", ["revenue_up_cash_down"]),
    (r"cash", ["profit_up_cash_down", "revenue_up_cash_down", "weak_cash_conversion"]),
    (r"profits?[^.?]*(fall|fell|drop|declin)", ["profit_fall"]),
)
TRENDS = (("resolved", r"resolved|went away|disappeared"), ("worse", r"worse|deepen"), ("new", r"\bnew(ly)?\b"), ("better", r"\bbetter|improv"))
FIND = r"\b(which|show|list|find|rank|top|most|warnings?|red flags?|unusual|suspicious|odd)\b"
PROMISE = (r"\bpromis\w*|\b(plan(s|ned)?|targets?|said|say|commit\w*|goals?)\b.*\b(happen\w*|kept|deliver\w*|achiev\w*|mention\w* again|come true|"
           r"came true|follow(ed)? through|done|met)\b")
REASONS = r"one-?off|normal business|possible (reasons|explanations|causes)|ruled? out"


@dataclass
class Job:
    kind: str  # research, reasons, challenge, investigate, promises, find, scan, watch, unwatch, company
    companies: list[str] = field(default_factory=list)
    filters: dict[str, str] = field(default_factory=dict)
    investigate: int = 0


def sort_question(question: str, chosen: list[str]) -> Job:
    """Raises ValueError when a named company is unclear or not covered."""
    companies = chosen or named_companies(question)
    text = question.lower()
    start = re.match(r"\s*(?:please )?(stop watching|unwatch|watch|keep (?:an eye on|watching))\b", text)
    if start and companies:
        return Job("unwatch" if start.group(1) in ("stop watching", "unwatch") else "watch", companies)
    if companies:
        if re.search(PROMISE, text):
            return Job("promises", companies)
        if re.search(r"what (has |have )?changed|since last time|show .*\bcase\b", text) and not re.search(r"\bfy ?\d", text):
            return Job("company", companies)
        if is_challenge(question):
            return Job("challenge", companies)
        if re.search(r"^\s*investigate\b|looks? (odd|unusual|suspicious|strange)|red flags?|warnings?", text):
            return Job("investigate", companies)
        if re.search(REASONS, text):
            return Job("reasons", companies)
        return Job("research", companies)
    if re.search(r"\bscan\b", text):
        count = re.search(r"investigat\D*(\d+)", text)
        return Job("scan", investigate=min(5, int(count.group(1))) if count else 5 if "investigat" in text else 0)
    trend = [name for name, words in TRENDS if re.search(words, text)]
    rules = next((found for words, found in RULES if re.search(words, text)), [])
    if re.search(FIND, text) and (rules or trend or re.search(r"unusual|suspicious|odd|warnings?|red flags?|compan", text)):
        filters = {"rule": ",".join(rules), "trend": ",".join(trend),
                   "industry": next((v for k, v in INDUSTRIES.items() if re.search(rf"\b{k}s?\b", text)), "")}
        year, count = re.search(r"\bfy ?'?(?:20)?(\d\d)\b", text), re.search(r"\b(\d{1,2})\b(?! ?%)", re.sub(r"fy ?'?\d+", "", text))
        filters |= {"period": f"FY20{year.group(1)}" if year else "", "limit": count.group(1) if count and int(count.group(1)) else ""}
        return Job("find", filters={k: v for k, v in filters.items() if v})
    return Job("research")
