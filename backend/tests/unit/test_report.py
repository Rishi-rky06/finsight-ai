"""Small rules of the report that real models made necessary."""

from finsight.evidence import critic, report

F = {"F1": {"ref": "F1", "kind": "fact", "metric": "revenue", "period": "FY2024", "source": "filing"},
     "F2": {"ref": "F2", "kind": "fact", "metric": "net_profit", "period": "FY2024", "source": "filing"},
     "P1": {"ref": "P1", "kind": "passage", "source": "filing"}}


def test_a_sentence_about_nothing_found_shows_no_unrelated_figure():
    drop = report.drop_unrelated
    assert drop("How much it earned from trading coins is unresolved [[F1]], [[P1]].", F) == "How much it earned from trading coins is unresolved, [[P1]]."
    assert drop("There is no mention of coins [[F1]], [[F2]].", F) == "There is no mention of coins."
    for kept in ("Net profit was [[F2]], but the reason is unresolved.", "The premise is wrong, because revenue grew to [[F1]]."):
        assert drop(kept, F) == kept


def test_not_found_is_no_interpretation():
    def label(text, refs):
        return critic.label({"kind": "interpretation", "text": text, "evidence_ids": refs}, F, "supports")
    assert label("The premise is incorrect as the passages contain no mention of coins.", ["F1", "P1"]) == "Not found in the evidence read"
    assert label("The premise is incorrect, because revenue grew to [[F1]].", ["F1"]) == "Interpretation"


def test_close_ratios_can_be_told_apart():
    def x(value):
        return report.show({"value": value, "unit": "x", "currency": "INR"})
    assert (x("0.962"), x("0.960"), x("1.500")) == ("0.962x", "0.96x", "1.5x")
