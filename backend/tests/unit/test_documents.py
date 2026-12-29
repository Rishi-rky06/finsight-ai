"""Reading, ranking and searching filings. The PDFs are single pages cut from the real filings."""

from decimal import Decimal
from pathlib import Path

import pytest

from finsight_mcp.companies import get_company
from finsight_mcp.documents import discovery, ranking
from finsight_mcp.documents.extract import extract_pdf, join_split_figure, trailing_numbers
from finsight_mcp.documents.search import search
from finsight_mcp.documents.tables import number, read_statements, row_label
from finsight_mcp.results import DocumentRef

PAGES = Path(__file__).resolve().parents[1] / "data" / "pages"


def load(name):
    return extract_pdf((PAGES / f"{name}.pdf").read_bytes())


def statement(name, basis="unknown"):
    (s,) = read_statements(load(name)["pages"], basis)
    return s, {(f.metric, f.period): f.value for f in s.figures}


def test_infosys_consolidated_cash_flow():
    s, got = statement("infosys_fy2023_cash_flow")
    assert (s.basis, s.unit, s.currency, s.ok) == ("consolidated", "crore", "INR", True)
    assert got["operating_cash_flow", "FY2023"] == 22467
    assert got["operating_cash_flow", "FY2022"] == 23885
    assert (got["change_payables", "FY2023"], got["change_payables", "FY2022"]) == (-279, 1489)
    assert (got["change_receivables", "FY2023"], got["change_receivables", "FY2022"]) == (-7076, -7937)
    assert "operating rows add up" in s.passed


def test_infosys_standalone_cash_flow_keeps_its_basis():
    s, got = statement("infosys_fy2023_standalone_cash_flow", "standalone")
    assert (s.basis, s.ok, got["operating_cash_flow", "FY2023"]) == ("standalone", True, 19169)


def test_profit_and_loss_and_balance_sheet():
    s, got = statement("infosys_fy2023_profit_and_loss")
    assert s.ok and got["revenue", "FY2023"] == 146767 and got["net_profit", "FY2023"] == 24108
    s, got = statement("infosys_fy2023_balance_sheet")
    assert s.ok and got["total_assets", "FY2023"] == 125816 and got["trade_receivables", "FY2022"] == 22698


def test_split_figures_in_tcs_report_are_joined():
    s, got = statement("tcs_fy2026_balance_sheet")
    assert s.ok and got["current_assets", "FY2026"] == 135705


def test_wrapped_wipro_layout_is_refused_not_misread():
    assert not any(s.ok for s in read_statements(load("wipro_fy2026_cash_flow")["pages"]))


def test_a_statement_that_does_not_add_up_is_refused():
    pages = load("infosys_fy2023_cash_flow")["pages"]
    for p in pages:
        p["rows"] = [r.replace("22,467", "22,967") for r in p["rows"]]
    (s,) = read_statements(pages)
    assert not s.ok and s.problems


MADE_UP_CASH_FLOW = """Consolidated Statement of Cash Flows
for the year ended March 31, 2024
(in crore)
March 31, 2024 March 31, 2023
A. Cash flows from operating activities
Profit before tax 100 90
Depreciation expense 20 10
Finance costs 5 25 5 15
\x07Operating profit before working capital changes 125 105
Inventories (30) (10)
Trade receivables (10) 5
(40) (5)
Cash generated from operations before tax 85 100
Direct taxes paid (net of refund) (25) (20)
Net cash from operating activities (A) 60 80
B. Cash flows from investing activities
Net cash used in investing activities (B) (30) (50)
C. Cash flows from financing activities
Net cash used in financing activities (C) (10) (20)
Increase/ (decrease) in cash and cash equivalents (A+B+C) 20 10"""
MADE_UP_BALANCE_SHEET = """Consolidated Balance Sheet
as at March 31, 2024
(in crore)
March 31, 2024 March 31, 2023
I. Non-current assets
Property, plant and equipment 3 F165 500 400
Total non-current assets 500 400
II. Current assets
(a) Inventories 14 F190 90 60
Total current assets 90 60
III. Assets held for sale 10 40
IV. Total assets (I + II + III) 600 500
Total equity 400 300
Total non-current liabilities 100 120
Total current liabilities 93 70
Liabilities associated with assets held for sale 7 10
Total equity and liabilities 600 500"""


def made_up(text):
    (s,) = read_statements([{"n": 1, "rows": text.splitlines()}])
    return s, {(f.metric, f.period): f.value for f in s.figures}


def test_other_company_layouts_are_read():
    s, got = made_up(MADE_UP_CASH_FLOW)
    assert s.ok and "operating rows add up" in s.passed
    assert (got["change_inventories", "FY2024"], got["operating_cash_flow", "FY2023"], got["income_taxes_paid", "FY2024"]) == (-30, 80, -25)
    s, got = made_up(MADE_UP_BALANCE_SHEET)
    assert s.ok and len(s.passed) == 3 and got["total_assets", "FY2024"] == 600


