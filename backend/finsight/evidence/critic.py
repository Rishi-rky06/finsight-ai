"""Code checks on every claim. An LLM is asked only about meaning, after these have passed."""

import re
from collections.abc import Callable, Iterable
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from finsight.evidence.store import TOKEN, Evidence, Record
from finsight.schemas import FinancialFact
from finsight_mcp.analysis import metrics
from finsight_mcp.analysis.anomalies import detect

PageText = Callable[[str, int], str | None]  # (document_id, page) -> text of that page, None if not cached

FELL = r"\b(fell|fall|falls|falling|declin\w*|decreas\w*|drop\w*|lower|weaker|down|reduc\w*|shr[aiu]nk\w*)\b"
ROSE = r"\b(rose|rise|rises|rising|grew|grow|growth|increas\w*|higher|improv\w*|up)\b"
CAUSE = (r"\b(because|due to|driven by|drove|caused?|causing|owing to|led to|lead to|as a result of|result(ed)? (of|from)|"
         r"explain\w*|account(s|ed)? for|contribut\w*|attribut\w*|main (driver|reason|cause)|reason|stem\w*|behind|"
         r"pulled|dragged|hurt|reflect\w*|on account of)\b")
DENIAL = (r"\b(not|n't|never|rather than|despite|instead of|cannot|no longer|rejected|ruled out|offset\w*|helped|less cash|"
          r"cushion\w*|supported|partly mitigated)\b")

# Words people use for each cash flow line. The longest match wins, so "trade payables" is not "tax".
LINES: dict[str, str] = {
    "change_receivables": r"receivables?|collections?|customers? pay\w*|unbilled|days sales outstanding|\bdso\b",
    "change_inventories": r"inventor(?:y|ies)|stock levels?|unsold stock",
    "change_payables": r"trade payables?|suppliers?",
    "change_other_liabilities": r"other (financial )?liabilities|provisions",
    "change_other_assets": r"other (financial )?assets|loans",
    "income_taxes_paid": r"tax(es)? (paid|payments?|outflows?)|income tax(es)?|higher tax(es)?",
    "cf_profit": r"net profit|profit for the year|lower profits?|earnings",
}
_NUMBER_WORDS = (r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
                 r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|half|"
                 r"double[ds]?|tripled?)\b[\w\s-]{0,20}\b(per ?cent|percent|crore|million|billion|times)\b")


# Saying that something is missing, or that the question is wrong, needs no source of its own.
ABSENCE = (r"\b(unresolved|premise|no (mention|evidence|figures?|information|data)|not (mention|answer|contain|found|available|"
           r"provide|disclose|state)\w*|absent|missing)\b")
NOTHING_FOUND = r"\b(unresolved|no (mention|evidence|figures?|information|data)|not (mention|contain|provide|disclose|state)\w*)\b"
REASON = CAUSE[:-3] + r"|help\w* by|boosted|thanks to|amid|on the back of|supported by|demand|efficienc\w*)\b"


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\[\"“])", text.strip()) if s.strip()]


def typed_figures(text: str) -> bool:
    """Any digit that is not part of an evidence ID, a year or a fiscal year."""
    text = TOKEN.sub("", text)
    text = re.sub(r"\bFY ?\d{4}(-\d{2})?\b|\bFY ?\d{2}\b|\b(19|20)\d{2}(-\d{2})?\b|\bForm 20-F\b|\b20-F\b", "", text)
    return bool(re.search(r"\d", text) or re.search(_NUMBER_WORDS, text, re.I))


def refs_in(text: str) -> list[str]:
    return list(dict.fromkeys(TOKEN.findall(text)))


# ---- one small function per check; each returns a problem or None --------------------------------

def check_ids(text: str, refs: Iterable[str], evidence: Evidence) -> str | None:
    unknown = [r for r in refs if r not in evidence]
    return f"evidence {', '.join(unknown)} does not exist" if unknown else None


def check_digits(text: str) -> str | None:
    return "a figure was typed instead of referenced" if typed_figures(text) else None


