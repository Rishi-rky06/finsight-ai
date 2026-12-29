"""Deterministic calculations. Facts combine only when currency, unit and basis all match."""

from collections.abc import Callable, Iterable
from decimal import ROUND_HALF_UP, Decimal

from finsight.schemas import FinancialFact
from finsight_mcp.companies import is_lender
from finsight_mcp.results import Calculation


class MixedFacts(ValueError):
    pass


Facts = dict[tuple[str, str], FinancialFact]  # (metric, period) -> fact, all from one company and basis

# Cash flow statement lines that explain a change in operating cash flow. Signs are cash effects.
CASH_FLOW_LINES = (
    "cf_profit", "cf_tax_expense", "cf_depreciation", "change_receivables", "change_inventories", "change_unbilled", "change_loans",
    "change_other_assets", "change_payables", "change_other_financial_liabilities", "change_other_liabilities",
    "change_payables_and_other", "change_contract_liabilities", "income_taxes_paid",
)
# The only calculations that mean the same for a bank or insurer: deposits and loans move its cash flow,
# and it has no current assets, receivables or operating margin in the usual sense.
LENDER_METRICS = {"net_profit_change", "net_interest_income_change", "revenue_growth", "net_interest_income_growth", "net_profit_growth", "net_margin", "return_on_equity"}
# Lines whose plain difference from the year before helps to explain a change in profit or debt.
CHANGES = ("net_profit", "net_interest_income", "operating_profit", "finance_cost", "tax_expense", "unusual_items", "discontinued_profit",
           "total_debt", "cash_and_equivalents")
DEBT_LINES = ("borrowings", "borrowings_current", "borrowings_noncurrent",
              "lease_liabilities", "lease_liabilities_current", "lease_liabilities_noncurrent")


def previous(period: str) -> str:
    return f"FY{int(period[2:]) - 1}"


def check_same(facts: Iterable[FinancialFact]) -> None:
    kinds = {(f.company_id, f.currency, f.unit, f.basis) for f in facts}
    if len(kinds) > 1:
        raise MixedFacts(f"Refusing to combine facts of different kinds: {sorted(kinds)}")


def index(facts: Iterable[FinancialFact]) -> Facts:
    facts = list(facts)
    check_same(facts)
    return {(f.metric, f.period): f for f in facts}


def _rounded(value: Decimal, places: str) -> str:
    return str(value.quantize(Decimal(places), ROUND_HALF_UP))


def _result(name: str, period: str, inputs: list[FinancialFact | None], unit: str, formula: str,
            compute: Callable[..., Decimal], places: str = "0.1", warning: str | None = None) -> Calculation | None:
    """Apply `compute` to the inputs. Missing inputs or a zero denominator give value None and a warning."""
    known = [f for f in inputs if f is not None]
    if not known:
        return None
    check_same(known)
    first = known[0]
    value: str | None = None
    if len(known) < len(inputs):
        warning = "not available: an input is missing"
    else:
        try:
            value = _rounded(compute(*(f.value for f in known)), places)
        except (ZeroDivisionError, ArithmeticError):
            warning = "not available: the denominator is zero"
    return Calculation(id=f"{first.company_id}:{name}:{period}:{first.basis}:{first.currency}:{first.source}",
                       company_id=first.company_id, metric=name, period=period, basis=first.basis,
                       currency=first.currency, value=value, unit=unit, formula=formula,
                       input_ids=[f.id for f in known], warning=warning)


def growth(facts: Facts, metric: str, period: str) -> Calculation | None:
    old, new = facts.get((metric, previous(period))), facts.get((metric, period))
    return _result(f"{metric}_growth", period, [new, old], "%", f"({metric} - prior {metric}) / |prior {metric}| x 100",
                   lambda n, o: (n - o) / abs(o) * 100)


def cagr(facts: Facts, metric: str, first: str, last: str) -> Calculation | None:
    years = int(last[2:]) - int(first[2:])
    if years < 2:
        return None
    old, new = facts.get((metric, first)), facts.get((metric, last))

    def compute(n: Decimal, o: Decimal) -> Decimal:
        if o <= 0 or n <= 0:
            raise ArithmeticError
        return ((n / o) ** (Decimal(1) / years) - 1) * 100
    return _result(f"{metric}_cagr", last, [new, old], "%",
                   f"(({metric} {last} / {metric} {first}) ^ (1/{years}) - 1) x 100", compute)


def change(facts: Facts, metric: str, period: str) -> Calculation | None:
    """How much more (or less) cash a statement line gave than the year before."""
    old, new = facts.get((metric, previous(period))), facts.get((metric, period))
    if not old or not new:
        return None
    return _result(f"{metric}_effect", period, [new, old], new.unit,
                   f"{metric} - prior year {metric}; negative means less cash than the year before",
                   lambda n, o: n - o, "1")


def difference(facts: Facts, metric: str, period: str) -> Calculation | None:
    old, new = facts.get((metric, previous(period))), facts.get((metric, period))
    if not old or not new:
        return None
    return _result(f"{metric}_change", period, [new, old], new.unit, f"{metric} - prior year {metric}", lambda n, o: n - o, "1")


