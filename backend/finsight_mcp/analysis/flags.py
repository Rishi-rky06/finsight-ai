"""The scanner's warnings for one company and year. A warning means "worth checking", not wrongdoing."""

from decimal import Decimal
from functools import lru_cache
from typing import Any

import yaml

from finsight_mcp.companies import FOLDER

# For companies that hold clients' money, these say nothing about the business.
NOT_FOR_FINANCE = ("operating_cash_flow", "cash_conversion", "trade_receivables", "inventories", "total_debt", "debt_to_equity")

Values = dict[str, Decimal]  # metric -> value, one company, one year, one source

TITLES = {
    "profit_up_cash_down": "Profit up, cash flow down",
    "revenue_up_cash_down": "Revenue up, cash flow down",
    "weak_cash_conversion": "Little profit turned into cash",
    "receivables_outgrow_revenue": "Customers' unpaid bills grew faster than sales",
    "inventory_outgrows_revenue": "Inventory grew faster than sales",
    "one_off_profit": "Profit relied on one-off items",
    "debt_jump": "Debt jumped",
    "profit_up_operations_down": "Profit up, normal business down",
    "margin_fall": "Operating margin fell",
    "lender_profit_up_income_down": "Lender's profit up, interest income down",
    "profit_fall": "Profit fell sharply",
}
# What a case asks. Code writes it, so that no model call is needed to start one.
QUESTIONS = {
    "profit_up_cash_down": "Why did {name}'s operating cash flow fall in {period} while its net profit grew?",
    "revenue_up_cash_down": "Why did {name}'s operating cash flow fall in {period} while its revenue grew?",
    "weak_cash_conversion": "Why was {name}'s operating cash flow so far below its net profit in {period}?",
    "receivables_outgrow_revenue": "Why did {name}'s receivables grow much faster than its revenue in {period}?",
    "inventory_outgrows_revenue": "Why did {name}'s inventories grow much faster than its revenue in {period}?",
    "one_off_profit": "How much of {name}'s net profit in {period} came from one-off items, and what were they?",
    "debt_jump": "Why did {name}'s debt rise so much in {period}?",
    "profit_up_operations_down": "Why did {name}'s net profit grow in {period} while its operating profit fell?",
    "margin_fall": "Why did {name}'s operating margin fall in {period}?",
    "lender_profit_up_income_down": "Why did {name}'s net profit grow in {period} while its net interest income fell?",
    "profit_fall": "Why did {name}'s net profit fall so much in {period}?",
}


@lru_cache
def limits() -> dict[str, dict[str, Any]]:
    return yaml.safe_load((FOLDER / "flags.yaml").read_text("utf-8"))


