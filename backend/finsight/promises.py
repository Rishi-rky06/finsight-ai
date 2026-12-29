"""What a company planned in one annual report, and what a later one says about it.

Two model calls: one lists the plans, one judges the outcomes. Both must quote. Code throws out every
quote that is not in the passage, so nothing here rests on the model's memory.
"""

import re
from typing import Any, Literal

from finsight.agents.profiles import Profile, system_prompt
from finsight.db import log_event
from finsight.evidence import report, store
from finsight.evidence.critic import typed_figures
from finsight.graph.nodes import Cancelled, Deps
from finsight.llm.gateway import InvalidOutput, Prompt
from finsight.schemas import Budget, Strict
from finsight_mcp.analysis.metrics import previous
from finsight_mcp.companies import get_company
from finsight_mcp.statements import latest_period

LOOK_FOR = ("we plan to expand capacity, target, aim, intend, will invest in the coming years",
            "outlook: expect to reduce debt, improve margin, capital expenditure planned, guidance for next year",
            "our goal is to reach by 2030, committed to achieve in the next five years",
            "new plant under construction, expected to be commissioned, will be completed, proposed to set up",
            "strategy: we aim to grow, launch, enter new markets, over the next three years")
# Words of someone looking ahead. "Performance targets" belong to share options, not to the company's plans.
AHEAD = re.compile(r"\b(plan(?:s|ned|ning)? to|aim(?:s|ing)? to|intends? to|(?<!performance )targets?|goals?|on track|under construction|expect(?:s|ed)? to|"
                   r"proposed? to|committed to|envision(?:s|ed)?|by (?:fy ?|fiscal )?20\d\d|(?:over|in) the (?:next|coming)|"
                   r"will (?:be|invest|add|expand|set up|launch|complete|reach|increase|reduce))\b", re.I)
MAX_PASSAGES = 12
MAX_PROMISES = 5
Topic = Literal["debt", "capex", "margin", "growth", "other"]
FIGURES = {"debt": "total_debt", "capex": "capex", "margin": "operating_margin", "growth": "revenue"}
NOT_FOUND = "Not found in the passages read"
OUTCOMES = {"done": "Done", "partly": "Partly done", "not_done": "Not done", "changed": "Changed", "not_mentioned": NOT_FOUND}


class Promise(Strict):
    topic: Topic
    promise: str
    quote: str
    passage_id: str
    search_words: str


class PromiseList(Strict):
    promises: list[Promise]


class Outcome(Strict):
    promise_number: int
    outcome: Literal["done", "partly", "not_done", "changed", "not_mentioned"]
    quote: str | None
    passage_id: str | None
    reason: str


class OutcomeList(Strict):
    outcomes: list[Outcome]


FINDER = Profile("promises", PromiseList)
JUDGE = Profile("outcomes", OutcomeList)


def years_for(periods: list[str]) -> tuple[str, str]:
    """The year of the plans and the year to check them in. One year in the question means "since then"."""
    last = latest_period()
    if len(periods) >= 2 and periods[0] < periods[-1] and int(periods[-1][2:]) - int(periods[0][2:]) > 1:
        return periods[0], min(periods[-1], last)
    asked = periods[-1] if periods else f"FY{int(last[2:]) - 2}"
    if asked >= last:
        asked = previous(last)
    return asked, last


def is_quoted(quote: str | None, passage: str) -> bool:
    """The same words in the same order. Spaces and marks are ignored, because a PDF splits words at the end of a line."""
    words = re.findall(r"[a-z0-9%]+", (quote or "").lower())
    return len(words) >= 4 and "".join(words) in "".join(re.findall(r"[a-z0-9%]+", passage.lower()))


def cut_to_page(quote: str, passage: str) -> str | None:
    """The longest stretch of a joined-up quote that really stands in the passage, with dots where it was cut.

    Pages with two columns break sentences, and models mend them. Only what is printed together may be shown as a quote."""
    if is_quoted(quote, passage):
        return quote
    words = quote.split()
    runs = [words[i:j] for i in range(len(words)) for j in range(i + 6, len(words) + 1)]
    best = max((r for r in runs if AHEAD.search(" ".join(r)) and is_quoted(" ".join(r), passage)), key=len, default=None)
    return None if best is None else f"{'' if best[0] == words[0] else '… '}{' '.join(best)}{'' if best[-1] == words[-1] else ' …'}"


