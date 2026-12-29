"""Turn the three main statements into figures, and refuse any statement that does not add up."""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from finsight_mcp.documents.extract import trailing_numbers

# Labels are compared without spaces, because some fonts come out as "Total eq uity".
TITLE = re.compile(r"x?(consolidated|standalone)?(balancesheets?|statements?ofprofitandloss|statements?ofcashflows?).{0,80}")
KINDS = {"b": "balance_sheet", "p": "profit_and_loss", "c": "cash_flow"}
HEAD_ROWS = 10
_NOTE = re.compile(r"^(?:[a-z]?\d+(?:\.\d+)*[a-z]?(?:\([a-z]+\))?(?:,\d+[a-z]?)*,?|and|&)$", re.I)
# "VII. Profit before tax (V - VI)": the number in front and the formula behind are not part of the name.
_NUMBERING = re.compile(r"^\(?[ivx]+[.)]\s*(?=\S)|^[ivx]+\s+(?=\S)")
_FORMULA = re.compile(r"\s*\([ivxa-h](?:[ivxa-h\s+±–-]*[ivxa-h])?\)$")

# metric -> (section or None, pattern for the whole row label). The first matching row wins.
ROWS: dict[str, dict[str, tuple[str | None, str]]] = {
    "profit_and_loss": {
        "revenue": (None, r"(total )?revenues? from operations"),
        "other_operating_income": (None, r"other operating income(/\(loss\))?(, net)?"),
        "other_income": (None, r"other income(, net)?"),
        "total_income": (None, r"total income"),
        "finance_cost": (None, r"finance costs?"),
        "depreciation": (None, r"depreciation(,| and) amorti[sz]ation( and impairment)? expenses?|depreciation expenses?"),
        "profit_before_tax": (None, r"profit before (income )?tax(es)?"),
        "tax_expense": (None, r"total tax expenses?"),
        "current_tax": (None, r"current tax"),
        "deferred_tax": (None, r"deferred tax"),
        "net_profit": (None, r"(net )?profit for the (year|period)"),
    },
    "balance_sheet": {
        "trade_receivables": ("current assets", r"trade receivables|billed"),
        "inventories": ("current assets", r"inventories"),
        "unbilled_revenue": ("current assets", r"unbilled( receivables| revenues?)?"),
        "cash_and_equivalents": ("current assets", r"cash and cash equivalents"),
        "current_assets": (None, r"total current assets"),
        "noncurrent_assets": (None, r"total non-current assets"),
        "assets_held_for_sale": (None, r"(non-current )?assets?( and disposal groups?)?( classified as)? held for sale"),
        "liabilities_held_for_sale": (None, r"liabilities( directly)?( associated with| classified as| relating to| of)?.* held for sale"),
        "total_assets": (None, r"total assets"),
        "total_equity": (None, r"total equity"),
        "borrowings_noncurrent": ("non-current liabilities", r"(loans and )?borrowings"),
        "lease_liabilities_noncurrent": ("non-current liabilities", r"lease liabilities"),
        "noncurrent_liabilities": (None, r"total non-current liabilities"),
        "borrowings_current": ("current liabilities", r"(loans and )?borrowings"),
        "lease_liabilities_current": ("current liabilities", r"lease liabilities"),
        "trade_payables": ("current liabilities", r"trade payables"),
        "current_liabilities": (None, r"total current liabilities"),
        "equity_and_liabilities": (None, r"total equity and liabilities"),
    },
    "cash_flow": {
        "cf_profit": ("operating", r"(net )?profit for the (year|period)"),
        "cf_tax_expense": ("operating", r"(income )?tax expenses?"),
        "cf_depreciation": ("operating", r"depreciation(,| and) amorti[sz]ation( and impairment)?( expenses?)?"),
        "change_receivables": ("operating", r"(\(increase\)/decrease in )?trade receivables( and unbilled revenues?)?|billed"),
        "change_inventories": ("operating", r"(\(increase\)/decrease in )?inventories"),
        "change_unbilled": ("operating", r"(\(increase\)/decrease in )?unbilled( receivables)?( and contract assets)?"),
        "change_loans": ("operating", r"loans and other financial assets"),
        "change_other_assets": ("operating", r"loans, other financial assets and other assets|(\(increase\)/decrease in )?other assets"),
        "change_payables": ("operating", r"trade payables"),
        "change_payables_and_other": ("operating", r"(increase/\(decrease\) in )?trade payables, (other liabilities and provisions|accrued expenses, other liabilities and provisions)"),
        "change_other_financial_liabilities": ("operating", r"other financial liabilities"),
        "change_other_liabilities": ("operating", r"(other financial liabilities, )?other liabilities and provisions"),
        "change_contract_liabilities": ("operating", r"(increase/\(decrease\) in )?contract liabilities|unearned and deferred revenues?"),
        "cash_from_operations": ("operating", r"(net )?cash generated from operat(ions|ing activities)( before tax(es)?)?|cash flows? from operating activities post working capital changes"),
        "income_taxes_paid": ("operating", r"((direct|income) )?tax(es)? paid.*"),
        "operating_cash_flow": (None, r"net cash.* operating activities"),
        "capex": ("investing", r"expenditure on property, plant and equipment.*|payments? for purchase of property, plant and equipment"),
        "investing_cash_flow": (None, r"net cash.* investing activities"),
        "financing_cash_flow": (None, r"net cash.* financing activities"),
        "net_change_in_cash": (None, r"(net )?(increase|decrease|change|\(decrease\)|increase ?/ ?\(decrease\)|\(decrease\) ?/ ?increase).* cash and cash equivalents.*"),
    },
}
# When a page has no readable title, these rows together identify the statement.
SIGNATURE = {
    "balance_sheet": ("noncurrent_assets", "current_assets", "total_assets"),
    "profit_and_loss": ("revenue", "total_income", "profit_before_tax", "net_profit"),
    "cash_flow": ("cf_profit", "cash_from_operations", "operating_cash_flow"),
}
NEEDED = {"balance_sheet": "equity_and_liabilities", "profit_and_loss": "net_profit", "cash_flow": "financing_cash_flow"}


