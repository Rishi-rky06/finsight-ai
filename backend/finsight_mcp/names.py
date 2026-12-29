"""Which companies a question names. Code decides this, before any model call.

Three mistakes are worse than a refusal: reading "Reliance Power" as Reliance Industries, dropping a
company that is not covered without saying so, and guessing between two companies with one name.
"""

import difflib
import re
from functools import lru_cache

from finsight_mcp.companies import Company, load_companies

# Tickers that are also ordinary words: found only when written in capitals, or not at all.
CAPITALS_ONLY = {"SAIL", "GAIL", "REC", "HAL", "BEL", "LT"}
NOT_NAMES = {"IDEA", "OIL", "BSE"}
# Names that are also ordinary words: "Persistent" is a company, "a persistent fall" is not.
NEEDS_CAPITALS = {"persistent", "eternal", "prestige", "mankind", "escorts", "astral", "titan", "indian bank", "union bank"}
# Well-known names that are not covered. They also stop a shorter covered name inside them from matching.
NOT_COVERED = (
    "nestle india", "nestle", "abb india", "abb", "siemens", "siemens energy", "acc cement", "ambuja cements", "ambuja", "varun beverages",
    "zerodha", "groww", "idbi bank", "idbi", "south indian bank", "central bank of india", "bank of maharashtra", "uco bank",
    "city union bank", "karnataka bank", "reliance power", "reliance infrastructure", "reliance infra", "reliance communications",
    "reliance capital", "reliance retail", "reliance jio", "jio", "icici securities", "mahindra lifespace", "mahindra lifespaces",
    "mahindra holidays", "mahindra logistics", "mahindra finance", "muthoot microfin", "bajaj electricals", "bajaj housing finance",
    "bajaj hindusthan", "tata investment", "tata teleservices", "tata sons", "tata capital", "adani wilmar", "gujarat gas",
    "titan biotech", "wipro consumer care", "apollo micro systems", "hdfc securities", "hdb financial",
)
IGNORED = ("reserve bank of india",)  # named for context, never as the subject
# Words that may stand next to a company in capitals without being part of a name.
ORDINARY = set("""a about actual agm all america american analysis and annual any april are as asia assets at balance be been bse business buy by
can capex capital cash ceo cfo chairman china collections companies company compare comparison conversion corporation cost costs credit crore current customers
customer days debt december did do does earnings ebitda equity europe evidence explain fall fell finance finances financial find fiscal flow
for free from fy give good group growth had has have how i in income india indian industries interest inventory investigate is it its july june
last limited loss ltd management march margin margins me money my net not nse of on operating operations or overview pat plan plans please
price profit profits promise promises q1 q2 q3 q4 quarter ratio really receivables report results return returns revenue revenues rise risk
risks roce roe rose sales say sec see sheet show since statement statements stock strong summary tax tell test than that the their then
think this to too total trend try uk us usa versus vs was watch we were what when where which who why will with working year years yoy""".split())
LOWER_CASE_PARTS = {"power", "infra", "infrastructure", "securities", "lifespace", "lifespaces", "holidays", "microfin", "electricals", "naval"}
GENERIC = {"india", "indian", "industries", "limited", "bank", "finance", "power", "overview", "company", "motors", "steel", "gas", "energy"}
ADD_HINT = "A company whose fiscal years all end in March can be added with scripts/add_companies.py."


def _normal(text: str) -> str:
    """Same length in any case, so that a place found in lower case can be looked up as it was written."""
    text = text.replace("\u2019", "'").replace("\u00e9", "e").replace("&", " and ").replace(".", "").replace("-", " ")
    return " ".join(text.replace(",", " , ").replace("?", " ? ").split())


def _plain(text: str) -> str:
    return _normal(text).lower()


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


@lru_cache
def _official() -> set[str]:
    names = {_plain(c.name) for c in load_companies().values()}
    return names | {re.sub(r" (limited|ltd)$", "", n) for n in names}


def find_company(text: str) -> Company | None:
    """One company by ID, name, alias or ticker."""
    known = load_companies()
    for c in known.values():
        if text.strip().lower() in (c.id, c.tickers["nse"].lower(), c.tickers["yahoo"].lower()):
            return c
    ids = _names().get(_plain(text), [])
    return known[ids[0]] if len(ids) == 1 else None


