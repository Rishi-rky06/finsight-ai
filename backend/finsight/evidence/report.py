"""Builds the report. Code inserts every figure; the model only supplies connecting words."""

import re
from decimal import Decimal
from typing import Any

from finsight.evidence.critic import (
    NOTHING_FOUND,
    check_basis,
    check_currency,
    check_direction,
    check_grounded,
    check_movement,
    contradictions,
    refs_in,
    sentences,
    typed_figures,
)
from finsight.evidence.explanations import AGAINST
from finsight.evidence.store import TOKEN, Evidence, Record, show_number, visible_sets
from finsight_mcp.analysis.metrics import CASH_FLOW_LINES
from finsight_mcp.companies import is_lender, load_companies

DISCLAIMER = "Research output, not investment advice."
NOTHING_AGAINST = "Nothing in the figures and passages read clearly speaks against it. That does not prove the view right."
NAMES = {
    "revenue": "Revenue", "net_profit": "Net profit", "operating_cash_flow": "Operating cash flow",
    "free_cash_flow": "Free cash flow", "operating_margin": "Operating margin", "net_margin": "Net margin",
    "cash_conversion": "Cash conversion (operating cash flow / net profit)", "receivable_days": "Receivable days",
    "current_ratio": "Current ratio", "debt_to_equity": "Debt to equity", "return_on_equity": "Return on equity",
    "return_on_capital_employed": "Return on capital employed", "revenue_growth": "Revenue growth",
    "net_profit_growth": "Net profit growth", "operating_cash_flow_growth": "Operating cash flow growth",
    "cf_profit": "Profit for the year", "cf_tax_expense": "Tax expense added back",
    "cf_depreciation": "Depreciation added back", "change_receivables": "Receivables and unbilled revenue",
    "change_unbilled": "Unbilled revenue", "change_loans": "Loans and other financial assets",
    "change_other_assets": "Loans and other assets", "change_payables": "Trade payables",
    "change_payables_and_other": "Trade payables, other liabilities and provisions",
    "change_other_financial_liabilities": "Other financial liabilities",
    "change_other_liabilities": "Other liabilities and provisions", "change_contract_liabilities": "Contract liabilities",
    "income_taxes_paid": "Income taxes paid", "change_inventories": "Inventories", "inventory_days": "Inventory days",
    "unusual_items": "Unusual items before tax", "unusual_share": "Unusual items as a share of profit before tax",
    "discontinued_profit": "Profit from discontinued operations",
    "discontinued_share": "Discontinued operations as a share of net profit",
    "operating_margin_change": "Change in operating margin",
}
KEY_FIGURES = ["revenue", "net_interest_income", "net_profit", "operating_cash_flow", "free_cash_flow", "revenue_growth", "net_interest_income_growth",
               "net_profit_growth",
               "operating_cash_flow_growth", "operating_margin", "net_margin", "cash_conversion", "receivable_days",
               "return_on_equity", "debt_to_equity"]


COVERAGE = {"filing": "Company filing read", "edgar": "Official SEC figures only, no filing read",
            "yahoo": "Basic figures from Yahoo Finance only, no filing read", "web": "Web pages only"}

FALL_BEFORE = r"\b(fell|fall|falling|declined?|decreased?|dropped|down|shrank)( of| by)?\s*$"


def name_of(metric: str) -> str:
    if metric.endswith("_change") and metric not in NAMES:
        return f"Change in {name_of(metric.removesuffix('_change')).lower()}"
    if metric.endswith("_effect"):
        return f"{name_of(metric.removesuffix('_effect'))}, effect on cash"
    return NAMES.get(metric, metric.replace("_", " ").capitalize())


def show(r: Record) -> str:
    """`₹22,467 crore`, `-5.9%`, `US$2,853 million`, `0.93x`."""
    number, unit = show_number(r["value"], r["unit"]), r["unit"]
    if unit == "%":
        return f"{r['value']}%"
    if unit == "x":
        return f"{number}x"
    if unit == "points":
        return f"{number} percentage points"
    if unit == "days":
        return f"{number} days"
    sign, number = ("-", number[1:]) if number.startswith("-") else ("", number)
    return f"{sign}{'₹' if r['currency'] == 'INR' else 'US$'}{number} {unit}"


class Citations:
    """Numbers sources in the order the reader meets them."""

    def __init__(self) -> None:
        self.order: list[str] = []

    def number(self, ref: str) -> int:
        if ref not in self.order:
            self.order.append(ref)
        return self.order.index(ref) + 1