@dataclass
class Figure:
    metric: str
    period: str
    value: Decimal
    page: int
    label: str


@dataclass
class Statement:
    kind: str
    basis: str
    unit: str
    currency: str
    pages: list[int]
    figures: list[Figure] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.passed) and not self.problems


def number(token: str) -> Decimal:
    """`(279)` is minus 279 and a dash is zero."""
    digits = re.sub(r"[^\d.]", "", token)
    if not digits:
        return Decimal(0)
    return -Decimal(digits) if token.startswith(("(", "-")) else Decimal(digits)


def row_label(row: str) -> str:
    tokens = row.split()
    values = trailing_numbers(row)
    tokens = tokens[: len(tokens) - len(values)]
    while tokens and _NOTE.match(tokens[-1]):
        tokens.pop()
    label = re.sub(r"[#*^\x00-\x1f]", "", " ".join(tokens)).strip(" :").lower()
    return _FORMULA.sub("", _NUMBERING.sub("", label)) or label


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text.lower())


def _matches(pattern: str, label: str) -> bool:
    return re.fullmatch(pattern.replace(" ", ""), _squeeze(label)) is not None


def read_statements(pages: list[dict[str, Any]], default_basis: str = "unknown",
                    extra_rows: dict[str, list[str]] | None = None) -> list[Statement]:
    """Every main statement in the document. `default_basis` applies where a page does not say."""
    titles = [_title(pages, i) for i in range(len(pages))]
    out = []
    used: set[int] = set()
    for i, page in enumerate(pages):
        title = titles[i]
        if title is None or page["n"] in used:
            continue
        kind, basis = title
        group = [page]
        for j in range(i + 1, min(i + 3, len(pages))):  # a statement may run on to the next pages
            other = titles[j]
            if other and other[0] != kind:
                break
            if _has(group, kind, NEEDED[kind]):
                break
            group.append(pages[j])
        statement = _parse(kind, basis or default_basis, group, extra_rows or {})
        if statement is not None and len(statement.figures) >= 6:  # fewer rows is a note, not a statement
            used.update(p["n"] for p in group)
            out.append(statement)
    return out


def _title(pages: list[dict[str, Any]], i: int) -> tuple[str, str | None] | None:
    page = pages[i]
    head = page["rows"][:HEAD_ROWS]
    if sum(len(trailing_numbers(r)) >= 2 for r in page["rows"]) < 10:
        return None
    text = _squeeze(" ".join(head))
    near = text + "".join(_squeeze(" ".join(p["rows"][:4])) for p in pages[max(0, i - 1): i + 2] if p is not page)
    # Wipro prints a second, IFRS set with a dollar convenience column.
    if "ifrs" in text or "convenience" in text or ("ifrs" in near and "indas" not in text):
        return None
    for row in head:
        m = TITLE.fullmatch(_squeeze(row))
        if m:
            basis = m.group(1)
            if basis is None and ("subsidiaries" in text or "consolidated" in text):
                basis = "consolidated"
            elif basis is None and "standalone" in text:
                basis = "standalone"
            return KINDS[re.sub(r"^statements?of", "", m.group(2))[0]], basis
    if not re.search(r"crore|million", text):
        return None
    for kind, metrics in SIGNATURE.items():
        if all(_has([page], kind, m) for m in metrics):
            named = [b for b in ("consolidated", "standalone") if b in near]
            return kind, named[0] if len(named) == 1 else None
    return None


def _has(group: list[dict[str, Any]], kind: str, metric: str) -> bool:
    pattern = ROWS[kind][metric][1]
    return any(len(trailing_numbers(r)) in (2, 3) and _matches(pattern, row_label(r)) for p in group for r in p["rows"])


def _years(rows: list[str]) -> list[str] | None:
    """The two fiscal years, in column order, from the heading above the first figures."""
    found: list[str] = []
    for row in rows[:25]:
        found += re.findall(r"\b(20\d\d)\b(?!-\d)(?![/\d])", row)
        distinct = list(dict.fromkeys(found))
        if len(distinct) >= 2:
            return distinct[-2:]
    return None


