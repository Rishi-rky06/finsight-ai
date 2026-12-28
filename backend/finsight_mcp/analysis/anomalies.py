"""Rules that notice something unexpected. Thresholds come from companies/anomalies.yaml."""

from decimal import Decimal
from functools import lru_cache

import yaml

from finsight_mcp.analysis.metrics import Facts, calculate, growth, previous
from finsight_mcp.companies import FOLDER
from finsight_mcp.results import Anomaly, Calculation


@lru_cache
def thresholds() -> dict[str, dict[str, float]]:
    return yaml.safe_load((FOLDER / "anomalies.yaml").read_text("utf-8"))


def detect(facts: Facts, period: str) -> tuple[list[Anomaly], list[Calculation]]:
    """Triggered rules for one period, and the calculations behind them."""
    if not facts:
        return [], []
    company = next(iter(facts.values())).company_id
    now_ = {c.metric: c for c in calculate(facts, period)}
    before = {c.metric: c for c in calculate(facts, previous(period))}
    limit = thresholds()
    found: list[Anomaly] = []
    used: dict[str, Calculation] = {}

    def number(source: dict[str, Calculation], metric: str) -> Decimal | None:
        c = source.get(metric)
        return Decimal(c.value) if c and c.value is not None else None

    def trigger(rule: str, message: str, *calcs: Calculation) -> None:
        used.update({c.id: c for c in calcs})
        found.append(Anomaly(rule=rule, company_id=company, period=period, message=message,
                             input_ids=[c.id for c in calcs]))

    revenue, cash = number(now_, "revenue_growth"), number(now_, "operating_cash_flow_growth")
    if revenue is not None and cash is not None and revenue > limit["revenue_up_cash_down"]["revenue_growth_pct"] and cash < 0:
        trigger("revenue_up_cash_down", "Revenue grew while operating cash flow fell",
                now_["revenue_growth"], now_["operating_cash_flow_growth"])

    conversion = number(now_, "cash_conversion")
    if conversion is not None and conversion < Decimal(str(limit["weak_cash_conversion"]["cash_conversion_below"])):
        trigger("weak_cash_conversion", "Operating cash flow is well below net profit", now_["cash_conversion"])

    receivable = growth(_with_unbilled(facts), "receivables_and_unbilled", period)
    if receivable and receivable.value and revenue is not None and \
            Decimal(receivable.value) - revenue > limit["receivables_outgrow_revenue"]["points"]:
        trigger("receivables_outgrow_revenue", "Receivables and unbilled revenue grew much faster than revenue",
                receivable, now_["revenue_growth"])

    margin, old_margin = number(now_, "operating_margin"), number(before, "operating_margin")
    if margin is not None and old_margin is not None and abs(margin - old_margin) > limit["operating_margin_move"]["points"]:
        trigger("operating_margin_move", f"Operating margin {'rose' if margin > old_margin else 'fell'} sharply",
                now_["operating_margin"], before["operating_margin"])

    debt, old_debt = number(now_, "debt_to_equity"), number(before, "debt_to_equity")
    if debt is not None and old_debt and debt > old_debt * (1 + Decimal(limit["debt_to_equity_jump"]["increase_pct"]) / 100):
        trigger("debt_to_equity_jump", "Debt to equity rose by more than half",
                now_["debt_to_equity"], before["debt_to_equity"])
    return found, list(used.values())


def _with_unbilled(facts: Facts) -> Facts:
    """Receivables plus unbilled revenue per period, only where both are on the balance sheet."""
    out: Facts = {}
    for (metric, period), fact in facts.items():
        unbilled = facts.get(("unbilled_revenue", period))
        if metric == "trade_receivables" and unbilled:
            out["receivables_and_unbilled", period] = fact.model_copy(
                update={"metric": "receivables_and_unbilled", "value": fact.value + unbilled.value})
    return out
