"""Evidence for one session. Code creates every record; agents can only point at the short IDs.

F1, F2 are figures, C1 calculations, P1 passages.
"""

import hashlib
import re
from decimal import Decimal
from typing import Any

from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase

from finsight.schemas import now
from finsight_mcp.companies import load_companies
from finsight_mcp.facts import AUTHORITY

Record = dict[str, Any]
Evidence = dict[str, Record]  # short ID -> record
TOKEN = re.compile(r"\[\[([FCP]\d+)\]\]")


async def load(db: AsyncDatabase, session_id: str) -> Evidence:
    cursor = db.evidence.find({"session_id": session_id}).sort("n", ASCENDING)
    return {r["ref"]: r async for r in cursor}


async def add_result(db: AsyncDatabase, session_id: str, data: dict[str, Any]) -> list[str]:
    """Turn one tool result into evidence and return the IDs, reusing IDs for repeats."""
    evidence = await load(db, session_id)
    by_key = {r["key"]: ref for ref, r in evidence.items()}
    counts = {p: sum(ref[0] == p for ref in evidence) for p in "FCP"}
    new: list[Record] = []
    used: list[str] = []

    def put(prefix: str, key: str, record: Record) -> str:
        if key not in by_key:
            counts[prefix] += 1
            by_key[key] = ref = f"{prefix}{counts[prefix]}"
            new.append({"_id": f"{session_id}:{ref}", "session_id": session_id, "ref": ref, "key": key,
                        "n": len(evidence) + len(new), "verdict": None, "checks": [], "contradicts": [],
                        "stale": False, "retrieved_at": now(), **record})
        used.append(by_key[key])
        return by_key[key]

    for f in data.get("facts", []):
        put("F", f"fact:{f['id']}", {
            "kind": "fact", "fact_id": f["id"], "url": f.get("url"), "authority": AUTHORITY[f["source"]],
            "title": _source_title(f),
            **{k: f.get(k) for k in ("company_id", "metric", "period", "basis", "currency", "unit", "value", "source",
                                     "label", "document_id", "page", "reported_value", "reported_unit")}})
    for c in data.get("calculations", []):
        inputs = [by_key[k] for i in c["input_ids"] if (k := f"fact:{i}") in by_key]
        if c["value"] is None or len(inputs) < len(c["input_ids"]):
            continue
        put("C", f"calc:{c['id']}", {
            "kind": "calculation", "input_ids": inputs, "source": "calculation", "title": "Calculated from listed figures",
            **{k: c[k] for k in ("company_id", "metric", "period", "basis", "currency", "unit", "value", "formula", "warning")}})
    for p in data.get("passages", []):
        text = " ".join(p["text"].split())
        key = hashlib.sha1(f"{p['document_id'] or p['url']}|{p['page']}|{text.lower()}".encode()).hexdigest()
        put("P", f"passage:{key}", {
            "kind": "passage", "passage": p["text"], "authority": 3 if p["document_id"] else 0,
            "source": "filing" if p["document_id"] else "web",
            **{k: p.get(k) for k in ("title", "url", "document_id", "page", "printed_page", "section", "company_id",
                                     "period", "published_at", "score")}})
    if new:
        await db.evidence.insert_many(new)
    return list(dict.fromkeys(used))


def _source_title(f: dict[str, Any]) -> str:
    if f["source"] == "filing":
        words = [w.upper() if w == "ar" or w.startswith("fy") else w for w in f["document_id"].split("-")[1:]]
        company = load_companies().get(f["company_id"])
        name = " ".join([company.short if company else f["company_id"], *words])
        return f"{name.replace(' AR ', ' annual report ')}, page {f['page']}"
    return "SEC EDGAR, Form 20-F data" if f["source"] == "edgar" else "Yahoo Finance (provider data, not confirmed in a filing)"


# ---- compact text for prompts -------------------------------------------------------------------

