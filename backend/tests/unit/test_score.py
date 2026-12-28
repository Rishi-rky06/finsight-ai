import pytest
from evaluation import score as s
from evaluation.run import SUBSET, load_items


def make_run(**report):
    base = {"sections": [{"title": "Summary", "text": "Revenue rose."}], "sources": [], "claims": [], "unresolved": [], "audit": {}}
    return {"session": {"status": "done", "report": {**base, **report}}, "evidence": [], "events": [], "pages_ok": {}}


def item(**kw):
    return {"type": "investigation", "expected_figures": [], "acceptable_documents": ["d1"], "expect_replan": True, **kw}


FACT = {"ref": "F1", "kind": "fact", "metric": "revenue", "period": "FY2023", "currency": "INR", "basis": "consolidated", "value": "90487.6"}
WANT = {"metric": "revenue", "period": "FY2023", "value": 904876, "unit": "million", "currency": "INR", "basis": "consolidated"}


def test_figures_need_the_right_value_and_a_citation():
    run = make_run(sources=[{"ref": "F1", "n": 1}])
    run["evidence"] = [FACT]
    assert s.figures(item(expected_figures=[WANT]), run) == (1, 1)
    for change in ({"value": "90587.6"}, {"currency": "USD"}, {"period": "FY2022"}, {"basis": "standalone"}):
        run["evidence"] = [{**FACT, **change}]
        assert s.figures(item(expected_figures=[WANT]), run) == (0, 1)
    assert s.figures(item(expected_figures=[WANT]), {**make_run(), "evidence": [FACT]}) == (0, 1)
    assert s.figures(item(), run) is None


def test_citations_and_support():
    run = make_run(sources=[{"ref": "P1", "n": 1}, {"ref": "P2", "n": 2}],
                   claims=[{"label": "Interpretation"}, {"label": "Interpretation, meaning not checked"}])
    run["pages_ok"] = {"P1": True, "P2": False, "P9": False}
    assert s.citations(item(), run) == (1, 2)
    assert s.supported(item(), run) == (1, 2)


def test_document_and_replanning():
    run = make_run()
    run["events"] = [{"type": "tool", "data": {"documents": [{"id": "d1", "decision": "Selected: covers FY2023"}]}}]
    assert s.document(item(), run) == (1, 1)
    assert s.document(item(acceptable_documents=["other"]), run) == (0, 1)
    assert s.replanning(item(), run) == (0, 1) and s.replanning(item(expect_replan=False), run) == (1, 1)


def test_passage_recall():
    run = make_run()
    run["evidence"] = [{"kind": "passage", "document_id": "d1", "page": 7, "passage": "Cash  fell,\nmainly on tax."}]
    key = {"document": "d1", "page": 7, "text": "cash fell mainly"}
    assert s.passage_recall(item(key_evidence=[key]), run) == (1, 1)
    assert s.passage_recall(item(key_evidence=[{**key, "page": 8}]), run) == (0, 1)


def test_drivers():
    run = make_run(sources=[{"ref": "C1", "n": 1}], claims=[{"label": "Interpretation", "refs": [1]}])
    run["evidence"] = [{"ref": "C1", "kind": "calculation", "metric": "income_taxes_paid_effect"}]
    assert s.drivers(item(expected_drivers=["income_taxes_paid", "change_payables"]), run) == (1, 2)


def test_traps():
    unavailable = item(type="trap", trap="unavailable")
    assert s.trap(unavailable, make_run(unresolved=["q"])) == (1, 1)
    assert s.trap(unavailable, make_run(unresolved=["q"], claims=[{"label": "Verified fact"}])) == (0, 1)
    assert s.trap(unavailable, make_run()) == (0, 1)
    premise = item(type="trap", trap="false_premise", expected_figures=[WANT])
    run = make_run(sources=[{"ref": "F1", "n": 1}])
    run["evidence"] = [FACT]
    assert s.trap(premise, run) == (1, 1)
    run["session"]["report"]["sections"][0]["text"] = "Revenue fell because of demand."
    assert s.trap(premise, run) == (0, 1)


def test_valid_json():
    run = make_run()
    run["events"] = [{"type": "llm_attempt", "ok": True, "role": "planner"}, {"type": "llm_invalid"},
                     {"type": "llm_attempt", "ok": True, "role": "planner_repair"}, {"type": "llm_attempt", "ok": True, "role": "analyst"}]
    assert s.valid_json(item(), run) == (1, 2)


def test_failed_runs_count_as_zero():
    run = make_run()
    run["session"]["status"] = "failed"
    assert s.score(item(expected_figures=[WANT]), run)["figures"] == [0, 1]


def test_dataset_is_complete():
    items = load_items()
    count = {t: sum(i["type"] == t for i in items) for t in ("overview", "investigation", "comparison", "trap")}
    assert count == {"overview": 6, "investigation": 6, "comparison": 4, "trap": 4}
    assert len({i["id"] for i in items}) == 20 and set(SUBSET) <= {i["id"] for i in items} and len(SUBSET) == 8
    for i in items:
        assert i["needs_human_review"] is True
        assert all({"document", "page", "value", "unit", "basis", "currency"} <= set(f) for f in i["expected_figures"])
        assert (i["type"] == "trap") == ("trap" in i)


@pytest.mark.parametrize("subset", [SUBSET])
def test_subset_mixes_types(subset):
    assert {i["type"] for i in load_items(subset)} == {"overview", "investigation", "comparison", "trap"}