def insert_figures(text: str, evidence: Evidence, cites: Citations) -> str:
    """`[[F12]]` becomes the value, its unit, its year unless the sentence says it, and a citation."""
    out = []
    for sentence in sentences(text):
        years = set(re.findall(r"FY\d{4}", TOKEN.sub("", sentence)))

        def swap(m: re.Match[str], years: set[str] = years) -> str:
            r = evidence[m.group(1)]
            mark = f"[{cites.number(r['ref'])}]"
            if r["kind"] == "passage":
                return mark
            before = m.string[: m.start()].rsplit("]]", 1)[-1]
            said = years == {r["period"]} or r["period"] in before or re.match(rf"\s*(in|for) {r['period']}", m.string[m.end():])
            value = show(r)
            if value.startswith("-") and re.search(FALL_BEFORE, m.string[:m.start()], re.I):
                value = value[1:]  # "fell 5.9%", not "fell -5.9%"
            return f"{value}{'' if said else f' in {r["period"]}'} {mark}"
        done = TOKEN.sub(swap, sentence)
        done = _readable(done)
        out.append(re.sub(r"\(\s*(\[\d+\])\s*\)", r"\1", re.sub(r"(\d%)\s*(%|per ?cent|percent)", r"\1", done)))
    return " ".join(out)


def drop_unrelated(sentence: str, evidence: Evidence) -> str:
    """"How much X earned is unresolved [[F3]]" must not show X's revenue: that figure is not about what was not found."""
    if not re.search(NOTHING_FOUND, sentence, re.I):
        return sentence
    said = set(re.findall(r"[a-z]{4,}", TOKEN.sub("", sentence).lower()))

    def keep(m: re.Match[str]) -> str:
        r = evidence.get(m.group(1))
        about = r is None or r["kind"] == "passage" or said & set(re.findall(r"[a-z]{4,}", name_of(r["metric"]).lower()))
        return m.group() if about else ""
    return re.sub(r"\s+([.,;])", r"\1", re.sub(r"[ ,]*,(?=\s*(?:[.,;]|$))", "", " ".join(TOKEN.sub(keep, sentence).split())))


def clean(text: str, evidence: Evidence, removed: list[dict[str, str]],
          claims: list[dict[str, Any]] | None = None) -> str:
    """Drop any sentence that types a figure, cites nothing real, mixes units, gets a direction wrong or, when the
    accepted `claims` are given, says something without evidence."""
    kept = []
    for s in (drop_unrelated(s, evidence) for s in sentences(text)):
        unknown = [r for r in refs_in(s) if r not in evidence]
        records = [evidence[r] for r in refs_in(s) if r in evidence]
        reason = (f"unknown evidence {', '.join(unknown)}" if unknown else
                  "a typed figure" if typed_figures(s) else
                  check_basis(s, records) or check_currency(s, records) or check_direction(s, evidence) or check_movement(s, evidence)
                  or (check_grounded(s, evidence, claims) if claims is not None else None))
        if not reason and not re.search(r"[A-Za-z]{3}", TOKEN.sub("", s)):
            reason = "only a figure, without a statement"
        if reason:
            removed.append({"text": s, "reason": reason})
        else:
            kept.append(s)
    return " ".join(kept)


