"""The evaluation runner with the scripted model. Results go to a temporary folder, never to evaluation/results."""

import json

import pytest
from evaluation import run as ev

from finsight.llm.provider import LLMError
from tests.fakes import ScriptedLLM


async def test_runner_saves_scores_and_skips_finished_items(make_service, tmp_path):
    service = make_service()
    items = ev.load_items(["q01", "q02"])
    items[0]["key_evidence"][0]["page"] = 2  # the cut test file holds only pages 73 and 77, so 77 is its page 2
    assert await ev.run_variant(service, "baseline", items, {}, tmp_path)
    saved = json.loads((tmp_path / "baseline" / "q01.json").read_text("utf-8"))
    assert saved["scores"]["figures"] == [4, 4] and saved["scores"]["replanning"] == [1, 1]
    assert saved["scores"]["passage_recall"][0] >= 1 and saved["providers"] == ["scripted:scripted-test-double"]
    assert {"prompt_version", "git_commit", "date"} <= set(saved)
    calls = len(service.llm.calls)
    assert await ev.run_variant(service, "baseline", items, {}, tmp_path) and len(service.llm.calls) == calls
    readme = tmp_path / "README.md"
    readme.write_text("a\n<!-- results:start -->\nold\n<!-- results:end -->\nb\n", "utf-8")
    text = ev.write_table(tmp_path, readme)
    assert "met" in text and "old" not in readme.read_text("utf-8") and readme.read_text("utf-8").endswith("b\n")


async def test_runner_stops_when_quota_ends(make_service, tmp_path):
    service = make_service(ScriptedLLM(overrides={"ResearchPlan": [LLMError("quota")]}))
    assert not await ev.run_variant(service, "baseline", ev.load_items(["q02"]), {}, tmp_path)
    assert list((tmp_path / "baseline").iterdir()) == []


@pytest.mark.parametrize("variant,calls", [("no_replanning", 3), ("no_critic", 5), ("single_agent", 1), ("no_documents", None)])
async def test_ablation_switches(make_service, tmp_path, variant, calls):
    service = make_service()
    options, _ = ev.VARIANTS[variant]
    assert await ev.run_variant(service, variant, ev.load_items(["q01"]), options, tmp_path)
    saved = json.loads((tmp_path / variant / "q01.json").read_text("utf-8"))
    assert saved["status"] == "done" and (calls is None or saved["calls"] == calls), service.llm.calls
    if variant == "no_documents":
        assert not any(s["source"] == "filing" for s in saved["report"]["sources"])


def test_no_results_yet(tmp_path):
    assert ev.table(tmp_path) == "No evaluation has been run yet."