def _looking_ahead(refs: list[str], evidence: store.Evidence) -> list[str]:
    """Passages about the future, those with the most different such words first. The word search alone also finds accounting notes."""
    words = {r: {" ".join(w.lower().split()) for w in AHEAD.findall(evidence[r]["passage"])} for r in refs}
    return sorted((r for r in refs if words[r]), key=lambda r: -len(words[r]))[:MAX_PASSAGES]


async def run(deps: Deps, session: dict[str, Any]) -> dict[str, Any]:
    """The report for one company. Raises ProvidersUnavailable when no model can answer; the caller pauses."""
    sid, company = session["_id"], get_company(session["company_ids"][0])
    first, last = years_for(session["periods"])
    budget = Budget(**session["budget"])
    allowed = deps.tools.allowed({"filings", "financials"})
    notes: list[str] = []

    async def tool(name: str, purpose: str, **args: Any) -> list[str]:
        if ((await deps.db.sessions.find_one({"_id": sid}, {"cancel_requested": 1})) or {}).get("cancel_requested"):
            raise Cancelled
        await log_event(deps.db, sid, "tool_start", purpose, data={"tool": name, "args": args})
        result = await deps.tools.call(allowed, name, {"company_ids": [company.id], "basis": "consolidated", **args})
        data = result.get("data") or {}
        await log_event(deps.db, sid, "tool", f"{name}: {len(data.get('passages', []))} passages, {len(data.get('facts', []))} figures"
                        if result["ok"] else f"{name} failed: {result['error']}",
                        data={"tool": name, "ok": result["ok"], "purpose": purpose,
                              "documents": [{k: d[k] for k in ("id", "title", "decision", "url")} for d in data.get("documents", []) if d.get("decision")][:6]})
        notes.extend(data.get("notes", []) if result["ok"] else [f"{name} failed: {result['error']}"])
        return await store.add_result(deps.db, sid, data) if result["ok"] else []

    async def ask(profile: Profile, prompt: Prompt) -> Any:
        try:
            return await deps.gateway.complete(sid, profile.name, prompt, profile.schema, budget)
        except InvalidOutput as e:
            await log_event(deps.db, sid, "analyst_failed", f"No usable answer: {e}")
            return None
        finally:
            await deps.db.sessions.update_one({"_id": sid}, {"$set": {"budget": budget.model_dump()}})

    refs = [r for words in LOOK_FOR for r in await tool("research_filings", f"Read what {company.short} planned in {first}", query=words, periods=[first])]
    evidence = await store.load(deps.db, sid)
    refs = _looking_ahead([r for r in dict.fromkeys(refs) if r in evidence and r[0] == "P" and evidence[r]["period"] < last], evidence)
    found = await ask(FINDER, Prompt(system_prompt(FINDER), f"Company: {company.name}. Annual report around {first}.",
                                     store.passage_lines(evidence, refs), f"Question: {session['question']}")) if refs else None
    kept: list[Promise] = []
    dropped: list[Promise] = []
    for p in (found.promises if found else [])[:MAX_PROMISES]:
        # The quote decides: a model that names the wrong passage for real words is corrected.
        ref = next((r for r in refs if is_quoted(p.quote, evidence[r]["passage"])), p.passage_id)
        quote = cut_to_page(p.quote, evidence[ref]["passage"]) if ref in refs else None
        (kept if quote else dropped).append(p.model_copy(update={"passage_id": ref, "quote": quote}) if quote else p)
    await log_event(deps.db, sid, "analyst", f"Plans found: {len(kept)}. Rejected because the quote is not in the report: {len(dropped)}",
                    data={"rejected": [{"quote": p.quote, "passage": p.passage_id} for p in dropped]})

    later: list[list[str]] = []
    for p in kept:
        found_refs = await tool("research_filings", f"Look in the {last} report for: {p.promise}", query=p.search_words, periods=[last])
        evidence = await store.load(deps.db, sid)
        later.append([r for r in found_refs if r[0] == "P" and evidence[r]["period"] == last][:2])
    if kept:
        await tool("calculate_metrics", "Get the figures behind the plans", periods=[first, last])
    evidence = await store.load(deps.db, sid)
    judged: dict[int, Outcome] = {}
    if any(later):
        blocks = [f"PLAN {n}: {p.promise}\nQuote from {evidence[p.passage_id]['period']}: {p.quote}\n" + "\n".join(store.passage_lines(evidence, r))
                  for n, (p, r) in enumerate(zip(kept, later, strict=True), start=1) if r]
        answer = await ask(JUDGE, Prompt(system_prompt(JUDGE), f"Company: {company.name}. Later annual report: {last}.", blocks, "Judge every plan above."))
        judged = {o.promise_number: o for o in answer.outcomes} if answer else {}
    result = _report(session, company.short, first, last, evidence, kept, later, judged, notes, len(dropped))
    await deps.db.sessions.update_one({"_id": sid}, {"$set": {"report": result, "stop_reason": result["stop_reason"]}})
    await log_event(deps.db, sid, "report", f"Report ready with {len(kept)} plans")
    return result