def build(question: str, draft: dict[str, str] | None, claims: list[dict[str, Any]], evidence: Evidence,
          anomalies: list[dict[str, Any]], gaps: list[dict[str, Any]], notes: list[str], stop_reason: str,
          periods: list[str], tests: list[dict[str, Any]] | None = None, challenge: bool = False) -> dict[str, Any]:
    """The finished report as data. `draft` is None when no call was left, and code writes the text."""
    removed: list[dict[str, str]] = []
    cites = Citations()
    accepted = [c for c in claims if c["label"] not in ("Unsupported", "Unresolved")]
    by_code = draft is None
    draft = draft or code_draft(accepted, evidence, anomalies, periods)
    texts = {k: clean(draft[k], evidence, removed, None if k == "risks" else accepted) for k in ("summary", "what_changed_and_why", "counter_arguments", "risks")}
    if not texts["summary"]:  # everything the model wrote was removed
        fallback = code_draft(accepted, evidence, anomalies, periods)
        texts["summary"], by_code = clean(fallback["summary"], evidence, removed), True
    if not by_code and not challenge and re.search(r"\bcash\b", question, re.I):
        add_lines(texts, evidence, periods)
    titles = {"summary": "Summary", "what_changed_and_why": "What changed and why", "counter_arguments": "Counter-arguments",
              "risks": "Risks"}
    if challenge:  # the evidence against comes first
        if not texts["counter_arguments"] and not any(t["verdict"] == AGAINST for t in tests or []):
            texts["counter_arguments"] = NOTHING_AGAINST
        titles |= {"what_changed_and_why": "Evidence for your view", "counter_arguments": "Evidence against your view"}
        texts = {k: texts[k] for k in ("summary", "counter_arguments", "what_changed_and_why", "risks")}
    sections = [{"title": titles[k], "text": insert_figures(t, evidence, cites)} for k, t in texts.items() if t]
    shown_claims = [{"text": insert_figures(c["text"], evidence, cites), "label": c["label"], "reason": c.get("reason"),
                     "refs": [cites.number(r) for r in dict.fromkeys([*refs_in(c["text"]), *c["evidence_ids"]]) if r in evidence]}
                    for c in accepted]
    shown_tests = [{"name": t["name"], "verdict": t["verdict"], "text": insert_figures(t["text"], evidence, cites)} for t in tests or []]
    tables = [t for t in (key_figures(evidence, periods, cites), cash_lines(evidence, periods, cites)) if t]
    conflicts = [_conflict(c, evidence, cites) for c in contradictions(evidence)]
    unresolved = [g["question"] for g in gaps if g["critical"] or g.get("unresolved")]
    unresolved += [TOKEN.sub("", c["text"]).strip() for c in claims if c["label"] == "Unresolved"]
    if not accepted and not tables:
        unresolved = unresolved or [question]
    return {
        "question": question, "written_by": "code" if by_code else "model", "sections": sections, "claims": shown_claims,
        "tables": tables, "charts": charts(evidence, periods), "contradictions": conflicts, "unresolved": unresolved,
        "coverage": coverage(evidence), "tests": shown_tests,
        "limitations": limitations(evidence, cites, notes, claims, by_code, periods), "stop_reason": stop_reason,
        "sources": [source(n, evidence[ref], evidence, cites) for n, ref in enumerate(cites.order, start=1)],
        "audit": {"rejected_claims": [{"text": c["text"], "reasons": c["problems"] or [c.get("reason") or "not supported"]}
                                      for c in claims if c["label"] == "Unsupported"], "removed_sentences": removed},
        "disclaimer": DISCLAIMER,
    }


def add_lines(texts: dict[str, str], evidence: Evidence, periods: list[str]) -> None:
    """If the text leaves out one of the two lines that moved cash flow most, or all that moved it the other way, say so."""
    effects = drivers(evidence, periods)
    if not effects:
        return
    cash = _rows(evidence, periods).get((effects[0]["company_id"], "operating_cash_flow"), {})
    year = effects[0]["period"]
    old = cash.get(f"FY{int(year[2:]) - 1}")
    if year not in cash or old is None:
        return
    fell = Decimal(cash[year]["value"]) < Decimal(old["value"])
    down = [r for r in effects if Decimal(r["value"]) < 0]
    up = [r for r in reversed(effects) if Decimal(r["value"]) > 0]
    with_it, against = (down, up) if fell else (up, down)
    said = set(refs_in(" ".join(texts.values())))
    if with_it and not {r["ref"] for r in with_it[:2]} <= said:
        texts["what_changed_and_why"] = (f"{texts['what_changed_and_why']} In order of size, the cash flow lines that "
                                         f"{'reduced' if fell else 'added'} cash most were {_listed(with_it[:4])}.").strip()
    if against and not {r["ref"] for r in against} & said:
        texts["counter_arguments"] = (f"{texts['counter_arguments']} These lines moved the other way, so they are not the "
                                      f"cause: {_listed(against[:4])}.").strip()


def _listed(rows: list[Record]) -> str:
    return "; ".join(f"{name_of(r['metric'].removesuffix('_effect')).lower()} [[{r['ref']}]]" for r in rows)


