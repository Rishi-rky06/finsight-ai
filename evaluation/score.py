"""One small function per metric. Each takes a dataset item and a finished run, and returns
(passed, total), or None when the metric does not apply. A run is
{"session": ..., "evidence": [...], "events": [...], "pages_ok": {ref: bool}}."""

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

Item = dict[str, Any]
Run = dict[str, Any]
Score = tuple[int, int] | None
TO_CRORE = {"crore": Decimal(1), "million": Decimal("0.1")}

# Words that tell the reader the question's premise is wrong.
_PREMISE = r"did not (fall|decline|decrease|drop)|premise|rather than f(e|a)ll|\b(rose|grew|increased|higher)\b"


def _report(run: Run) -> dict[str, Any]:
    return run["session"].get("report") or {"sections": [], "sources": [], "claims": [], "unresolved": [], "audit": {}}


def _text(run: Run) -> str:
    return " ".join(s["text"] for s in _report(run)["sections"])


def figures(item: Item, run: Run) -> Score:
    """Expected figures that the report really cites, with the right period, currency and basis."""
    expected = item["expected_figures"]
    if not expected:
        return None
    cited = {s["ref"] for s in _report(run)["sources"]} | {i["ref"] for s in _report(run)["sources"] for i in s.get("inputs", [])}
    facts = [r for r in run["evidence"] if r["kind"] == "fact" and r["ref"] in cited]

    def found(e: dict[str, Any]) -> bool:
        value = Decimal(str(e["value"])) * TO_CRORE[e["unit"]]
        return any(f["metric"] == e["metric"] and f["period"] == e["period"] and f["currency"] == e["currency"]
                   and f["basis"] in (e["basis"], "unknown") and abs(Decimal(f["value"]) - value) <= abs(value) / 1000
                   for f in facts)
    return sum(map(found, expected)), len(expected)


def citations(item: Item, run: Run) -> Score:
    """Cited passages that are on the cited page."""
    checked = [run["pages_ok"][s["ref"]] for s in _report(run)["sources"] if s["ref"] in run["pages_ok"]]
    return (sum(checked), len(checked)) if checked else None


def supported(item: Item, run: Run) -> Score:
    """Claims in the final report that are not marked as unsupported in meaning."""
    claims = _report(run)["claims"]
    good = [c for c in claims if "not checked" not in c["label"] and c["label"] not in ("Unsupported", "Unresolved")]
    return (len(good), len(claims)) if claims else None


def document(item: Item, run: Run) -> Score:
    if item["type"] != "investigation":
        return None
    selected = {d["id"] for e in run["events"] if e["type"] == "tool" for d in e["data"].get("documents", [])
                if d["decision"].startswith("Selected")}
    return int(bool(selected & set(item["acceptable_documents"]))), 1


def passage_recall(item: Item, run: Run) -> Score:
    """Key sentences found among the passages the tools returned."""
    keys = item.get("key_evidence") or []
    if not keys:
        return None
    passages = [(r["document_id"], r["page"], _plain(r["passage"])) for r in run["evidence"] if r["kind"] == "passage"]
    return sum(any(k["document"] == d and k["page"] == p and _plain(k["text"]) in t for d, p, t in passages) for k in keys), len(keys)


def replanning(item: Item, run: Run) -> Score:
    """Replanned when expected, and only then."""
    if item["type"] == "trap":
        return None
    return int(any(e["type"] == "replan" for e in run["events"]) == item["expect_replan"]), 1


def drivers(item: Item, run: Run) -> Score:
    """The expected cash flow lines are cited in an accepted claim, and the wrong one is not blamed."""
    expected = item.get("expected_drivers")
    if not expected:
        return None
    by_ref = {r["ref"]: r for r in run["evidence"]}
    numbers = {s["n"]: s["ref"] for s in _report(run)["sources"]}
    cited = {by_ref[numbers[n]].get("metric", "").removesuffix("_effect") for c in _report(run)["claims"] for n in c["refs"]
             if numbers.get(n) in by_ref}
    return sum(d in cited for d in expected), len(expected)


def trap(item: Item, run: Run) -> Score:
    if item["type"] != "trap":
        return None
    if item["trap"] == "unavailable":
        guessed = [c for c in _report(run)["claims"] if c["label"] in ("Interpretation", "Verified fact")]
        return int(bool(_report(run)["unresolved"]) and not guessed), 1
    got = figures(item, run)
    return int(bool(re.search(_PREMISE, _text(run), re.I)) and got is not None and got[0] == got[1]), 1


def valid_json(item: Item, run: Run) -> Score:
    first = [e for e in run["events"] if e["type"] == "llm_attempt" and e.get("ok") and not e["role"].endswith("_repair")]
    bad = sum(e["type"] == "llm_invalid" for e in run["events"])
    return (len(first) - bad, len(first)) if first else None


METRICS: dict[str, tuple[Callable[[Item, Run], Score], str, float]] = {
    "figures": (figures, "Financial figure accuracy", 0.95),
    "citations": (citations, "Citation accuracy", 0.98),
    "supported": (supported, "Claims supported (code and Critic)", 0.95),
    "document": (document, "Correct document selected", 0.85),
    "passage_recall": (passage_recall, "Passage recall in the top 6", 0.80),
    "replanning": (replanning, "Replanned when expected, and only then", 0.80),
    "drivers": (drivers, "Expected cash flow drivers named", 0.80),
    "trap": (trap, "Trap questions handled correctly", 1.0),
    "valid_json": (valid_json, "Valid JSON on first try", 0.95),
}


def score(item: Item, run: Run) -> dict[str, list[int] | None]:
    if run["session"]["status"] != "done":  # a failed run counts as zero, not as missing
        return {name: [0, 1] if fn(item, run) is not None or name == "figures" else None for name, (fn, _, _) in METRICS.items()}
    return {name: list(s) if (s := fn(item, run)) is not None else None for name, (fn, _, _) in METRICS.items()}


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())
