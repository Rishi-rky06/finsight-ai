"""Competing explanations for a movement, tested against the figures by code.

The figures can rule an explanation out or show that it is big enough to matter. They cannot say why it
happened, so "fits the figures" is the best result here; the filing has to give the reason.
"""

import re
from decimal import Decimal
from typing import Any

from finsight.evidence.store import Evidence, Record, visible_sets

FITS, SMALL, OUT, UNKNOWN = "Fits the figures", "Small part only", "Ruled out by the figures", "Not enough data"
FOR, AGAINST = "Supports your view", "Goes against your view"
BIG, TINY = Decimal("0.25"), Decimal("0.05")

# subject -> (metric of the movement, its change, [(metric, sign, text when it adds, text when it takes away)])
CAUSES: dict[str, tuple[str, str, list[tuple[str, int, str, str]]]] = {
    "cash": ("operating_cash_flow", "operating_cash_flow_effect", [
        ("change_receivables_effect", 1, "Customers paid faster", "Customers paid more slowly"),
        ("change_inventories_effect", 1, "Less money was tied up in inventory", "More money was tied up in inventory"),
        ("change_payables_effect", 1, "Suppliers were paid later", "Suppliers were paid sooner"),
        ("income_taxes_paid_effect", 1, "Less tax was paid", "More tax was paid"),
        ("net_profit_change", 1, "Profit was higher", "Profit was lower")]),
    "profit": ("net_profit", "net_profit_change", [
        ("operating_profit_change", 1, "The normal business earned more", "The normal business earned less"),
        ("unusual_items_change", 1, "Unusual items added more", "Unusual items added less or cost more"),
        ("discontinued_profit_change", 1, "A business was sold or closed at a gain", "Gains from sold or closed businesses fell away"),
        ("finance_cost_change", -1, "Interest costs fell", "Interest costs rose"),
        ("tax_expense_change", -1, "Tax was lower", "Tax was higher")]),
    "debt": ("total_debt", "total_debt_change", [
        ("free_cash_flow", -1, "Operations and investment together used more cash than they brought in", "Spare cash was used to repay debt"),
        ("cash_and_equivalents_change", 1, "Borrowed money was kept as cash", "Cash was used to repay debt"),
        ("change_inventories", -1, "Money was tied up in more inventory", "Inventory was sold off"),
        ("change_receivables", -1, "Money was tied up in unpaid customer bills", "Customers paid up")]),
}
SUBJECTS = (("debt", r"\bdebt|borrow|leverage"), ("cash", r"\bcash|receivable|inventor|working capital"),
            ("profit", r"\bprofit|earnings|margin|one-off|income"))
# For an opinion about a company's health: metric, whether more is better, and what it is called.
SIGNALS = (("revenue_growth", 1, "Revenue"), ("operating_profit_growth", 1, "Operating profit"), ("net_profit_growth", 1, "Net profit"),
           ("operating_cash_flow_growth", 1, "Operating cash flow"), ("operating_margin_change", 1, "Operating margin"),
           ("total_debt_growth", -1, "Total debt"), ("net_interest_income_growth", 1, "Net interest income"))
NEGATIVE_VIEW = r"\b(weak\w*|bad|trouble|worse\w*|declin\w*|overstat\w*|fake|unhealthy|in danger|collaps\w*|risky|struggl\w*|not (real|good|strong|healthy)|deteriorat\w*)\b"
CHALLENGE = r"\b(prove me wrong|i (think|believe|feel)|in my (view|opinion)|evidence (goes )?against|goes? against|challenge)\b"


def is_challenge(question: str) -> bool:
    return re.search(CHALLENGE, question, re.I) is not None


def _by_metric(evidence: Evidence, periods: list[str]) -> tuple[dict[tuple[str, str], Record], list[str]]:
    """(metric, period) -> record of the best source, when the evidence is about one company."""
    sets = visible_sets(evidence, periods)
    if len({company for company, _, _ in sets}) != 1:
        return {}, []
    out: dict[tuple[str, str], Record] = {}
    for r in evidence.values():
        if r["kind"] == "passage" or r["stale"]:
            continue
        origin = r if r["kind"] == "fact" else evidence[r["input_ids"][0]]
        if (r["company_id"], origin["source"], r["currency"]) in sets:
            out[r["metric"], r["period"]] = r
    return out, sorted({p for _, p in out if p in periods})


def test(question: str, evidence: Evidence, periods: list[str]) -> list[dict[str, Any]]:
    """[{name, verdict, text, refs}] with `[[C1]]` in the text. Empty when the question is not of this kind."""
    records, years = _by_metric(evidence, periods)
    if not years:
        return []
    if is_challenge(question):
        return _signals(question, records, years)
    # The subject is what the question says first: "cash flow fall while profit grew" is about cash.
    first = [(m.start(), s) for s, words in SUBJECTS if (m := re.search(words, question, re.I))]
    subject = min(first)[1] if first else "profit"
    metric, moved_by, causes = CAUSES[subject]
    year = next((y for y in reversed(years) if (moved_by, y) in records), None)
    if year is None:
        return []
    move = records[moved_by, year]
    total = Decimal(move["value"])
    if not total:
        return []
    out: list[dict[str, Any]] = []
    for name, sign, adds, takes in causes:
        r = records.get((name, year))
        up = total > 0
        if r is None:
            out.append({"name": adds if up else takes, "verdict": UNKNOWN, "text": f"No figure for this in {year}.", "refs": []})
            continue
        share = Decimal(r["value"]) * sign / total
        verdict = FITS if share >= BIG else SMALL if share >= TINY else OUT
        what = "moved the other way" if share < 0 else "is large next to" if verdict == FITS else "is small next to"
        text = f"[[{r['ref']}]] {what}{' from' if share < 0 else ''} the change of [[{move['ref']}]]."
        out.append({"name": adds if up else takes, "verdict": verdict, "text": text, "refs": [r["ref"], move["ref"]],
                    "share": float(share)})
    order = [FITS, SMALL, UNKNOWN, OUT]
    out.sort(key=lambda t: (order.index(t["verdict"]), -t.get("share", 0)))
    return out


def _signals(question: str, records: dict[tuple[str, str], Record], years: list[str]) -> list[dict[str, Any]]:
    """What moved the way the user thinks, and what did not, evidence against first."""
    view = re.sub(r"prove me wrong|evidence|against", "", question, flags=re.I)
    positive = not re.search(NEGATIVE_VIEW, view, re.I)
    out = []
    for metric, good, name in SIGNALS:
        r = next((records[metric, y] for y in reversed(years) if (metric, y) in records), None)
        if r is None or not Decimal(r["value"]):
            continue
        better = Decimal(r["value"]) * good > 0
        out.append({"name": f"{name} {'rose' if Decimal(r['value']) > 0 else 'fell'}", "verdict": FOR if better == positive else AGAINST,
                    "text": f"[[{r['ref']}]] against the year before.", "refs": [r["ref"]]})
    return sorted(out, key=lambda t: t["verdict"] != AGAINST)


def lines(tests: list[dict[str, Any]]) -> str:
    return "\n".join(f"- {t['name']}: {t['verdict']}. {t['text']}" for t in tests)