def source(n: int, r: Record, evidence: Evidence, cites: Citations) -> dict[str, Any]:
    out = {"n": n, "ref": r["ref"], "kind": r["kind"], "title": r["title"], "url": r.get("url"), "page": r.get("page"),
           "source": r["source"], "company_id": r.get("company_id"), "period": r.get("period")}
    if r["kind"] == "calculation":
        out |= {"value": show(r), "metric": name_of(r["metric"]), "formula": _readable(r["formula"]), "warning": r["warning"],
                "inputs": [{"ref": i, "text": f"{name_of(evidence[i]['metric'])} {evidence[i]['period']}: {show(evidence[i])}",
                            "title": evidence[i]["title"], "url": evidence[i]["url"]} for i in r["input_ids"]]}
    elif r["kind"] == "fact":
        out |= {"value": show(r), "metric": name_of(r["metric"]), "label": r["label"], "basis": r["basis"],
                "printed_as": f"{r['reported_value']} {r['reported_unit']}"}
    else:
        out |= {"passage": r["passage"], "section": r.get("section"), "printed_page": r.get("printed_page"),
                "published_at": r.get("published_at")}
    return out


def _readable(formula: str) -> str:
    return re.sub(r"[a-z]+(?:_[a-z]+)+", lambda m: name_of(m.group()).lower(), formula)


def _rows(evidence: Evidence, periods: list[str]) -> dict[tuple[str, str], dict[str, Record]]:
    """(company, metric) -> period -> record, from the best source set of each company."""
    sets = visible_sets(evidence, periods)
    out: dict[tuple[str, str], dict[str, Record]] = {}
    for r in evidence.values():
        if r["kind"] == "passage" or r["stale"] or (periods and r["period"] not in periods):
            continue
        origin = r if r["kind"] == "fact" else evidence[r["input_ids"][0]]
        if (r["company_id"], origin["source"], r["currency"]) in sets:
            out.setdefault((r["company_id"], r["metric"]), {})[r["period"]] = r
    return out


def key_figures(evidence: Evidence, periods: list[str], cites: Citations) -> dict[str, Any] | None:
    found = _rows(evidence, periods)
    years = sorted({p for rows in found.values() for p in rows})
    companies = sorted({c for c, _ in found})
    rows = [{"company": company, "name": name_of(m), "cells": [_cell(found[company, m].get(y), cites) for y in years]}
            for m in KEY_FIGURES for company in companies if (company, m) in found]
    return {"title": "Key figures", "columns": years, "rows": rows} if rows else None


def cash_lines(evidence: Evidence, periods: list[str], cites: Citations) -> dict[str, Any] | None:
    """Every cash flow line for the latest change, biggest negative effect first."""
    effects = drivers(evidence, periods)
    if not effects:
        return None
    rows = []
    for r in effects:
        new, old = (evidence[i] for i in r["input_ids"])
        rows.append({"company": r["company_id"], "name": name_of(r["metric"].removesuffix("_effect")),
                     "cells": [_cell(old, cites), _cell(new, cites), _cell(r, cites)]})
    year = effects[0]["period"]
    return {"title": f"What moved operating cash flow in {year}", "columns": [f"FY{int(year[2:]) - 1}", year, "Effect on cash"],
            "rows": rows, "note": "Main lines only, so the effects do not add up to the full change. A negative effect "
                                  "means less cash than the year before."}


def drivers(evidence: Evidence, periods: list[str]) -> list[Record]:
    """Year-on-year effects of the cash flow lines for the latest year of a single company."""
    found = {k: v for k, v in _rows(evidence, periods).items() if k[1] in {f"{m}_effect" for m in CASH_FLOW_LINES}}
    if not found or len({c for c, _ in found}) > 1:
        return []
    year = max(p for rows in found.values() for p in rows)
    return sorted((rows[year] for rows in found.values() if year in rows), key=lambda r: Decimal(r["value"]))


def _cell(r: Record | None, cites: Citations) -> dict[str, Any] | None:
    return {"text": show(r), "n": cites.number(r["ref"])} if r else None


def charts(evidence: Evidence, periods: list[str]) -> list[dict[str, Any]]:
    """Two charts: revenue beside operating cash flow, and the effect of each cash flow line."""
    found, out = _rows(evidence, periods), []
    for company in sorted({c for c, m in found if m == "operating_cash_flow"}):
        cash, revenue = found[company, "operating_cash_flow"], found.get((company, "revenue"), {})
        any_row = next(iter(cash.values()))
        if len(cash) > 1:
            out.append({"kind": "trend", "company": company, "unit": f"{any_row['currency']} {any_row['unit']}",
                        "title": "Revenue and operating cash flow",
                        "data": [{"period": p, "operating_cash_flow": float(cash[p]["value"]),
                                  "revenue": float(revenue[p]["value"]) if p in revenue else None} for p in sorted(cash)]})
    effects = drivers(evidence, periods)
    if effects:
        out.append({"kind": "drivers", "company": effects[0]["company_id"], "title": f"Effect of each cash flow line, {effects[0]['period']}",
                    "unit": f"{effects[0]['currency']} {effects[0]['unit']}",
                    "data": [{"name": name_of(r["metric"].removesuffix("_effect")), "effect": float(r["value"])} for r in effects]})
    return out