def named_companies(question: str) -> list[str]:
    """Companies written in a question, in order. Raises ValueError for one that is unclear or not covered."""
    written = _normal(question)
    text = written.lower()
    found: dict[tuple[int, int], str] = {}
    refused: list[str] = []
    everything = {**dict.fromkeys(NOT_COVERED), **dict.fromkeys(IGNORED), **_names()}
    for name in sorted(everything, key=len, reverse=True):
        if name not in text or (name in NEEDS_CAPITALS and name.title() not in written and name.upper() not in written):
            continue
        for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            if any(m.start() < end and start < m.end() for start, end in found):
                continue
            found[m.span()] = name
    ids: list[str] = []
    for (start, end), name in sorted(found.items()):
        if name in _names():
            can_mean = _names()[name]
            longer = None if name in _official() else _longer_name(written, start, end)
            if longer:
                refused.append(longer)
            elif len(can_mean) > 1:
                raise ValueError(f"{name.title()} can mean {' or '.join(load_companies()[i].name for i in can_mean)}. Say which one.")
            else:
                ids.append(can_mean[0])
        elif name in NOT_COVERED:
            refused.append(written[start:end])
    ids += [c.id for c in load_companies().values()
            if c.tickers["nse"] in CAPITALS_ONLY and re.search(rf"\b{c.tickers['nse']}\b", question)]
    refused += _neighbours(written, list(found))
    if refused:
        names = " and ".join(dict.fromkeys(refused))
        raise ValueError(f"{names} {'are' if ' and ' in names else 'is'} not covered. {ADD_HINT}")
    return list(dict.fromkeys(ids))


def _longer_name(written: str, start: int, end: int) -> str | None:
    """`Reliance` followed by `Naval` is another company; followed by `Revenue` it is not."""
    m = re.match(r" ([A-Za-z][\w']*)", written[end:])
    if not m:
        return None
    word = m.group(1)
    capital = word[0].isupper() and word.lower() not in ORDINARY and not re.match(r"FY ?\d", word)
    return written[start:end + m.end()] if capital or word.lower() in LOWER_CASE_PARTS else None


def _neighbours(written: str, spans: list[tuple[int, int]]) -> list[str]:
    """Names in capitals joined to a covered company by "and", "vs" or a comma, that no list knows."""
    out = []
    joiner = r"(?:,|and|vs|versus|or|with|than|to)"
    for start, end in spans:
        after = re.match(rf"(?:'s)? {joiner} (?:and )?((?:[A-Z][\w']* ?)+)", written[end:])
        before = re.search(rf"((?:[A-Z][\w']* )+){joiner} (?:and )?$", written[:start])
        for m, base in ((after, end), (before, 0)):
            if not m:
                continue
            at = base + m.start(1)
            if any(s <= at < e or at <= s < at + len(m.group(1).rstrip()) for s, e in spans):
                continue
            words = [w for w in m.group(1).split() if w.removesuffix("'s").lower() not in ORDINARY and not re.match(r"FY", w)]
            if words:
                out.append(" ".join(words))
    return out


def suggest(text: str) -> str:
    """The covered names closest to a misspelt one."""
    words = [w for w in _plain(text).split() if len(w) > 1]
    close: dict[str, float] = {}
    for size in (1, 2):
        for i in range(len(words) - size + 1):
            part = words[i:i + size]
            if part[0] in GENERIC or part[0] in ORDINARY or len(part[0]) < 4:
                continue
            for name in difflib.get_close_matches(" ".join(part), _names(), 2, 0.84):
                company = _names()[name][0]
                close[company] = max(close.get(company, 0), difflib.SequenceMatcher(None, " ".join(part), name).ratio())
    best = [c for c in sorted(close, key=lambda c: -close[c]) if close[c] > max(close.values()) - 0.05][:3]
    return f"Did you mean {' or '.join(load_companies()[c].name for c in best)}?" if best else \
        f"FinSight covers {len(load_companies())} large NSE companies. {ADD_HINT}"
