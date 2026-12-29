"""Did warnings say anything about the next year? Uses the last scan, and calls no model.

    PYTHONPATH=backend uv run --project backend python -m evaluation.backtest

For each year with a year after it, the quarter of companies with most points is compared with those
that had no warning. The result is written to docs/BACKTEST.md, whatever it shows.
"""

import argparse
import asyncio
import math
from pathlib import Path
from statistics import median
from typing import Any

from finsight.config import ToolSettings
from finsight.db import connect
from finsight.scan import last_scans
from finsight_mcp.analysis.flags import TITLES

OUT = Path(__file__).resolve().parents[1] / "docs" / "BACKTEST.md"
OUTCOMES = {"Net profit fell the next year": "net_profit_growth", "Operating cash flow fell the next year": "operating_cash_flow_growth"}
Pair = tuple[int, set[str], dict[str, float]]  # points and rules in one year, values in the next


def pairs(scan: dict[str, Any]) -> dict[str, list[Pair]]:
    out: dict[str, list[Pair]] = {}
    for year, after in zip(scan["periods"], scan["periods"][1:], strict=False):
        for row in scan["rows"].values():
            if year in row["years"] and after in row["years"]:
                f = row["years"][year]["flags"]
                values = {k: float(v) for k, v in row["years"][after]["values"].items()}
                out.setdefault(f"{year} to {after}", []).append((sum(x["points"] for x in f), {x["rule"] for x in f}, values))
    return out


def fell(group: list[Pair], metric: str) -> tuple[int, int]:
    known = [v[metric] for _, _, v in group if metric in v]
    return sum(x < 0 for x in known), len(known)


def p_value(a: tuple[int, int], b: tuple[int, int]) -> float:
    """Two-sided test of two shares: how often a gap this large would appear by chance."""
    (x, n), (y, m) = a, b
    if not n or not m:
        return 1.0
    pooled = (x + y) / (n + m)
    spread = math.sqrt(pooled * (1 - pooled) * (1 / n + 1 / m))
    return math.erfc(abs(x / n - y / m) / spread / math.sqrt(2)) if spread else 1.0


def percent(a: tuple[int, int]) -> str:
    return f"{100 * a[0] / a[1]:.0f}% ({a[0]} of {a[1]})" if a[1] else "-"


def write(scan: dict[str, Any]) -> str:
    lines = ["# Backtest: do warnings say anything about the next year?", "",
             f"Scan of {scan['created_at']:%Y-%m-%d}, {len(scan['rows'])} companies, figures mostly from Yahoo Finance. Made by `evaluation/backtest.py`.", "",
             "| Years | What happened | Most warnings (top quarter) | No warning | Chance of such a gap by luck |", "| --- | --- | --- | --- | --- |"]
    everything: list[Pair] = []
    top_all: list[Pair] = []
    clean_all: list[Pair] = []

    def add(name: str, top: list[Pair], clean: list[Pair]) -> None:
        for title, metric in OUTCOMES.items():
            a, b = fell(top, metric), fell(clean, metric)
            lines.append(f"| {name} | {title} | {percent(a)} | {percent(b)} | {100 * p_value(a, b):.0f}% |")
        middle = [median(v["net_profit_growth"] for _, _, v in g if "net_profit_growth" in v) if g else 0 for g in (top, clean)]
        lines.append(f"| {name} | Middle value of net profit growth the next year | {middle[0]:.1f}% | {middle[1]:.1f}% | |")
    for name, group in pairs(scan).items():
        ordered = sorted(group, key=lambda p: -p[0])
        top = [p for p in ordered[: len(ordered) // 4] if p[0]]
        clean = [p for p in group if not p[0]]
        add(name, top, clean)
        everything, top_all, clean_all = everything + group, top_all + top, clean_all + clean
    add("Together", top_all, clean_all)
    lines += ["", "## By warning", "", "| Warning | Cases | Net profit fell the next year | Operating cash flow fell the next year |", "| --- | --- | --- | --- |"]
    for rule, title in TITLES.items():
        group = [p for p in everything if rule in p[1]]
        if group:
            lines.append(f"| {title} | {len(group)} | {percent(fell(group, 'net_profit_growth'))} | {percent(fell(group, 'operating_cash_flow_growth'))} |")
    lines.append(f"| All companies | {len(everything)} | {percent(fell(everything, 'net_profit_growth'))} | {percent(fell(everything, 'operating_cash_flow_growth'))} |")
    return "\n".join(lines) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", help="database with the scan, if not the usual one")
    args = parser.parse_args()
    settings = ToolSettings(mongo_db=args.db) if args.db else ToolSettings()
    client, db = connect(settings)
    latest, _ = await last_scans(db)
    await client.close()
    if latest is None:
        raise SystemExit("There is no finished scan yet. Start one on the Warnings page.")
    text = write(latest)
    note = OUT.read_text("utf-8").split("\n## Reading it\n", 1)[1:] if OUT.exists() else []  # written by hand, so it stays
    OUT.write_text(text + "".join("\n## Reading it\n" + n for n in note), "utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    asyncio.run(main())