def check_period(text: str, records: list[Record]) -> str | None:
    named = {f"FY{y if len(y) == 4 else '20' + y}" for y in re.findall(r"\bFY ?(\d{4}|\d{2})\b", text)}
    if not named:
        return None
    for r in records:
        if r["kind"] == "passage" or f"[[{r['ref']}]]" not in text:
            continue
        near = {r["period"], metrics.previous(r["period"])} if r["kind"] == "calculation" else {r["period"]}
        if not near & named:
            return f"period mismatch: {r['ref']} is for {r['period']}, the claim is about {', '.join(sorted(named))}"
    return None


def check_basis(text: str, records: list[Record]) -> str | None:
    found = {r["basis"] for r in records if r["kind"] != "passage"} - {"unknown"}
    if len(found) > 1:
        return "basis mismatch: consolidated and standalone figures in one claim"
    for word, other in (("consolidated", "standalone"), ("standalone", "consolidated")):
        if re.search(rf"\b{word}\b", text, re.I) and not re.search(rf"\b{other}\b", text, re.I) and found == {other}:
            return f"basis mismatch: the claim says {word}, the figure is {other}"
    return None


def check_currency(text: str, records: list[Record]) -> str | None:
    found: dict[str, set[str]] = {}
    for r in records:
        if r["kind"] != "passage":
            found.setdefault(r["company_id"], set()).add(r["currency"])
    if any(len(c) > 1 for c in found.values()):
        return "currency mismatch: rupee and dollar figures in one claim"
    all_found = {c for s in found.values() for c in s}
    says_inr = re.search(r"₹|\brupees?\b|\bINR\b|\bcrores?\b", text, re.I)
    says_usd = re.search(r"US\$|\$|\bdollars?\b|\bUSD\b", text)
    if all_found == {"USD"} and says_inr and not says_usd:
        return "currency mismatch: the claim says rupees, the figure is in US dollars"
    if all_found == {"INR"} and says_usd and not says_inr:
        return "currency mismatch: the claim says US dollars, the figure is in rupees"
    return None


def check_fresh(records: list[Record]) -> str | None:
    stale = [r["ref"] for r in records if r["stale"]]
    return f"{', '.join(stale)} comes from a filing that has been replaced" if stale else None


def check_quotes(text: str, records: list[Record]) -> str | None:
    """Words in quotation marks must be in a cited passage."""
    passages = [_plain(r["passage"]) for r in records if r["kind"] == "passage"]
    for quote in re.findall(r"[\"“]([^\"”]{12,})[\"”]", text):
        if not any(_plain(quote) in p for p in passages):
            return "the quoted words are not in the cited passage"
    return None


def check_passage(record: Record, page_text: PageText) -> str | None:
    """The stored passage must really be on the cited page. PDF spacing may differ."""
    if not record.get("document_id"):
        return None
    page = page_text(record["document_id"], record["page"])
    if page is None:
        return None  # the text cache has expired; the passage was copied from it by code
    wanted, page = _plain(record["passage"]), _plain(page)
    if wanted in page:
        return None
    match = SequenceMatcher(None, wanted, page, autojunk=False).find_longest_match()
    return None if match.size >= 0.9 * len(wanted) else f"passage {record['ref']} was not found on page {record['page']}"


def check_fact(record: Record, stored: dict[str, FinancialFact]) -> str | None:
    fact = stored.get(record["fact_id"])
    if fact is None:
        return f"{record['ref']} has no stored source figure"
    same = Decimal(record["value"]) == fact.value and all(
        record[k] == getattr(fact, k) for k in ("metric", "period", "currency", "unit", "basis", "company_id"))
    return None if same else f"{record['ref']} does not match the stored figure"


def check_calculation(record: Record, evidence: Evidence, stored: dict[str, FinancialFact]) -> str | None:
    """Do the calculation again from the stored facts."""
    inputs = [evidence.get(i) for i in record["input_ids"]]
    facts = [stored.get(i["fact_id"]) for i in inputs if i]
    if len(facts) < len(record["input_ids"]) or any(f is None for f in facts):
        return f"{record['ref']} has no stored inputs"
    try:
        found = {f.id: f for f in stored.values() if _same_set(f, facts[0])}  # type: ignore[arg-type]
        table = metrics.index([*found.values(), *(f for f in facts if f)])
    except metrics.MixedFacts:
        return f"{record['ref']} mixes different kinds of figures"
    again = metrics.calculate(table, record["period"]) + detect(table, record["period"])[1]
    if record["metric"].endswith("_cagr"):
        first = min(f.period for f in facts if f)
        c = metrics.cagr(table, record["metric"].removesuffix("_cagr"), first, record["period"])
        again += [c] if c else []
    return None if any(c.metric == record["metric"] and c.value == record["value"] for c in again) \
        else f"{record['ref']} gives a different result when repeated"


