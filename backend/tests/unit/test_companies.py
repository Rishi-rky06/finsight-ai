import pandas as pd
import pytest

from finsight_mcp.analysis import metrics
from finsight_mcp.companies import load_companies
from finsight_mcp.documents.discovery import guess_report, verify_report
from finsight_mcp.names import find_company, named_companies, suggest
from finsight_mcp.sources import yahoo


def test_every_company_can_be_used():
    companies = load_companies()
    assert len(companies) > 200
    assert len({c.tickers["yahoo"] for c in companies.values()}) == len(companies)
    for c in companies.values():
        assert c.name and c.domains and find_company(c.tickers["nse"]) == c


@pytest.mark.parametrize("question, ids", [
    ("Compare SBI Life and SBI", ["sbilife", "sbin"]),
    ("State Bank of India vs Bank of India", ["sbin", "bankindia"]),
    ("Why did L&T's margin fall?", ["lt"]),
    ("overview of m&m", ["mm"]),
    ("How did Zomato do?", ["eternal"]),
    ("Dr. Reddy\u2019s profit", ["drreddy"]),
    ("a persistent fall at Titan", ["titan"]),
    ("Did Persistent grow?", ["persistent"]),
    ("Indian Bank profit, not oil or sail", ["indianb"]),
    ("Which is the largest indian bank?", []),
    ("stocks listed on the BSE", [])])
def test_companies_named_in_a_question(question, ids):
    assert named_companies(question) == ids


@pytest.mark.parametrize("question, says", [
    ("Overview of Reliance Power for FY2025", "Reliance Power is not covered"),
    ("overview of reliance power", "reliance power is not covered"),
    ("Reliance Naval profit", "Reliance Naval is not covered"),
    ("ICICI Securities profit in FY2024", "ICICI Securities is not covered"),
    ("Compare TCS and Nestle India in FY2025", "Nestle India is not covered"),
    ("Compare Zoho and TCS", "Zoho is not covered"),
    ("compare tcs and zerodha", "zerodha is not covered"),
    ("Compare TCS, Infosys and Kaynes Technology", "Kaynes Technology is not covered"),
    ("South Indian Bank profit", "South Indian Bank is not covered")])
def test_a_company_that_is_not_covered_is_named_not_dropped(question, says):
    with pytest.raises(ValueError, match=says):
        named_companies(question)


@pytest.mark.parametrize("question, ids", [
    ("Infosys Operating Cash Flow and Revenue FY2023", ["infosys"]),
    ("How did the Reserve Bank of India's rates affect HDFC Bank?", ["hdfcbank"]),
    ("Did Infosys grow in Europe and America?", ["infosys"]),
    ("I think Tata Steel's recovery is real. Try to prove me wrong", ["tatasteel"]),
    ("Is ITC\u2019s FY2025 profit jump from its normal business or a one-off?", ["itc"]),
    ("TCS, INFOSYS AND WIPRO REVENUE", ["tcs", "infosys", "wipro"]),
    ("Did Titan promise to cut debt?", ["titan"])])
def test_ordinary_words_next_to_a_name_do_not_refuse_it(question, ids):
    assert named_companies(question) == ids


def test_an_ambiguous_name_is_not_guessed():
    with pytest.raises(ValueError, match="Say which one"):
        named_companies("Tata Motors profit")
    assert named_companies("Tata Motors Passenger Vehicles profit") == ["tmpv"]
    assert "Reliance" in suggest("relience")
    assert "Did you mean" not in suggest("Give an overview of Nestle India") + suggest("Overview of IDBI Bank")


@pytest.mark.parametrize("url, period", [
    ("https://x.in/a/RIL-Integrated-Annual-Report-2023-24.pdf", "FY2024"),
    ("https://x.in/integrated-report-and-annual-accounts-fy2023-24.pdf", "FY2024"),
    ("https://x.in/ITC-Report-and-Accounts-2024.pdf", "FY2024"),
    ("https://x.in/up/AnnualRep/FY2024AnnualRepL&T%20Integrated%20Annual%20Report%202023-2024.pdf", "FY2024"),
    ("https://x.in/annual-reports-subsidiaries-2023-24/hdfc-ergo-annual-report-fy-2023-2024.pdf", None),
    ("https://x.in/annual-return-in-form-mgt-7-fy-2023-24.pdf", None),
    ("https://x.in/Sun-Pharma-Sustainability-Report-FY-2023-24.pdf", None),
    ("https://x.in/annual-report-2023-24/index.html", None)])
def test_report_names_found_by_a_search(url, period):
    assert guess_report(url, "") == period


def test_a_found_report_must_be_the_right_company_and_year():
    titan = find_company("TITAN")
    pages = [{"text": "Titan Company Limited for the year ended March 31, 2024"}] * 50
    verify_report(titan, "FY2024", pages)
    with pytest.raises(ValueError, match="FY2023"):
        verify_report(titan, "FY2023", pages)
    with pytest.raises(ValueError, match="does not look like a report of"):
        verify_report(find_company("ITC"), "FY2024", pages)
    with pytest.raises(ValueError, match="too short"):
        verify_report(titan, "FY2024", pages[:20])


def frame(rows):
    return pd.DataFrame({pd.Timestamp(f"{y}-03-31"): {k: v[i] for k, v in rows.items()} for i, y in enumerate((2023, 2024))})


def made_up(income):
    return {"currency": "INR", "income": frame(income), "cash": frame({"Operating Cash Flow": (5e10, -9e10)}),
            "balance": frame({"Total Equity Gross Minority Interest": (9e11, 1e12)})}


def test_a_bank_gets_no_cash_flow_or_margin_ratios():
    data = made_up({"Total Revenue": (1e11, 9e11), "Net Interest Income": (1e11, 2e11), "Net Income Including Noncontrolling Interests": (4e10, 5e10)})
    facts = metrics.index(yahoo.parse(find_company("HDFC Bank"), ["FY2023", "FY2024"], data))
    found = {c.metric: c.value for c in metrics.calculate(facts, "FY2024") if c.value}
    assert found == {"net_interest_income_growth": "100.0", "net_profit_growth": "25.0", "return_on_equity": "5.0",
                     "net_interest_income_change": "10000", "net_profit_change": "1000"}


def test_missing_total_revenue_is_filled_only_when_the_two_rows_agree():
    def revenue(total, operating):
        facts = yahoo.parse(find_company("TITAN"), ["FY2023", "FY2024"],
                            made_up({"Total Revenue": total, "Operating Revenue": operating}))
        return {f.period: int(f.value) for f in facts if f.metric == "revenue"}
    gap = float("nan")
    assert revenue((1e11, gap), (1e11, 2e11)) == {"FY2023": 10000, "FY2024": 20000}
    assert revenue((1e11, gap), (3e11, 2e11)) == {"FY2023": 10000}


def test_debt_to_equity_uses_all_debt_not_only_leases():
    def ratio(**rows):
        data = made_up({"Total Revenue": (1e11, 2e11)})
        data["balance"] = frame({"Total Equity Gross Minority Interest": (1e12, 1e12), "Capital Lease Obligations": (2e10, 2e10), **rows})
        facts = metrics.index(yahoo.parse(find_company("RELIANCE"), ["FY2023", "FY2024"], data))
        return {c.metric: c.value for c in metrics.calculate(facts, "FY2024")}.get("debt_to_equity")
    assert ratio(**{"Total Debt": (3e11, 4e11)}) == "0.40"
    assert ratio() is None
