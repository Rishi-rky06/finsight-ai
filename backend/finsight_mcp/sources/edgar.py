"""Official annual figures from SEC EDGAR, for companies that file a 20-F."""

import json
from decimal import Decimal

from finsight.schemas import FinancialFact
from finsight_mcp.companies import Company
from finsight_mcp.documents.cache import Cache
from finsight_mcp.facts import make_fact
from finsight_mcp.web.safe_fetch import safe_fetch

CONCEPTS: dict[str, tuple[str, ...]] = {
    "revenue": ("Revenue", "RevenueFromContractsWithCustomers"),
    "net_profit": ("ProfitLoss",),
    "profit_before_tax": ("ProfitLossBeforeTax",),
    "operating_profit": ("ProfitLossFromOperatingActivities",),
    "finance_cost": ("FinanceCosts",),
    "operating_cash_flow": ("CashFlowsFromUsedInOperatingActivities",),
    "investing_cash_flow": ("CashFlowsFromUsedInInvestingActivities",),
    "financing_cash_flow": ("CashFlowsFromUsedInFinancingActivities",),
    "cash_from_operations": ("CashFlowsFromUsedInOperations",),
    "income_taxes_paid": ("IncomeTaxesPaidRefundClassifiedAsOperatingActivities",),
    "capex": ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",),
    "change_receivables": ("AdjustmentsForDecreaseIncreaseInTradeAndOtherReceivables",),
    "change_other_assets": ("AdjustmentsForDecreaseIncreaseInOtherAssets",),
    "change_payables": ("AdjustmentsForIncreaseDecreaseInTradeAccountPayable",),
    "change_payables_and_other": ("AdjustmentsForIncreaseDecreaseInTradeAndOtherPayables",),
    "change_contract_liabilities": ("AdjustmentsForIncreaseDecreaseInContractLiabilities",),
    "total_assets": ("Assets",),
    "total_equity": ("Equity",),
    "current_assets": ("CurrentAssets",),
    "current_liabilities": ("CurrentLiabilities",),
    "trade_receivables": ("CurrentTradeReceivables",),
    "borrowings": ("Borrowings",),
    "lease_liabilities": ("LeaseLiabilities",),
    "cash_and_equivalents": ("CashAndCashEquivalents",),
}
UNITS = {"INR": ("crore", Decimal(10**7)), "USD": ("million", Decimal(10**6))}


async def get_statements(company: Company, periods: list[str], cache: Cache, user_agent: str) -> list[FinancialFact]:
    if not company.sec_cik:
        return []
    key = f"edgar-{company.sec_cik}"
    data = cache.get_json("web", key)
    if data is None:
        page = await safe_fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{company.sec_cik}.json",
                                user_agent=user_agent, seconds=15)
        data = json.loads(page.content)
        cache.put_json("web", key, data)
    return parse(company, periods, data)


def parse(company: Company, periods: list[str], data: dict) -> list[FinancialFact]:
    """Prefer rupees when the company reports them, and never mix the two currencies."""
    concepts = data["facts"].get("ifrs-full", {})
    cik = int(company.sec_cik or 0)
    currency = "INR" if "INR" in concepts.get("CashFlowsFromUsedInOperatingActivities", {}).get("units", {}) else "USD"
    unit, scale = UNITS[currency]
    facts = []
    for metric, names in CONCEPTS.items():
        for period in periods:
            row = next((r for n in names if (r := _annual(concepts.get(n, {}), currency, period))), None)
            if row is None:
                continue
            value = Decimal(row["val"])
            facts.append(make_fact(
                company_id=company.id, metric=metric, value=value / scale, currency=currency, unit=unit,
                period=period, basis="consolidated", source="edgar", source_ref=f"edgar:{row['accn']}",
                reported_value=value, reported_unit=currency, label="SEC XBRL, IFRS",
                url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{row['accn'].replace('-', '')}/"))
    return facts


def _annual(concept: dict, currency: str, period: str) -> dict | None:
    """The most recently filed 20-F value for the fiscal year ending 31 March."""
    year = int(period[2:])
    rows = [r for r in concept.get("units", {}).get(currency, [])
            if r["form"].startswith("20-F") and r["end"] == f"{year}-03-31"
            and r.get("start", f"{year - 1}-04-01") == f"{year - 1}-04-01"]
    return max(rows, key=lambda r: r["filed"], default=None)
