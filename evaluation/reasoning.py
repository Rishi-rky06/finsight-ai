"""Does the answer explain a cash flow change correctly? Plain code, no LLM, from the saved results alone.

  PYTHONPATH=backend uv run --project backend python -m evaluation.reasoning      rescore every saved run

Four checks for each question that asks why operating cash flow changed (see causes.yaml):
  causes     how many of the expected causes the answer names as causes
  direction  how many of them it also describes as moving the right way
  no_wrong   it blames nothing that moved cash the other way
  largest    the largest cause is named, and no cause less than half its size comes before it

An answer that names no cause at all fails all four, so text that this code cannot read never looks good.
The nine scores in score.py are not touched. This does not judge whether a conclusion follows from the evidence.
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from evaluation.run import EARLIER, RESULTS, VARIANTS, load_items
from finsight.evidence.critic import CAUSE, REASON, sentences
from finsight.evidence.report import name_of
from finsight_mcp.analysis.metrics import CASH_FLOW_LINES

CHECKS = {"causes": "Expected causes named", "direction": "Expected causes moving the right way",
          "no_wrong": "Nothing wrongly blamed", "largest": "Largest cause named, and not after a small one"}
CAUSAL_SECTIONS = ("Summary", "What changed and why", "Evidence for your view")
# Sentences that report.add_lines writes. They are the app's work, not the model's.
BY_CODE = r"^(In order of size, the cash flow lines|These lines moved the other way)"
CONTRAST = r"\b(?:partly |partially )?offset by\b|\bdespite\b|\bwhile\b|\bwhereas\b|\balthough\b|\beven though\b|\bbut\b"
DENIED = r"\b(ruled out|not the (?:main )?(?:cause|reason)|not because|rather than|cannot explain|did not cause)\b"
WORKING_CAPITAL = ("change_receivables", "change_unbilled", "change_inventories", "change_other_assets", "change_payables",
                   "change_payables_and_other", "change_other_liabilities", "change_contract_liabilities")
SOURCE_LINES = {f"{name_of(m)}, effect on cash": m for m in CASH_FLOW_LINES}
UP, DOWN = r"(?:higher|more|rising|increased?|increase in|growth in)", r"(?:lower|less|falling|decreased?|decrease in|reduced|fall in)"

# line -> (words that name it, words that mean it gave cash, words that mean it took cash)
WORDS: dict[str, tuple[str, str, str]] = {
    "change_receivables": (r"\breceivables?\b|\bcustomers? (?:paid|pay|paying)\b|\bcollections?\b",
                           rf"customers? (?:paid|pay|paying) (?:faster|sooner|earlier)|{DOWN} (?:in )?(?:trade |accounts? )?receivables?|faster collections?",
                           rf"customers? (?:paid|pay|paying) (?:more slowly|slowly|slower|late|later)|{UP} (?:in )?(?:trade |accounts? )?receivables?|slower collections?"),
    "change_unbilled": (r"\bunbilled\b", rf"{DOWN} unbilled", rf"{UP} unbilled"),
    "change_inventories": (r"\binventor(?:y|ies)\b", rf"{DOWN} inventor|less money was tied up in inventor", rf"{UP} inventor|more money was tied up in inventor"),
    "change_payables": (r"\b(?:trade )?payables?\b|\bsuppliers? (?:were|was) paid\b", rf"suppliers? (?:were|was) paid (?:later|more slowly)|{UP} (?:trade )?payables?",
                        rf"suppliers? (?:were|was) paid (?:sooner|earlier|faster)|{DOWN} (?:trade )?payables?"),
    "change_other_liabilities": (r"\bother (?:financial )?liabilities\b|\bprovisions\b", rf"{UP} (?:other (?:financial )?liabilities|provisions)",
                                 rf"{DOWN} (?:other (?:financial )?liabilities|provisions)"),
    "change_other_assets": (r"\bother (?:financial )?assets\b|\bloans\b", rf"{DOWN} (?:other (?:financial )?assets|loans)", rf"{UP} (?:other (?:financial )?assets|loans)"),
    "income_taxes_paid": (r"\btax(?:es)? (?:was|were) paid\b|\btax(?:es)? (?:paid|payments?|outflows?|refunds?)\b",
                          rf"{DOWN} (?:net )?(?:income )?tax|(?:higher|larger) (?:income )?tax refunds?(?!.{{0,25}}(?:previous|prior) year)",
                          rf"{UP} (?:net )?(?:income )?tax(?:es)?(?! refund)|tax refunds?.{{0,25}}(?:previous|prior) year"),
    "cf_profit": (r"\b(?:net )?profits?\b(?! before)|\bearnings\b(?! per)", rf"{UP} (?:net )?(?:profit|earnings)|profit (?:was higher|rose|grew|increased)",
                  rf"{DOWN} (?:net )?(?:profit|earnings)|profit (?:was lower|fell|decreas\w*|declined)"),
}
IDIOM = r"\bcustomers? (?:paid|pay)|\bsuppliers? (?:were|was) paid|\b(?:more|less) tax (?:was|is) paid"


@dataclass
class Mention:
    line: str         # a cash flow line, or "working_capital" for the group
    said: int | None  # +1 gave cash, -1 took cash, None if the text does not say
    cause: bool       # False when the text presents it as something that worked against the change


def truth(entry: dict[str, Any]) -> tuple[int, dict[str, int]]:
    """(the change in operating cash flow, the effect of each line)."""
    now, before = entry["operating_cash_flow"]
    return now - before, {k: a - b for k, (a, b) in entry["lines"].items()}


def text_of(report: dict[str, Any], own_words: bool) -> list[str]:
    """Sentences that explain the change. With `own_words`, only those the model wrote."""
    if own_words and report["written_by"] == "code":
        return []
    found = [s for part in report["sections"] if part["title"] in CAUSAL_SECTIONS for s in sentences(part["text"])]
    return [s for s in found if not (own_words and re.search(BY_CODE, s))]


def _words(chunk: str, reasoned: bool) -> list[tuple[int, str, int | None]]:
    out: list[tuple[int, str, int | None]] = []
    for line, (name, gave, took) in WORDS.items():
        m = re.search(name, chunk, re.I)
        if m and (reasoned or re.search(IDIOM, chunk, re.I)):
            g, t = re.search(gave, chunk, re.I), re.search(took, chunk, re.I)
            out.append((m.start(), line, None if bool(g) == bool(t) else 1 if g else -1))
    if (m := re.search(r"\bworking capital\b", chunk, re.I)) and reasoned:
        out.append((m.start(), "working_capital", None))
    return sorted(out, key=lambda x: x[0])


def mentions(texts: list[str], sources: list[dict[str, Any]], change: int, effects: dict[str, int]) -> list[Mention]:
    """Every cash flow line the text uses as a reason, in reading order."""
    by_n = {s["n"]: s for s in sources}
    out: list[Mention] = []
    for sentence in texts:
        if re.search(DENIED, sentence, re.I):
            continue
        reasoned = bool(re.search(CAUSE, sentence, re.I) or re.search(REASON, sentence, re.I))
        starts = [0, *(m.start() for m in re.finditer(CONTRAST, sentence, re.I) if m.start())]
        for i, start in enumerate(starts):
            clause = sentence[start: starts[i + 1] if i + 1 < len(starts) else None]
            contrast = i > 0 or bool(re.match(CONTRAST, clause, re.I))
            # A figure belongs to the words before it, so the clause is read from one citation to the next.
            for chunk, n in re.findall(r"(.*?)(?:\[(\d+)\]|$)", clause, re.S):
                source = by_n.get(int(n)) if n else None
                line = SOURCE_LINES.get(source.get("metric") or "") if source else None
                found: list[tuple[str, int | None]]
                if line and source:
                    if line not in effects and line == "change_payables":
                        line = "change_payables_and_other"
                    shown = -1 if source["value"].startswith("-") else 1
                    told = next((s for _, w, s in _words(chunk, True) if w == line), None)
                    found = [(line, shown if told in (None, shown) else -shown)]  # words that contradict the figure decide
                else:
                    found = [(w, s) for _, w, s in _words(chunk, reasoned)]
                for name, said in found:
                    if name == "working_capital":
                        effect = sum(v for k, v in effects.items() if k in WORKING_CAPITAL)
                    elif name in effects:
                        effect = effects[name]
                    else:
                        continue  # a line that this filing does not have
                    against = effect * change < 0 or (said is not None and said * change < 0)
                    out.append(Mention(name, said, not (contrast and against)))
    return out


def judge(item: dict[str, Any], entry: dict[str, Any], report: dict[str, Any], own_words: bool = False) -> dict[str, Any]:
    """The four checks for one answer as [passed, total], with the reasons for each miss."""
    change, effects = truth(entry)
    expected = [d if d in effects else f"{d}_and_other" for d in item["expected_drivers"]]
    causes = [m for m in mentions(text_of(report, own_words), report["sources"], change, effects) if m.cause]
    named = list(dict.fromkeys(m.line for m in causes))
    lines = [n for n in named if n != "working_capital"]
    def wrong(m: Mention) -> bool:
        return m.line in effects and (effects[m.line] * change < 0 or (m.said is not None and m.said * change < 0))
    # Right only if it is said at least once, and never said the wrong way round.
    right = [d for d in expected if (s := {m.said for m in causes if m.line == d} - {None}) and s == {1 if effects[d] > 0 else -1}]
    blamed = list(dict.fromkeys(m.line for m in causes if wrong(m)))
    helping = {k: abs(v) for k, v in effects.items() if v * change > 0}
    top = max(helping, key=lambda k: helping[k])
    # Two lines of nearly the same size are both the largest.
    tops = [k for k in lines if helping.get(k, 0) >= 0.9 * helping[top]]
    first_top = min((named.index(k) for k in tops), default=None)
    group = "working_capital" in named and top in WORKING_CAPITAL
    if first_top is not None and group:
        first_top = min(first_top, named.index("working_capital"))
    small = [k for k in named[:first_top] if k in effects and helping.get(k, 0) < helping[top] / 2] if first_top is not None else []
    why = []
    if not lines:
        why.append("no cash flow line was recognised as a cause; read this answer")
    if missing := [d for d in expected if d not in named]:
        why.append("not named: " + ", ".join(map(plain, missing)))
    if unclear := [d for d in expected if d in named and d not in right]:
        why.append("direction missing or wrong: " + ", ".join(map(plain, unclear)))
    if blamed:
        why.append("moved the other way: " + ", ".join(map(plain, blamed)))
    if lines and first_top is None:
        why.append(f"largest cause not named: {plain(top)}")
    if small:
        why.append("a small cause comes first: " + ", ".join(map(plain, small)))
    return {"causes": [sum(d in named for d in expected), len(expected)], "direction": [len(right), len(expected)],
            "no_wrong": [int(bool(lines) and not blamed), 1], "largest": [int(first_top is not None and not small), 1],
            "named": [plain(n) for n in named], "why": why}


def plain(line: str) -> str:
    return "working capital" if line == "working_capital" else name_of(line).lower()


def overall(scores: list[dict[str, Any]]) -> float:
    """The four checks count the same, and so does every question."""
    return sum(s[c][0] / s[c][1] for s in scores for c in CHECKS) / (len(scores) * len(CHECKS))


def rescore(results: Path = RESULTS) -> dict[str, dict[str, dict[str, Any]]]:
    """variant -> question -> {"report": ..., "own_words": ...}, for every saved answer that asks for causes."""
    entries = yaml.safe_load((Path(__file__).parent / "causes.yaml").read_text("utf-8"))
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for variant in [*EARLIER, *VARIANTS]:
        for item in load_items(list(entries)):
            path = results / variant / f"{item['id']}.json"
            if not path.exists():
                continue
            run = json.loads(path.read_text("utf-8"))
            report = run["report"] if run["status"] == "done" and run["report"] else {"sections": [], "sources": [], "written_by": "model"}
            out.setdefault(variant, {})[item["id"]] = {k: judge(item, entries[item["id"]], report, k == "own_words") for k in ("report", "own_words")}
    return out


def page(found: dict[str, dict[str, dict[str, Any]]]) -> str:
    if not found:
        return "# Reasoning score\n\nNo saved answers to score yet.\n"
    columns = [(v, k) for v in found for k in ("report", "own_words")]
    title = {"report": "whole report", "own_words": "model's own words"}
    head = " | ".join(f"{v}, {title[k]}" for v, k in columns)
    lines = ["# Reasoning score", "", "Written by `python -m evaluation.reasoning`. Plain code, no model. It covers the questions that ask why operating cash "
             "flow changed. \"Model's own words\" leaves out the sentences that code adds to a report.", "",
             f"| Check | {head} |", "| --- |" + " --- |" * len(columns)]
    for check, name in CHECKS.items():
        cells = [[q[k][check] for q in found[v].values()] for v, k in columns]
        lines.append(f"| {name} | " + " | ".join(f"{sum(c[0] for c in x)} of {sum(c[1] for c in x)}" for x in cells) + " |")
    lines.append("| **Reasoning score** (mean of the four) | " + " | ".join(f"**{overall([q[k] for q in found[v].values()]):.0%}**" for v, k in columns) + " |")
    lines += ["", "## Each answer", "", "| Run | Question | Text | Causes | Direction | No wrong cause | Largest | Misses |", "|" + " --- |" * 8]
    for v, answers in found.items():
        for q, both in answers.items():
            for k, s in both.items():
                lines.append(f"| {v} | {q} | {title[k]} | " + " | ".join(f"{s[c][0]} of {s[c][1]}" for c in CHECKS) + f" | {'; '.join(s['why']) or '-'} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    found = rescore()
    (RESULTS / "reasoning.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")
    text = page(found)
    (RESULTS / "REASONING.md").write_text(text, "utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