def find(v: Values) -> list[dict[str, Any]]:
    """Warnings with points, heaviest first. A rule whose figures are missing stays silent."""
    out: list[dict[str, Any]] = []
    profit, revenue, cash = v.get("net_profit_growth"), v.get("revenue_growth"), v.get("operating_cash_flow_growth")

    earned = v.get("net_margin")
    made_profit = earned is None or earned > 0
    cash_fell = f"fell {abs(cash)}%" if cash is not None and cash >= -100 else "ended below zero"

    def flag(rule: str, size: Decimal, text: str) -> None:
        """`size` is 1 at the limit and 2 at twice the limit; more than that adds nothing."""
        weight = min(Decimal(2), max(Decimal(1), size))
        out.append({"rule": rule, "title": TITLES[rule], "text": text, "points": int(limits()[rule]["points"] * weight)})

    def limit(rule: str, name: str) -> Decimal:
        return Decimal(str(limits()[rule][name]))

    if made_profit and profit is not None and cash is not None and profit > limit("profit_up_cash_down", "profit_growth_pct") \
            and cash < limit("profit_up_cash_down", "cash_growth_pct"):
        flag("profit_up_cash_down", abs(cash) / 25, f"Net profit grew {profit}% while operating cash flow {cash_fell}.")
    elif revenue is not None and cash is not None and revenue > limit("revenue_up_cash_down", "revenue_growth_pct") \
            and cash < limit("revenue_up_cash_down", "cash_growth_pct"):
        flag("revenue_up_cash_down", abs(cash) / 25, f"Revenue grew {revenue}% while operating cash flow {cash_fell}.")

    conversion, below = v.get("cash_conversion"), limit("weak_cash_conversion", "below")
    if conversion is not None and earned is not None and earned > 0 and conversion < below:
        flag("weak_cash_conversion", 1 + (below - conversion), f"Operating cash flow was only {round(conversion, 2)} times net profit."
             if conversion >= 0 else "The company reported a profit, but its operations used up cash.")

    for rule, growth, days, what in (
            ("receivables_outgrow_revenue", "trade_receivables_growth", "receivable_days", "Unpaid customer bills"),
            ("inventory_outgrows_revenue", "inventories_growth", "inventory_days", "Inventory")):
        grew, held = v.get(growth), v.get(days)
        if grew is not None and revenue is not None and held is not None and held >= limit(rule, "min_days") \
                and grew > limit(rule, "min_growth_pct") and grew - revenue > limit(rule, "over_revenue_points"):
            flag(rule, (grew - revenue) / (2 * limit(rule, "over_revenue_points")),
                 f"{what} grew {grew}% while revenue {'grew' if revenue >= 0 else 'fell'} {abs(revenue)}%.")

    share = max((x for x in (v.get("unusual_share"), v.get("discontinued_share")) if x is not None), default=None)
    if share is not None and earned is not None and earned > 0 and share > limit("one_off_profit", "share_pct"):
        source = "businesses sold or closed" if share == v.get("discontinued_share") else "items that Yahoo Finance classes as unusual"
        flag("one_off_profit", share / (2 * limit("one_off_profit", "share_pct")), f"About {share}% of profit came from {source}." if share <= 100 else f"Without {source}, there would have been a loss.")

    debt, ratio = v.get("total_debt_growth"), v.get("debt_to_equity")
    if debt is not None and ratio is not None and debt > limit("debt_jump", "growth_pct") and ratio >= limit("debt_jump", "min_debt_to_equity"):
        flag("debt_jump", debt / (2 * limit("debt_jump", "growth_pct")), f"Total debt grew {debt}%, to {ratio} times equity.")

    operating = v.get("operating_profit_growth")
    if made_profit and profit is not None and operating is not None and profit > limit("profit_up_operations_down", "profit_growth_pct") \
            and operating < limit("profit_up_operations_down", "operating_growth_pct"):
        flag("profit_up_operations_down", abs(operating) / 10, f"Net profit grew {profit}% while operating profit "
             f"{f'fell {abs(operating)}%' if operating >= -100 else 'turned into a loss'}.")

    margin = v.get("operating_margin_change")
    if margin is not None and margin < -limit("margin_fall", "margin_points"):
        flag("margin_fall", abs(margin) / (2 * limit("margin_fall", "margin_points")), f"Operating margin fell {abs(margin)} percentage points.")

    interest = v.get("net_interest_income_growth")
    if profit is not None and interest is not None and profit > limit("lender_profit_up_income_down", "profit_growth_pct") \
            and interest < limit("lender_profit_up_income_down", "income_growth_pct"):
        flag("lender_profit_up_income_down", 1 + abs(interest) / 10, f"Net profit grew {profit}% while net interest income fell {abs(interest)}%.")
    if profit is not None and profit < limit("profit_fall", "growth_pct"):
        flag("profit_fall", abs(profit) / 50, f"Net profit fell {abs(profit)}%." if made_profit else "The company made a loss, and the result was worse than the year before.")
    return sorted(out, key=lambda f: -f["points"])


def trend(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Mark each warning new, worse, better or same against the earlier list, and list the resolved ones."""
    old = {f["rule"]: f for f in before}
    marked = [{**f, "trend": "new" if f["rule"] not in old else "worse" if f["points"] > old[f["rule"]]["points"]
               else "better" if f["points"] < old[f["rule"]]["points"] else "same"} for f in after]
    now_ = {f["rule"] for f in after}
    return marked, [{**f, "trend": "resolved"} for f in before if f["rule"] not in now_]