def check_direction(text: str, evidence: Evidence) -> str | None:
    """Reject a cause that moved the other way, such as blaming a line that gave more cash than before."""
    for sentence in sentences(text):
        for clause in re.split(r";|, (?:while|whereas|but|although|though|even though)\b|\b(?:while|whereas|although)\b", sentence):
            if not re.search(CAUSE, clause, re.I) or re.search(DENIAL, clause, re.I):
                continue
            down = _cash_went_down(clause if re.search(r"\bcash\b", clause, re.I) else sentence)
            if down is None:
                continue
            for metric, words in LINES.items():
                if not re.search(rf"\b({words})", clause, re.I):
                    continue
                moved = _effect(metric, text, evidence)
                if moved is not None and ((down and moved > 0) or (not down and moved < 0)):
                    name = metric.removeprefix("change_").replace("_", " ")
                    return f"direction mismatch: {name} moved cash the other way compared with the year before"
    return None


def _cash_went_down(text: str) -> bool | None:
    """The direction word nearest to "cash" says which way cash flow is claimed to have moved."""
    cash = [m.start() for m in re.finditer(r"\bcash\b", text, re.I)]
    words = [(min(abs(m.start() - c) for c in cash), down) for down, pattern in ((True, FELL), (False, ROSE))
             for m in re.finditer(pattern, text, re.I)] if cash else []
    return min(words)[1] if words else None


def check_movement(text: str, evidence: Evidence) -> str | None:
    """`revenue rose to [[F9]]` must agree with the year before, and `grew [[C7]]` with the sign of the change."""
    pattern = rf"(?P<word>{FELL}|{ROSE})(?:\s+\w+ly)?(?:\s+(?:to|by))?\s+\[\[(?P<ref>[FC]\d+)\]\]"
    for m in re.finditer(pattern, text, re.I):
        word, ref = m["word"], m["ref"]
        r = evidence.get(ref)
        if r is None or r["kind"] == "passage":
            continue
        if r["kind"] == "calculation":
            change = Decimal(r["value"]) if r["metric"].endswith(("_growth", "_change")) else None
        else:
            old = next((o for o in evidence.values() if o["kind"] == "fact" and o["period"] == metrics.previous(r["period"]) and all(
                o[k] == r[k] for k in ("company_id", "metric", "basis", "currency", "source"))), None)
            change = Decimal(r["value"]) - Decimal(old["value"]) if old else None
        if change and (change > 0) != bool(re.fullmatch(ROSE, word, re.I)):
            return f"direction mismatch: {r['metric'].replace('_', ' ')} moved the other way"
    return None


def check_grounded(sentence: str, evidence: Evidence, claims: list[dict[str, Any]]) -> str | None:
    """A report sentence needs evidence, and a reason needs a passage or a claim that passed the checks."""
    if re.search(ABSENCE, sentence, re.I):
        return None
    refs = set(refs_in(sentence))
    if not refs:
        return "no evidence is cited"
    if not re.search(REASON, sentence, re.I) or any(r[0] == "P" for r in refs):
        return None
    reasoned = {r for c in claims if c["kind"] != "fact" and c["kind"] != "calculation"
                for r in [*refs_in(c["text"]), *c["evidence_ids"]]}
    effects = all(evidence[r].get("metric", "").endswith("_effect") for r in refs if r in evidence)
    return None if refs & reasoned or effects else "a reason is given without a source"


