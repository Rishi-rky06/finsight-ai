from decimal import Decimal

import pytest

from finsight.evidence import explanations
from finsight.questions import sort_question
from finsight.scan import changes, ranked, read_company
from finsight_mcp.analysis import flags


def rules(**values):
    return {f["rule"]: f for f in flags.find({k: Decimal(str(v)) for k, v in values.items()})}


HEALTHY = {"net_profit_growth": 12, "revenue_growth": 10, "operating_cash_flow_growth": 11, "cash_conversion": 1.1, "net_margin": 15,
           "trade_receivables_growth": 9, "receivable_days": 60, "inventories_growth": 12, "inventory_days": 50, "total_debt_growth": 5,
           "debt_to_equity": 0.4, "operating_profit_growth": 13, "operating_margin_change": 0.4, "unusual_share": 2}


def test_a_healthy_company_gets_no_warning():
    assert rules(**HEALTHY) == {} == rules()


@pytest.mark.parametrize("change, rule, words", [
    ({"operating_cash_flow_growth": -30}, "profit_up_cash_down", "fell 30%"),
    ({"operating_cash_flow_growth": -130}, "profit_up_cash_down", "ended below zero"),
    ({"operating_cash_flow_growth": -30, "net_profit_growth": 1}, "revenue_up_cash_down", "Revenue grew 10%"),
    ({"cash_conversion": 0.2}, "weak_cash_conversion", "0.20 times"),
    ({"cash_conversion": -0.2}, "weak_cash_conversion", "used up cash"),
    ({"trade_receivables_growth": 40}, "receivables_outgrow_revenue", "40%"),
    ({"inventories_growth": 60}, "inventory_outgrows_revenue", "60%"),
    ({"discontinued_share": 43}, "one_off_profit", "sold or closed"),
    ({"total_debt_growth": 90, "debt_to_equity": 1.2}, "debt_jump", "1.2 times equity"),
    ({"operating_profit_growth": -8}, "profit_up_operations_down", "operating profit fell 8%"),
    ({"operating_margin_change": -5}, "margin_fall", "5 percentage points"),
    ({"net_profit_growth": -60}, "profit_fall", "fell 60%"),
    ({"net_profit_growth": -60, "net_margin": -3}, "profit_fall", "loss")])
def test_each_rule_fires_alone(change, rule, words):
    found = rules(**{**HEALTHY, **change})
    assert set(found) == {rule} and words in found[rule]["text"]


def test_small_bases_and_losses_are_not_called_growth():
    assert "receivables_outgrow_revenue" not in rules(**{**HEALTHY, "trade_receivables_growth": 90, "receivable_days": 3})
    assert "receivables_outgrow_revenue" not in rules(**{**HEALTHY, "trade_receivables_growth": 1, "revenue_growth": -56})
    assert "debt_jump" not in rules(**{**HEALTHY, "total_debt_growth": 90, "debt_to_equity": 0.05})
    assert "profit_up_cash_down" not in rules(**{**HEALTHY, "net_margin": -4, "operating_cash_flow_growth": -50})


def test_trend_and_changes_between_scans():
    def warning(rule, points):
        return {"rule": rule, "title": rule, "text": "", "points": points}
    marked, resolved = flags.trend([warning("a", 10), warning("b", 20), warning("c", 5)], [warning("a", 15), warning("b", 20), warning("d", 5)])
    assert {f["rule"]: f["trend"] for f in [*marked, *resolved]} == {"a": "worse", "b": "same", "d": "new", "c": "resolved"}
    earlier = {"rows": {"titan": {"years": {"FY2025": {"flags": [warning("a", 10)]}}}}}
    assert changes(earlier, "titan", "FY2025", [warning("a", 10)]) == []
    assert changes(earlier, "titan", "FY2025", [warning("a", 10), warning("b", 1)]) == ["New since the last scan: b"]
    assert "new since the last scan" in changes(earlier, "titan", "FY2026", [])[0]
    assert changes(None, "titan", "FY2025", []) == []


def test_a_scan_row_uses_one_source_only():
    def calc(metric, period, value, source):
        return {"id": f"titan:{metric}:{period}:unknown:INR:{source}", "metric": metric, "period": period, "value": value}
    data = {"calculations": [calc("revenue_growth", "FY2025", "10.0", "yahoo"), calc("net_profit_growth", "FY2025", "8.0", "yahoo"),
                             calc("operating_cash_flow_growth", "FY2025", "-40.0", "yahoo"), calc("revenue_growth", "FY2025", "99.0", "filing")]}
    row = read_company(data, ["FY2024", "FY2025"])
    assert row["source"] == "yahoo" and row["years"]["FY2025"]["values"]["revenue_growth"] == "10.0"
    assert read_company(data, ["FY2025"], finance=True)["years"]["FY2025"]["flags"] == []
    found = ranked({"rows": {"titan": row}}, None, "FY2025")
    assert found[0]["name"] == "Titan Company Limited" and found[0]["flags"][0]["trend"] == "new"


