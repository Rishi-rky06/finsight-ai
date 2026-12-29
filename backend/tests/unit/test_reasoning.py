"""The reasoning checks, tried on answers that are right or wrong on purpose. The figures are made up."""

import json

import pytest
from evaluation import reasoning as r
from evaluation.run import load_items

# Cash fell by 100. Suppliers took 80 and tax 50, loans 10. Customers gave 30.
ENTRY = {"operating_cash_flow": [900, 1000], "lines": {
    "change_payables": [-30, 50], "income_taxes_paid": [-250, -200], "change_other_assets": [-20, -10], "change_receivables": [-70, -100]}}
ITEM = {"expected_drivers": ["change_payables", "income_taxes_paid"]}
SOURCES = [{"n": 1, "metric": "Trade payables, effect on cash", "value": "-₹80 crore"}, {"n": 2, "metric": "Income taxes paid, effect on cash", "value": "-₹50 crore"},
           {"n": 3, "metric": "Loans and other assets, effect on cash", "value": "-₹10 crore"},
           {"n": 4, "metric": "Receivables and unbilled revenue, effect on cash", "value": "₹30 crore"}, {"n": 5, "metric": None, "value": None}]


def judge(text, own_words=False, title="What changed and why", item=ITEM):
    report = {"sections": [{"title": title, "text": text}], "sources": SOURCES, "written_by": "model"}
    s = r.judge(item, ENTRY, report, own_words)
    return [s["causes"][0], s["direction"][0], s["no_wrong"][0], s["largest"][0]]


@pytest.mark.parametrize("text, expected", [
    ("Suppliers were paid sooner -₹80 crore [1] and more tax was paid -₹50 crore [2].", [2, 2, 1, 1]),
    ("Cash fell because suppliers were paid sooner and because of higher income tax payments [5].", [2, 2, 1, 1]),
    ("Cash fell mainly due to trade payables and tax payments [5].", [2, 0, 1, 1]),  # named, but not explained
    ("Cash fell due to lower tax payments [5].", [1, 0, 0, 0]),  # the wrong way round
    ("Less tax was paid -₹50 crore [2].", [1, 0, 0, 0]),  # the words contradict the figure
    ("Cash fell only because customers paid late [5].", [0, 0, 0, 0]),  # a cause that moved the other way
    ("Suppliers were paid sooner -₹80 crore [1]. Customers paid more slowly ₹30 crore [4].", [1, 1, 0, 1]),
    ("Loans and other assets -₹10 crore [3] reduced cash, and suppliers were paid sooner -₹80 crore [1].", [1, 1, 1, 0]),  # a small one first
    ("More tax was paid -₹50 crore [2].", [1, 1, 1, 0]),  # the largest is missing
    ("Cash fell due to trade payables -₹80 crore [1], offset by receivables ₹30 crore [4].", [1, 1, 1, 1]),
    ("Slower collections are not the cause. Suppliers were paid sooner -₹80 crore [1].", [1, 1, 1, 1]),
    ("No answer.", [0, 0, 0, 0]), ("", [0, 0, 0, 0])])
def test_the_four_checks(text, expected):
    assert judge(text) == expected


def test_tax_refunds_of_the_year_before_mean_less_cash_now():
    assert judge("The fall was driven by higher income tax refunds received in the previous year [5].")[:2] == [1, 1]
    assert judge("The fall was driven by higher income tax refunds [5].")[:2] == [1, 0]


def test_counter_arguments_and_risks_are_not_causes():
    for title in ("Counter-arguments", "Risks"):
        assert judge("Suppliers were paid sooner -₹80 crore [1].", title=title) == [0, 0, 0, 0]


def test_the_model_gets_no_credit_for_sentences_written_by_code():
    text = "More tax was paid -₹50 crore [2]. In order of size, the cash flow lines that reduced cash most were trade payables -₹80 crore [1]."
    assert judge(text)[0] == 2 and judge(text, own_words=True) == [1, 1, 1, 0]


def test_the_sentences_written_by_code_are_recognised():
    import inspect

    from finsight.evidence import report
    source = inspect.getsource(report.add_lines)
    assert "In order of size, the cash flow lines" in source and "These lines moved the other way" in source


def test_truth_matches_the_question_files():
    import yaml
    entries = yaml.safe_load((r.RESULTS.parent / "causes.yaml").read_text("utf-8"))
    items = {i["id"]: i for i in load_items() if i.get("expected_drivers")}
    assert set(entries) == set(items)
    for q, entry in entries.items():
        want = {e["period"]: e for e in items[q]["expected_figures"] if e["metric"] == "operating_cash_flow"}
        assert [want[p]["value"] for p in sorted(want, reverse=True)] == entry["operating_cash_flow"]
        assert {(e["document"], e["page"], e["unit"]) for e in want.values()} == {(entry["document"], entry["page"], entry["unit"])}
        change, effects = r.truth(entry)
        for d in items[q]["expected_drivers"]:
            assert effects[d] * change > 0, (q, d)  # an expected cause moved the same way as cash flow


def test_a_missing_or_failed_answer_scores_zero(tmp_path):
    assert r.rescore(tmp_path) == {} and "No saved answers" in r.page({})
    (tmp_path / "baseline").mkdir()
    (tmp_path / "baseline" / "q01.json").write_text(json.dumps({"status": "failed", "report": None}), "utf-8")
    found = r.rescore(tmp_path)
    assert r.overall([found["baseline"]["q01"]["report"]]) == 0 and "read this answer" in r.page(found)