def _effect(metric: str, text: str, evidence: Evidence) -> Decimal | None:
    """The year-on-year cash effect of a line, for the year in the text or the latest one, best source first."""
    rows = [r for r in evidence.values() if r["kind"] == "calculation" and r["metric"] == f"{metric}_effect"]
    named = {f"FY{y}" for y in re.findall(r"\bFY ?(\d{4})\b", text)}
    rows = [r for r in rows if r["period"] in named] or rows
    if not rows or len({r["company_id"] for r in rows}) > 1:
        return None
    best = max(rows, key=lambda r: (evidence[r["input_ids"][0]]["authority"], r["period"]))
    return Decimal(best["value"])


# ---- whole claims ---------------------------------------------------------------------------------

def check_claim(finding: dict[str, Any], evidence: Evidence, stored: dict[str, FinancialFact], page_text: PageText) -> list[str]:
    text = finding["text"]
    refs = list(dict.fromkeys([*refs_in(text), *finding["evidence_ids"]]))
    missing = check_ids(text, refs, evidence)
    if missing:
        return [missing]
    if not refs:
        return ["no evidence was given"] if finding["kind"] != "hypothesis" else []
    records = [evidence[r] for r in refs]
    problems = [check_digits(text), check_period(text, records), check_basis(text, records), check_currency(text, records),
                check_fresh(records), check_quotes(text, records), check_direction(text, evidence), check_movement(text, evidence)]
    for r in records:
        if r["kind"] == "fact":
            problems.append(check_fact(r, stored))
        elif r["kind"] == "calculation":
            problems.append(check_calculation(r, evidence, stored))
        else:
            problems.append(check_passage(r, page_text))
    return [p for p in problems if p]


def contradictions(evidence: Evidence) -> list[dict[str, Any]]:
    """The same figure from two sources, more than 1% apart. The more authoritative one is preferred."""
    seen: dict[tuple, list[Record]] = {}
    for r in evidence.values():
        if r["kind"] == "fact" and not r["stale"]:
            seen.setdefault((r["company_id"], r["metric"], r["period"], r["basis"], r["currency"]), []).append(r)
    out = []
    for rows in seen.values():
        rows.sort(key=lambda r: (-r["authority"], r["title"]))
        best = Decimal(rows[0]["value"])
        for other in rows[1:]:
            value = Decimal(other["value"])
            if abs(best - value) > Decimal("0.01") * max(abs(best), abs(value)):
                out.append({"preferred": rows[0]["ref"], "other": other["ref"], "metric": rows[0]["metric"],
                            "period": rows[0]["period"], "company_id": rows[0]["company_id"]})
    return out


def label(finding: dict[str, Any], evidence: Evidence, verdict: str | None) -> str:
    """The word shown to the reader."""
    refs = {*refs_in(finding["text"]), *finding["evidence_ids"]}
    records = [evidence[r] for r in refs if r in evidence]
    if finding["kind"] == "hypothesis":
        return "Hypothesis"
    absent, premise = re.search(ABSENCE, finding["text"], re.I), "premise" in finding["text"].lower()
    # "The premise is wrong, revenue rose to [[F2]]" is a finding. "The premise is wrong, there is no mention of it" is not.
    if absent and (not premise or (re.search(NOTHING_FOUND, finding["text"], re.I) and not refs_in(finding["text"]))):
        return "Not found in the evidence read"
    quoted = any(r["kind"] == "passage" for r in records)
    if quoted and verdict in ("partly", "insufficient", "contradicts"):
        return {"partly": "Hypothesis", "insufficient": "Unresolved", "contradicts": "Unsupported"}[verdict]
    if finding["kind"] == "interpretation":
        return {"supports": "Interpretation", "partly": "Hypothesis", "insufficient": "Unresolved",
                "contradicts": "Unsupported"}.get(verdict or "", "Interpretation, meaning not checked")
    sources = {r["source"] for r in records} | {evidence[i]["source"] for r in records for i in r.get("input_ids", []) if i in evidence}
    if "yahoo" in sources:
        return "Provider data, not confirmed in a filing"
    return "Calculated" if any(r["kind"] == "calculation" for r in records) else "Verified fact"


def _same_set(a: FinancialFact, b: FinancialFact) -> bool:
    return (a.company_id, a.currency, a.unit, a.basis, a.source) == (b.company_id, b.currency, b.unit, b.basis, b.source)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


