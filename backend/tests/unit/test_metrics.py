from decimal import Decimal

import pytest

from finsight_mcp.analysis import metrics as m
from finsight_mcp.analysis.anomalies import detect
from finsight_mcp.facts import make_fact


def fact(metric, period, value, currency="INR", basis="consolidated", source="filing"):
    return make_fact(company_id="x", metric=metric, value=Decimal(str(value)), currency=currency,
                     unit="crore" if currency == "INR" else "million", period=period, basis=basis, source=source,
                     source_ref="doc:1")


def facts(**by_metric):
    """revenue=(old, new) for FY2022 and FY2023"""
    return m.index([fact(k, p, v) for k, pair in by_metric.items() for p, v in zip(("FY2022", "FY2023"), pair, strict=True)])


def value(calcs, metric):
    return next(c for c in calcs if c.metric == metric).value


def test_known_answers():
    f = facts(revenue=(1000, 1200), net_profit=(100, 150), operating_cash_flow=(110, 90), capex=(-20, -30),
              trade_receivables=(200, 240), current_assets=(500, 600), current_liabilities=(250, 240),
              total_equity=(400, 500), total_assets=(800, 1000), profit_before_tax=(130, 200), finance_cost=(10, 20),
              other_income=(5, 10), lease_liabilities=(40, 100), change_payables=(30, -10))
    got = m.calculate(f, "FY2023")
    expected = {"revenue_growth": "20.0", "net_profit_growth": "50.0", "operating_cash_flow_growth": "-18.2",
                "operating_margin": "17.5", "net_margin": "12.5", "free_cash_flow": "60", "cash_conversion": "0.600",
                "receivable_days": "73", "current_ratio": "2.50", "interest_coverage": "11.0", "return_on_equity": "30.0",
                "return_on_capital_employed": "28.9", "debt_to_equity": "0.20", "change_payables_effect": "-40"}
    assert {k: value(got, k) for k in expected} == expected
    growth = next(c for c in got if c.metric == "revenue_growth")
    assert growth.formula and len(growth.input_ids) == 2


def test_cagr():
    f = m.index([fact("revenue", "FY2020", 100), fact("revenue", "FY2022", 121)])
    assert m.cagr(f, "revenue", "FY2020", "FY2022").value == "10.0"
    assert m.cagr(f, "revenue", "FY2021", "FY2022") is None


def test_zero_and_missing_inputs_are_not_available():
    zero = m.growth(facts(revenue=(0, 5)), "revenue", "FY2023")
    assert zero.value is None and "zero" in zero.warning
    alone = m.index([fact("revenue", "FY2023", 5)])
    missing = m.growth(alone, "revenue", "FY2023")
    assert missing.value is None and "missing" in missing.warning


@pytest.mark.parametrize("other", [{"currency": "USD"}, {"basis": "standalone"}])
def test_mixing_currency_or_basis_is_refused(other):
    with pytest.raises(m.MixedFacts):
        m.index([fact("revenue", "FY2022", 1), fact("revenue", "FY2023", 1, **other)])


def rules(**f):
    return {a.rule for a in detect(facts(**f), "FY2023")[0]}


def test_anomaly_rules():
    assert rules(revenue=(100, 120), operating_cash_flow=(50, 40)) == {"revenue_up_cash_down"}
    assert rules(revenue=(100, 104), operating_cash_flow=(50, 40)) == set()
    assert rules(net_profit=(10, 10), operating_cash_flow=(9, 7)) == {"weak_cash_conversion"}
    assert rules(revenue=(100, 110), trade_receivables=(20, 25), unbilled_revenue=(10, 12)) == {"receivables_outgrow_revenue"}
    assert rules(revenue=(100, 100), operating_profit=(20, 25)) == {"operating_margin_move"}
    assert rules(total_equity=(100, 100), lease_liabilities=(10, 16)) == {"debt_to_equity_jump"}