def _report(session: dict[str, Any], name: str, first: str, last: str, evidence: store.Evidence, kept: list[Promise],
            later: list[list[str]], judged: dict[int, Outcome], notes: list[str], dropped: int) -> dict[str, Any]:
    cites, rows = report.Citations(), []
    for n, (p, refs) in enumerate(zip(kept, later, strict=True), start=1):
        o = judged.get(n)
        outcome, quote, ref, reason = NOT_FOUND, None, None, f"The passages read from the {last} report do not mention it."
        if o and o.outcome != "not_mentioned":
            if o.passage_id in refs and is_quoted(o.quote, evidence[o.passage_id]["passage"]):
                outcome, quote, ref = OUTCOMES[o.outcome], o.quote, o.passage_id
                reason = "" if typed_figures(o.reason) else o.reason
            else:
                reason = "The model's answer was dropped, because its quote is not in the report."
        rows.append({"promise": p.quote if typed_figures(p.promise) else p.promise, "quote": p.quote, "n": cites.number(p.passage_id),
                     "period": evidence[p.passage_id]["period"], "outcome": outcome, "outcome_quote": quote,
                     "outcome_n": cites.number(ref) if ref else None, "reason": reason, "figures": _figures(p.topic, evidence, first, last, cites)})
    counts = {o: sum(r["outcome"] == o for r in rows) for o in [*OUTCOMES.values()]}
    listed = ", ".join(f"{c} {o.lower()}" for o, c in counts.items() if c)
    summary = f"{name}'s {first} report: {len(rows)} {'plan was' if len(rows) == 1 else 'plans were'} checked against the {last} report. Result: {listed}." if rows else \
        f"No plan with an exact quote was found in {name}'s {first} report."
    limits = ["Only the passages that match the search were read, so a plan can be mentioned elsewhere in the report.",
              "“Not found” does not mean that a plan was dropped or broken."]
    if dropped:
        limits.append(f"Plans named by the model but left out, because their quotes are not in the report: {dropped}.")
    return {"question": session["question"], "written_by": "code", "partial": False, "sections": [{"title": "Summary", "text": summary}],
            "claims": [], "tables": [], "charts": [], "contradictions": [], "unresolved": [] if rows else [summary], "tests": [], "promises": rows,
            "coverage": report.coverage(evidence), "limitations": limits + list(dict.fromkeys(notes)),
            "stop_reason": "Every plan found was checked." if rows else "The evidence found does not answer the question.",
            "sources": [report.source(n, evidence[ref], evidence, cites) for n, ref in enumerate(cites.order, start=1)],
            "audit": {"rejected_claims": [], "removed_sentences": []}, "disclaimer": report.DISCLAIMER}


def _figures(topic: Topic, evidence: store.Evidence, first: str, last: str, cites: report.Citations) -> str | None:
    """The one figure that belongs to the topic, then and now, from one source."""
    metric = FIGURES.get(topic)
    sets = store.visible_sets(evidence, [first, last])
    found = {}
    for r in evidence.values():
        if r["kind"] != "passage" and r["metric"] == metric and r["period"] in (first, last):
            origin = r if r["kind"] == "fact" else evidence[r["input_ids"][0]]
            if (r["company_id"], origin["source"], r["currency"]) in sets:
                found[r["period"]] = r
    if len(found) < 2 or metric is None:
        return None
    return f"{report.name_of(metric)}: " + ", then ".join(f"{report.show(found[p])} in {p} [{cites.number(found[p]['ref'])}]" for p in (first, last))
