"""Quick, unofficial figures from Yahoo Finance. Never treated as verified."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pandas
import yfinance

from finsight.schemas import FinancialFact
from finsight_mcp.companies import Company
from finsight_mcp.facts import make_fact
from finsight_mcp.sources.edgar import UNITS

ROWS: dict[str, tuple[str, str]] = {
    "revenue": ("income", "Total Revenue"),
    "net_interest_income": ("income", "Net Interest Income"),
    "net_profit": ("income", "Net Income Including Noncontrolling Interests"),
    "profit_before_tax": ("income", "Pretax Income"),
    "operating_profit": ("income", "Operating Income"),
    "finance_cost": ("income", "Interest Expense"),
    "operating_cash_flow": ("cash", "Operating Cash Flow"),
    "investing_cash_flow": ("cash", "Investing Cash Flow"),
    "financing_cash_flow": ("cash", "Financing Cash Flow"),
    "capex": ("cash", "Capital Expenditure"),
    "income_taxes_paid": ("cash", "Taxes Refund Paid"),
    "change_receivables": ("cash", "Change In Receivables"),
    "change_payables": ("cash", "Change In Payable"),
    "total_assets": ("balance", "Total Assets"),
    "total_equity": ("balance", "Total Equity Gross Minority Interest"),
    "current_assets": ("balance", "Current Assets"),
    "current_liabilities": ("balance", "Current Liabilities"),
    "tax_expense": ("income", "Tax Provision"),
    "unusual_items": ("income", "Total Unusual Items"),
    "discontinued_profit": ("income", "Net Income Discontinuous Operations"),
    "change_inventories": ("cash", "Change In Inventory"),
    "inventories": ("balance", "Inventory"),
    "trade_receivables": ("balance", "Accounts Receivable"),
    "cash_and_equivalents": ("balance", "Cash And Cash Equivalents"),
    "total_debt": ("balance", "Total Debt"),
    "lease_liabilities": ("balance", "Capital Lease Obligations"),
}


ROWS_CHANGED = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)  # figures stored before this lack some of the rows above


async def get_statements(company: Company, periods: list[str]) -> list[FinancialFact]:
    symbol = company.tickers["yahoo"]
    return parse(company, periods, await asyncio.to_thread(_download, symbol))


def _download(symbol: str) -> dict[str, Any]:
    ticker = yfinance.Ticker(symbol)
    return {"currency": ticker.info.get("financialCurrency"), "income": ticker.income_stmt,
            "cash": ticker.cashflow, "balance": ticker.balance_sheet}


def _with_revenue(income: Any) -> Any:
    """Yahoo leaves "Total Revenue" empty for some companies or years and gives "Operating Revenue" instead.

    That fills the hole only if the two agree wherever both are given."""
    if income is None or "Operating Revenue" not in income.index:
        return income
    other = income.loc["Operating Revenue"]
    if "Total Revenue" not in income.index:
        return pandas.concat([income, other.to_frame("Total Revenue").T])
    total = income.loc["Total Revenue"]
    both = total.notna() & other.notna()
    if ((total[both] - other[both]).abs() > 0.001 * total[both].abs()).any():
        return income
    income = income.copy()
    income.loc["Total Revenue"] = total.fillna(other)
    return income


def parse(company: Company, periods: list[str], data: dict[str, Any]) -> list[FinancialFact]:
    """`financialCurrency` is the statement currency; the price currency can differ (INFY.NS)."""
    currency = data["currency"]
    if currency not in UNITS:
        raise ValueError(f"Yahoo gave no usable statement currency for {company.id}")
    unit, scale = UNITS[currency]
    symbol, facts = company.tickers["yahoo"], []
    data = {**data, "income": _with_revenue(data["income"])}
    for metric, (table, row) in ROWS.items():
        if metric == "net_interest_income" and (not company.lender or company.insurer):
            continue
        if metric in ("revenue", "total_debt") and company.lender:
            continue  # Yahoo's revenue is after interest paid, unlike the reported one; deposits are not debt
        frame = data[table]
        if frame is None or row not in frame.index:
            continue
        for column in frame.columns:
            period = f"FY{column.year}"
            value = frame.at[row, column]
            if column.month != 3 or period not in periods or value != value:  # NaN is not equal to itself
                continue
            facts.append(make_fact(
                company_id=company.id, metric=metric, value=Decimal(str(value)) / scale, currency=currency, unit=unit,
                period=period, basis="unknown", source="yahoo", source_ref=f"yahoo:{symbol}",
                reported_value=Decimal(str(value)), reported_unit=currency, label=row,
                url=f"https://finance.yahoo.com/quote/{symbol}/financials"))
    return facts