@pytest.mark.parametrize("text, right, wrong", [
    (MADE_UP_CASH_FLOW, "Inventories (30) (10)", "Inventories (70) (10)"), (MADE_UP_CASH_FLOW, "(40) (5)", "(60) (5)"),
    (MADE_UP_BALANCE_SHEET, "held for sale 10 40", "held for sale 30 40"), (MADE_UP_BALANCE_SHEET, "liabilities 93 70", "liabilities 63 70")])
def test_a_wrong_figure_in_any_of_them_is_still_refused(text, right, wrong):
    assert right in text
    s, _ = made_up(text.replace(right, wrong, 1))
    assert not s.ok and s.problems


def test_number_formats():
    assert [number(t) for t in ("(279)", "1,46,767", "—", "0.5")] == [-279, 146767, 0, Decimal("0.5")]
    assert trailing_numbers("Depreciation 2.2, 2.4.2 and 2.21 4,225 3,476")[-2:] == ["4,225", "3,476"]
    assert row_label("Depreciation and amortization 2.2, 2.4.2 and 2.21 4,225 3,476") == "depreciation and amortization"
    assert join_split_figure("1, 35, 7 05") == "1,35,705"
    assert join_split_figure("28, 30") == "28, 30"


def test_broken_pdf_is_refused():
    with pytest.raises(ValueError):
        extract_pdf(b"<html>not a pdf")
    with pytest.raises(ValueError):
        extract_pdf(b"%PDF-1.7 truncated")


def test_search_finds_the_commentary_page():
    docs = {n: load(n) for n in ("infosys_ar_fy2023_p73", "infosys_ar_fy2023_p77", "infosys_fy2023_profit_and_loss")}
    top = search(docs, "Why did operating cash flow fall?")[0]
    assert top.document_id == "infosys_ar_fy2023_p77" and "outflow in working capital" in " ".join(top.text.split())
    assert search(docs, "days sales outstanding collection")[0].document_id == "infosys_ar_fy2023_p73"
    assert search(docs, "zzzz") == []


@pytest.mark.parametrize("url,text,expected", [
    ("https://x/annual/documents/infosys-ar-23.pdf", "", ("annual_report", "FY2023")),
    ("https://x/2022-2023/integrated-annual-report-2022-23.pdf", "", ("annual_report", "FY2023")),
    ("https://x/annual-report-2022-2023.pdf", "", ("annual_report", "FY2023")),
    ("https://x/form20f/documents/form20f-2023.pdf", "", ("form_20f", "FY2023")),
    ("https://x/2025-2026/20-f-fy25-26.pdf", "20-F (PDF)", ("form_20f", "FY2026")),
    ("https://x/2022-2023/annual-return-2022-23.pdf", "", (None, "FY2023")),
    ("https://x/consolidated/consol-fy23-annual-finstatement.pdf", "", ("financial_statements", "FY2023")),
])
def test_type_and_period_guesses(url, text, expected):
    assert (discovery.guess_type(url, text), discovery.guess_period(url, text)) == expected


def test_links_off_the_company_domain_are_ignored():
    html = '<a href="/a/infosys-ar-23.pdf">PDF</a><a href="https://evil.example/infosys-ar-24.pdf">x</a>'
    docs = discovery.parse_links(get_company("infosys"), "https://www.infosys.com/i.html", html)
    assert [d.id for d in docs] == ["infosys-ar-fy2023"]


def doc(period, doc_type="annual_report", basis="consolidated", url="https://www.infosys.com/x.pdf", id=None):
    year = int(period[2:])
    return DocumentRef(id=id or f"{doc_type}-{period}-{basis}", company_id="infosys", title=f"Infosys {doc_type} {period}",
                       doc_type=doc_type, periods=[f"FY{year - 1}", period], basis=basis, url=url, status="discovered")


def test_fewest_documents_cover_the_years():
    docs = [doc("FY2023"), doc("FY2024"), doc("FY2025"), doc("FY2026"),
            doc("FY2026", url="https://thirdparty.example/x.pdf", id="copy")]
    selected, considered = ranking.select(docs, "infosys", ["FY2023", "FY2024", "FY2025", "FY2026"], "Infosys revenue")
    assert {d.periods[-1] for d in selected} == {"FY2024", "FY2026"}
    reasons = {d.id: d.decision for d in considered}
    assert "adds no new year" in reasons["annual_report-FY2025-consolidated"] and "duplicate" in reasons["copy"]


def test_the_asked_year_wins_a_tie_and_basis_is_respected():
    docs = [doc("FY2023"), doc("FY2024")]
    assert ranking.select(docs, "infosys", ["FY2023"])[0][0].periods[-1] == "FY2023"
    docs = [doc("FY2023", "financial_statements"), doc("FY2023", "financial_statements", "standalone")]
    for basis in ("consolidated", "standalone"):
        assert ranking.select(docs, "infosys", ["FY2023"], purpose="tables", basis=basis)[0][0].basis == basis