def margin_change(facts: Facts, period: str) -> Calculation | None:
    """Percentage points, from operating profit given directly."""
    names = [("operating_profit", period), ("revenue", period), ("operating_profit", previous(period)), ("revenue", previous(period))]
    inputs = [facts.get(n) for n in names]
    if None in inputs:
        return None
    return _result("operating_margin_change", period, inputs, "points", "operating margin - prior year operating margin, in percentage points",
                   lambda p, r, op, or_: p / r * 100 - op / or_ * 100)


def operating_profit(facts: Facts, period: str) -> list[FinancialFact | None]:
    return [facts.get((m, period)) for m in ("profit_before_tax", "finance_cost", "other_income")]


def operating_margin(facts: Facts, period: str) -> Calculation | None:
    revenue = facts.get(("revenue", period))
    direct = facts.get(("operating_profit", period))
    if direct:
        return _result("operating_margin", period, [direct, revenue], "%", "operating profit / revenue x 100",
                       lambda p, r: p / r * 100)
    return _result("operating_margin", period, [*operating_profit(facts, period), revenue], "%",
                   "(profit before tax + finance cost - other income) / revenue x 100",
                   lambda pbt, fin, other, r: (pbt + fin - other) / r * 100)


def calculate(facts: Facts, period: str) -> list[Calculation]:
    """Every metric whose inputs exist for this period."""
    def f(metric: str) -> FinancialFact | None:
        return facts.get((metric, period))

    out: list[Calculation | None] = [growth(facts, m, period) for m in (
        "revenue", "net_interest_income", "net_profit", "operating_cash_flow", "trade_receivables",
        "operating_profit", "inventories", "total_debt")]
    out += [
        operating_margin(facts, period),
        _result("net_margin", period, [f("net_profit"), f("revenue")], "%", "net profit / revenue x 100",
                lambda p, r: p / r * 100),
        _result("free_cash_flow", period, [f("operating_cash_flow"), f("capex")], _unit(facts),
                "operating cash flow - capital expenditure", lambda o, c: o - abs(c), "1"),
        _result("cash_conversion", period, [f("operating_cash_flow"), f("net_profit")], "x",
                "operating cash flow / net profit", lambda o, p: o / p, "0.001"),
        _result("receivable_days", period, [f("trade_receivables"), f("revenue")], "days",
                "trade receivables at year end / revenue x 365", lambda t, r: t / r * 365, "1"),
        _result("inventory_days", period, [f("inventories"), f("revenue")], "days",
                "inventories at year end / revenue x 365", lambda i, r: i / r * 365, "1") if f("inventories") else None,
        _result("unusual_share", period, [f("unusual_items"), f("profit_before_tax")], "%",
                "unusual items / profit before tax x 100", lambda u, p: u / p * 100) if f("unusual_items") else None,
        _result("discontinued_share", period, [f("discontinued_profit"), f("net_profit")], "%",
                "profit from discontinued operations / net profit x 100", lambda d, p: d / p * 100) if f("discontinued_profit") else None,
        margin_change(facts, period),
        _result("current_ratio", period, [f("current_assets"), f("current_liabilities")], "x",
                "current assets / current liabilities", lambda a, b: a / b, "0.01"),
        _result("interest_coverage", period, [f("profit_before_tax"), f("finance_cost")], "x",
                "(profit before tax + finance cost) / finance cost", lambda p, c: (p + c) / c, "0.1"),
        _result("return_on_equity", period, [f("net_profit"), f("total_equity")], "%",
                "net profit / closing total equity x 100", lambda p, e: p / e * 100),
        _result("return_on_capital_employed", period,
                [f("profit_before_tax"), f("finance_cost"), f("total_assets"), f("current_liabilities")], "%",
                "(profit before tax + finance cost) / (total assets - current liabilities) x 100",
                lambda p, c, a, lb: (p + c) / (a - lb) * 100),
        debt_to_equity(facts, period),
    ]
    out += [change(facts, m, period) for m in ("operating_cash_flow", *CASH_FLOW_LINES)]
    out += [difference(facts, m, period) for m in CHANGES]
    lender = bool(facts) and is_lender(next(iter(facts.values())).company_id)
    return [c for c in out if c is not None and (not lender or c.metric in LENDER_METRICS)]


def debt_to_equity(facts: Facts, period: str) -> Calculation | None:
    equity = facts.get(("total_equity", period))
    total = facts.get(("total_debt", period))
    if total:
        return _result("debt_to_equity", period, [equity, total], "x", "total debt, leases included / total equity",
                       lambda e, d: d / e, "0.01")
    debts = [f for m in DEBT_LINES if (f := facts.get((m, period)))]
    if not debts or debts[0].source == "yahoo":  # leases alone would hide the borrowings of most companies
        return None
    warning = None if any(f.metric.startswith("borrowings") for f in debts) else \
        "no borrowings line found; debt is lease liabilities only"
    return _result("debt_to_equity", period, [equity, *debts], "x", "(borrowings + lease liabilities) / total equity",
                   lambda e, *d: sum(d, Decimal(0)) / e, "0.01", warning=warning)


def _unit(facts: Facts) -> str:
    return next(iter(facts.values())).unit if facts else ""