def _conflict(c: dict[str, Any], evidence: Evidence, cites: Citations) -> str:
    a, b = evidence[c["preferred"]], evidence[c["other"]]
    return (f"{name_of(c['metric'])} {c['period']}: {show(a)} [{cites.number(a['ref'])}] against {show(b)} "
            f"[{cites.number(b['ref'])}]. The first is used, because its source is more authoritative or more recent.")


def limitations(evidence: Evidence, cites: Citations, notes: list[str], claims: list[dict[str, Any]], by_code: bool,
                periods: list[str]) -> list[str]:
    out = []
    if len({currency for _, _, currency in visible_sets(evidence, periods)}) > 1:
        out.append("Some companies are shown in US dollars and others in rupees. Do not compare those amounts or growth rates.")
    used = [evidence[r] for r in cites.order]
    origins = {r["source"] for r in used} | {evidence[i]["source"] for r in used for i in r.get("input_ids", [])}
    if "yahoo" in origins:
        out.append("Some figures come from Yahoo Finance and are not confirmed in a filing.")
    if any("not checked" in c["label"] for c in claims):
        out.append("Interpretations marked “meaning not checked” passed the code checks only.")
    if any(is_lender(r["company_id"]) for r in evidence.values() if r.get("company_id")):
        out.append("For banks, lenders and insurers, net profit and net interest income are used. Revenue from data providers, cash flow "
                   "ratios and working capital ratios are left out, because they do not mean the same there.")
    if by_code:
        out.append("This text was assembled by code from checked evidence, without a language model.")
    return out + list(dict.fromkeys(notes))


def short_name(company_id: str) -> str:
    company = load_companies().get(company_id)
    return company.short if company else company_id


def coverage(evidence: Evidence) -> list[dict[str, str]]:
    """What each company's answer rests on, so that basic figures are not mistaken for a read filing."""
    out = []
    for company in sorted({r["company_id"] for r in evidence.values() if r.get("company_id") and r["kind"] != "calculation"}):
        origins = {r["source"] for r in evidence.values() if r.get("company_id") == company and r["kind"] != "calculation"}
        level = next((s for s in ("filing", "edgar", "yahoo") if s in origins), "web")
        out.append({"company": company, "name": short_name(company), "level": level, "text": COVERAGE[level]})
    return out


def code_draft(claims: list[dict[str, Any]], evidence: Evidence, anomalies: list[dict[str, Any]], periods: list[str]) -> dict[str, str]:
    """A plain report from facts alone, for when no LLM call is left."""
    found = _rows(evidence, periods)
    summary = []
    for company in sorted({c for c, _ in found}):
        parts = []
        for m in ("revenue", "net_profit", "operating_cash_flow"):
            rows = found.get((company, m), {})
            if len(rows) >= 2:
                old, new = (rows[p] for p in sorted(rows)[-2:])
                up = Decimal(new["value"]) >= Decimal(old["value"])
                parts.append(f"{name_of(m).lower()} {'rose' if up else 'fell'} from [[{old['ref']}]] to [[{new['ref']}]]")
        if parts:
            summary.append(f"{short_name(company)}: {'; '.join(parts)}.")
    effects = drivers(evidence, periods)
    why = counter = ""
    if effects:
        down = [r for r in effects if Decimal(r["value"]) < 0][:4]
        up_lines = [r for r in reversed(effects) if Decimal(r["value"]) > 0][:3]
        if down:
            why = f"The lines that gave less cash than the year before, largest first: {_listed(down)}."
        if up_lines:
            counter = f"These lines gave more cash than the year before: {_listed(up_lines)}."
    checked = [c["text"] if refs_in(c["text"]) else c["text"].rstrip(".") + "".join(f" [[{r}]]" for r in c["evidence_ids"][:3]) + "."
               for c in claims if c["kind"] == "interpretation"]
    return {"summary": " ".join(summary) or "The evidence found does not answer this question.",
            "what_changed_and_why": " ".join([why, *checked]).strip(), "counter_arguments": counter, "risks": ""}