def _parse(kind: str, basis: str, group: list[dict[str, Any]], extra: dict[str, list[str]]) -> Statement | None:
    first = group[0]["rows"]
    heading = " ".join(first[:25]).lower()
    unit = "crore" if "crore" in heading else "million" if "million" in heading else "lakh" if "lakh" in heading else ""
    years = _years(first)
    if not unit or not years or abs(int(years[0]) - int(years[1])) != 1:
        return None
    currency = "USD" if re.search(r"us\$|usd|us dollar", heading) else "INR"
    st = Statement(kind, basis, unit, currency, [p["n"] for p in group])
    section = "operating" if kind == "cash_flow" else ""
    operating: list[list[Decimal]] = []
    done: set[str] = set()
    for page in group:
        for row in page["rows"]:
            label = row_label(row)
            section = _section(kind, label, section)
            found = trailing_numbers(row)
            # Four figures in a cash flow: each year has its amount and, beside it, a subtotal.
            values = [number(t) for t in (found[::2] if kind == "cash_flow" and len(found) == 4 else found[-2:])]
            if len(values) < 2:
                continue
            if kind == "cash_flow" and section == "operating" and "cash_from_operations" not in done \
                    and not re.match(r"operating(profit|cashflows?)before", _squeeze(label)) and (label or operating) \
                    and not (values[0] > 2000 and values[0] - values[1] in (1, -1) and not label) \
                    and not (not label and _is_subtotal(values, operating)):
                operating.append(values)
            for metric, (where, pattern) in ROWS[kind].items():
                if metric in done or (where and where != section):
                    continue
                if _matches(pattern, label) or label in (a.lower() for a in extra.get(metric, [])):
                    done.add(metric)
                    st.figures += [Figure(metric, f"FY{y}", v, page["n"], label)
                                   for y, v in zip(years, values, strict=True)]
                    break
    _check(st, [f"FY{y}" for y in years], operating)
    return st


def _is_subtotal(values: list[Decimal], rows: list[list[Decimal]]) -> bool:
    """True when the row repeats the sum of two or more rows just above it, in both years."""
    sums = [Decimal(0), Decimal(0)]
    for n, row in enumerate(reversed(rows), start=1):
        sums = [s + v for s, v in zip(sums, row, strict=True)]
        if n > 1 and all(abs(s - v) <= Decimal("0.05") * n for s, v in zip(sums, values, strict=True)) and any(values):
            return True
    return False


def _section(kind: str, label: str, current: str) -> str:
    label = _squeeze(label)
    if kind == "balance_sheet":
        return {"non-currentassets": "non-current assets", "currentassets": "current assets", "equity": "equity",
                "non-currentliabilities": "non-current liabilities", "currentliabilities": "current liabilities",
                }.get(label, current)
    if re.match(r"(a|b|c|i+)?[.)]*cash(in|out)?flows?(from|usedin|generatedfrom|providedby).*activities", label):
        return next((s for s in ("operating", "investing", "financing") if s in label), current)
    return current


def _check(st: Statement, periods: list[str], operating: list[list[Decimal]]) -> None:
    got = {(f.metric, f.period): f.value for f in st.figures}
    tolerance = Decimal(3)

    def compare(name: str, total: str, *parts: str, optional: str | None = None) -> None:
        for period in periods:
            values = [got.get((m, period)) for m in (total, *parts)]
            if any(v is None for v in values):
                return
            difference = values[0] - sum(values[1:])  # type: ignore[operator, arg-type]
            extra = got.get((optional, period), Decimal(0)) if optional else Decimal(0)  # some count it in, some show it apart
            if min(abs(difference), abs(difference - extra)) > tolerance:
                st.problems.append(f"{name} is off by {difference} in {period}")
                return
        st.passed.append(name)

    if st.kind == "balance_sheet":
        compare("assets = equity + liabilities", "total_assets", "equity_and_liabilities")
        compare("equity + liabilities adds up", "equity_and_liabilities", "total_equity", "noncurrent_liabilities",
                "current_liabilities", optional="liabilities_held_for_sale")
        compare("current + non-current assets", "total_assets", "current_assets", "noncurrent_assets",
                optional="assets_held_for_sale")
    elif st.kind == "profit_and_loss":
        compare("total income adds up", "total_income", "revenue", "other_income",
                optional="other_operating_income")
        compare("profit before tax - tax", "profit_before_tax", "net_profit", "tax_expense")
        if not any(p.startswith("profit before") for p in st.passed):
            compare("profit before tax - tax", "profit_before_tax", "net_profit", "current_tax", "deferred_tax")
    else:
        compare("cash from operations - tax", "operating_cash_flow", "cash_from_operations", "income_taxes_paid")
        compare("three cash flow sections add up", "net_change_in_cash", "operating_cash_flow", "investing_cash_flow",
                "financing_cash_flow")
        for i, period in enumerate(periods):
            total = got.get(("cash_from_operations", period))
            if total is None or not operating:
                return
            difference = total - (sum((v[i] for v in operating), Decimal(0)) - total)
            if abs(difference) > 5:
                st.problems.append(f"operating rows are off by {difference} in {period}")
                return
        st.passed.append("operating rows add up")