@pytest.mark.parametrize("question, kind, filters", [
    ("Which companies' profits are growing while their cash flow is falling?", "find", {"rule": "profit_up_cash_down,weak_cash_conversion"}),
    ("Show me the 10 most unusual companies in FY2025", "find", {"period": "FY2025", "limit": "10"}),
    ("Which auto companies have fast-rising debt?", "find", {"rule": "debt_jump", "industry": "Auto"}),
    ("Which companies' customers seem to be paying more slowly each year?", "find", {"rule": "receivables_outgrow_revenue"}),
    ("Which old warnings have been resolved, and which got worse?", "find", {"trend": "resolved,worse"}),
    ("Scan all 220 companies and investigate the 5 most suspicious", "scan", {}),
    ("Investigate Titan and tell me what looks odd", "investigate", {}),
    ("Is ITC's FY2025 profit jump from its normal business or a one-off?", "reasons", {}),
    ("I think Tata Steel's recovery is real. Try to prove me wrong", "challenge", {}),
    ("What evidence goes against the idea that Airtel's finances are getting stronger?", "challenge", {}),
    ("What did Tata Motors Passenger Vehicles say about cutting debt in FY2023, and did it happen?", "promises", {}),
    ("Which of Infosys's FY2023 plans were never mentioned again?", "promises", {}),
    ("Watch Titan, ITC, Reliance and TCS", "watch", {}),
    ("Stop watching Titan", "unwatch", {}),
    ("What changed in Titan's case since last time?", "company", {}),
    ("Why did Infosys's operating cash flow fall in FY2023 while revenue grew?", "research", {}),
    ("Give an overview of TCS for FY2023", "research", {}),
    ("What did Infosys say about working capital in FY2023?", "research", {})])
def test_what_kind_of_job_a_question_is(question, kind, filters):
    job = sort_question(question, [])
    assert (job.kind, job.filters) == (kind, filters)
    assert kind != "scan" or job.investigate == 5


def record(ref, metric, value, period="FY2025", kind="calculation"):
    base = {"ref": ref, "kind": kind, "metric": metric, "period": period, "value": str(value), "company_id": "titan", "currency": "INR",
            "unit": "crore", "stale": False, "source": "yahoo" if kind == "fact" else "calculation", "authority": 1, "basis": "unknown"}
    return base if kind == "fact" else {**base, "input_ids": ["F1"]}


def evidence(**changes_):
    rows = [record("F1", "revenue", 100, kind="fact"), record("F2", "net_profit", 10, kind="fact"),
            *(record(f"C{n}", m, v) for n, (m, v) in enumerate(changes_.items(), start=1))]
    return {r["ref"]: r for r in rows}


def verdicts(question, **changes_):
    return {t["name"]: t["verdict"] for t in explanations.test(question, evidence(**changes_), ["FY2024", "FY2025"])}


def test_explanations_for_a_fall_in_cash():
    found = verdicts("Why did cash flow fall while profit grew?", operating_cash_flow_effect=-100, change_inventories_effect=-80,
                     change_receivables_effect=30, income_taxes_paid_effect=-10)
    assert found == {"More money was tied up in inventory": explanations.FITS, "More tax was paid": explanations.SMALL,
                     "Customers paid more slowly": explanations.OUT, "Suppliers were paid sooner": explanations.UNKNOWN,
                     "Profit was lower": explanations.UNKNOWN}


def test_explanations_for_a_jump_in_profit_find_the_one_off():
    found = verdicts("Is the profit jump from its normal business or a one-off?", net_profit_change=100, operating_profit_change=4,
                     discontinued_profit_change=98, tax_expense_change=20)
    assert found["A business was sold or closed at a gain"] == explanations.FITS
    assert found["The normal business earned more"] == explanations.OUT == found["Tax was lower"]


def test_an_opinion_gets_the_evidence_against_it_first():
    signals = dict(revenue_growth=-5, operating_profit_growth=20, total_debt_growth=30)
    good = explanations.test("I think the recovery is real. Prove me wrong", evidence(**signals), ["FY2025"])
    assert [t["verdict"] for t in good] == [explanations.AGAINST, explanations.AGAINST, explanations.FOR]
    bad = explanations.test("I think this company is weak. Prove me wrong", evidence(**signals), ["FY2025"])
    assert [t["verdict"] for t in bad] == [explanations.AGAINST, explanations.FOR, explanations.FOR]