PRIORITY = ["revenue", "operating_cash_flow", "net_profit", "operating_margin", "free_cash_flow", "cash_conversion",
            "revenue_growth", "operating_cash_flow_growth", "net_profit_growth", "receivable_days", "net_margin"]


CORE = ("revenue", "net_profit", "operating_cash_flow")


def visible_sets(evidence: Evidence, periods: list[str]) -> set[tuple]:
    """One comparable set per company and basis: the one with most of the core figures for the years asked for,
    then the most authoritative. A filing of which only the balance sheet could be read must not hide revenue and cash flow.
    Showing rupee filing figures next to dollar provider figures only invites mixing them up."""
    covered: dict[tuple, dict[tuple, set[tuple[str, str]]]] = {}
    for r in evidence.values():
        if r["kind"] == "fact" and not r["stale"] and r["metric"] in (*CORE, "total_assets"):
            place = (r["company_id"], r["basis"].replace("unknown", "consolidated"))
            figures = covered.setdefault(place, {}).setdefault((r["authority"], r["currency"], r["source"]), set())
            if r["metric"] in CORE and r["period"] in periods:
                figures.add((r["metric"], r["period"]))
    out = set()
    for (company, _), sets in covered.items():
        best = max(sets, key=lambda k: (len(sets[k]), k))
        out.add((company, best[2], best[1]))
    return out


def table(evidence: Evidence, question: str, periods: list[str], max_chars: int = 3_600) -> str:
    """Figures and calculations as short lines, most relevant to the question first."""
    shown = visible_sets(evidence, periods)
    words = set(re.findall(r"[a-z]{4,}", question.lower()))

    def relevance(metric: str) -> tuple:
        overlap = len(words & set(metric.split("_")))
        return (0 if metric in PRIORITY[:2] else 1, 0 if metric.endswith("_effect") and "cash" in words else 1, -overlap,
                PRIORITY.index(metric) if metric in PRIORITY else 99, metric)

    blocks: dict[tuple, dict[str, list[Record]]] = {}
    for r in evidence.values():
        if r["kind"] == "passage":
            continue
        source = r["source"] if r["kind"] == "fact" else evidence[r["input_ids"][0]]["source"]
        if (r["company_id"], source, r["currency"]) in shown and not r["stale"]:
            blocks.setdefault((r["company_id"], r["basis"], r["currency"], source), {}).setdefault(r["metric"], []).append(r)
    if not blocks:
        return "No figures yet."
    share, out = max_chars // len(blocks), []
    for (company, basis, currency, source), metrics in blocks.items():
        lines = [f"{company}, {basis}, {currency}, source {source}:"]
        for metric in sorted(metrics, key=relevance):
            cells = [f"{r['period']} {show_number(r['value'], r['unit'])} {r['unit']} [[{r['ref']}]]"
                     for r in sorted(metrics[metric], key=lambda r: r["period"])]
            line = f"- {metric}: " + "; ".join(cells)
            if sum(map(len, lines)) + len(line) > share:
                break
            lines.append(line)
        out.append("\n".join(lines))
    return "\n".join(out)


def show_number(value: str, unit: str = "") -> str:
    """Ratios keep a third decimal: two companies at 0.962x and 0.960x are not equal."""
    number = Decimal(value)
    if number == number.to_integral_value():
        return f"{int(number):,}"
    return f"{number:,.{3 if unit == 'x' else 2}f}".rstrip("0").rstrip(".")


def passage_lines(evidence: Evidence, refs: list[str] | None = None) -> list[str]:
    """Best first. Filings come before web pages."""
    found = [r for r in evidence.values() if r["kind"] == "passage" and not r["stale"] and (refs is None or r["ref"] in refs)]
    found.sort(key=lambda r: (-(r["authority"] or 0), -(r["score"] or 0)))
    return [f"<passage id=\"{r['ref']}\" source=\"{r['title']}\" page=\"{r['page'] or '-'}\">\n"
            f"{r['passage'].replace('<', '(').replace('>', ')')[:1100]}\n</passage>" for r in found[:8]]
