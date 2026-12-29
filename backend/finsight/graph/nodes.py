"""The steps of one investigation. Each takes the state and returns what changed."""

import asyncio
import hashlib
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from finsight.agents.profiles import (
    ANALYST,
    CHALLENGE_WRITER,
    CRITIC,
    PLANNER,
    WRITER,
    Profile,
    as_json,
    system_prompt,
    tool_lines,
)
from finsight.db import log_event
from finsight.evidence import critic as checks
from finsight.evidence import explanations, report, store
from finsight.graph.state import ResearchState
from finsight.llm.gateway import BudgetExceeded, Gateway, InvalidOutput, Prompt
from finsight.schemas import (
    AnalystOutput,
    Budget,
    CriticOutput,
    PlanStep,
    ResearchPlan,
    ToolArgs,
)
from finsight.tool_client import TOOL_GROUPS, ToolClient
from finsight_mcp.companies import MAX_COMPANIES, is_lender, load_companies
from finsight_mcp.documents.cache import Cache
from finsight_mcp.documents.extract import readable_text
from finsight_mcp.facts import load_facts
from finsight_mcp.statements import latest_period

MAX_STEPS = 6
PARALLEL_TOOLS = 3
SOURCE_GROUPS = {"filing": {"filings"}, "financials": {"financials"}, "web": {"web"}}
FILING_GAP = "cause-from-filing"
MISSING_GAP = "missing-figures"


class Cancelled(Exception):
    pass


@dataclass
class Deps:
    db: AsyncDatabase
    gateway: Gateway
    tools: ToolClient
    cache: Cache


Update = dict[str, Any]


def step(fn: Callable[["Nodes", ResearchState, Budget], Awaitable[Update]]) -> Callable[["Nodes", ResearchState], Awaitable[Update]]:
    """Around every node: stop if cancelled, keep the clock, and save the budget."""
    async def run(self: "Nodes", state: ResearchState) -> Update:
        sid = state["session_id"]
        session = await self.deps.db.sessions.find_one({"_id": sid}, {"cancel_requested": 1})
        if session and session.get("cancel_requested"):
            raise Cancelled
        budget, started = Budget(**state["budget"]), time.monotonic()
        update = await fn(self, state, budget)
        budget.seconds += time.monotonic() - started
        update |= {"budget": budget.model_dump(), "calls_left": budget.calls_left}
        await self.deps.db.sessions.update_one({"_id": sid}, {"$set": {"budget": budget.model_dump()}})
        return update
    run.__name__ = fn.__name__
    return run


class Nodes:
    def __init__(self, deps: Deps):
        self.deps = deps

    async def ask(self, profile: Profile, state: ResearchState, prompt: Prompt, budget: Budget) -> Any:
        return await self.deps.gateway.complete(state["session_id"], profile.name, prompt, profile.schema, budget)

    async def log(self, state: ResearchState, type: str, summary: str, **data: Any) -> None:
        await log_event(self.deps.db, state["session_id"], type, summary, data=data)

    # ---- Planner ------------------------------------------------------------------------------

    @step
    async def planner(self, state: ResearchState, budget: Budget) -> Update:
        replanning = bool(state["plan"])
        open_gaps = [g for g in state["gaps"] if g["critical"] and g["key"] not in state["tried_gaps"]]
        groups = set(TOOL_GROUPS) if not replanning else \
            set().union(*(SOURCE_GROUPS[g["suggested_source"]] for g in open_gaps)) or {"filings", "financials"}
        if state["options"].get("no_documents"):
            groups -= {"filings"}
        allowed = self.deps.tools.allowed(groups)
        mode = state["options"].get("mode")
        body = [f"TOOLS\n{tool_lines(self.deps.tools.descriptions, self.deps.tools.schemas, allowed)}",
                f"Latest fiscal year with results: {latest_period()}. "
                f"Companies: {_company_lines(state)}. Years: {', '.join(state['periods']) or 'none'}."]
        if replanning:
            old = state["plan"]
            body += [f"REPLAN. Earlier plan covered {old['company_ids']} {old['periods']}, intent {old['intent']}.",
                     "Open gaps: " + as_json([{k: g[k] for k in ("key", "question", "suggested_source")} for g in open_gaps]),
                     "Unexpected movements: " + ("; ".join(a["message"] for a in state["anomalies"]) or "none"),
                     "Findings so far: " + " | ".join(f["text"] for f in state["findings"][:5])]
            if state["failed_critical"]:
                body.append("Rejected claims: " + "; ".join(v["reason"] for v in state["verdicts"] if v["label"] == "Unsupported"))
        if mode == "challenge":
            body.append("The user states an opinion and wants it tested. Look for evidence against it as well as for it.")
        if state["observations"]:
            body.append("Tool notes: " + "; ".join(state["observations"][-6:]))
        prompt = Prompt(system_prompt(PLANNER), "\n\n".join(body), question=f"Question: {state['question']}")
        try:
            if state["options"].get("single_agent"):  # ablation: fixed tools, then one model call does the thinking
                raise BudgetExceeded("single-agent run")
            if mode == "case" and not replanning:  # a case always starts with the same figures, so no call is needed
                raise BudgetExceeded("a case starts from a warning")
            plan = _tidy(await self.ask(PLANNER, state, prompt, budget), state, allowed)
            if not plan["steps"] and not plan["stop"]:
                plan = default_plan(state, plan, open_gaps, allowed)
        except (InvalidOutput, BudgetExceeded) as e:
            if mode != "case" or replanning:
                await self.log(state, "plan_default", f"Using the default plan: {e}")
            plan = default_plan(state, state["plan"], open_gaps, allowed)
        if mode:
            plan["intent"] = "investigate"
        update: Update = {"plan": plan, "failed_critical": False}
        if replanning:
            plan["intent"] = state["plan"]["intent"]
            update |= {"cycle": state["cycle"] + 1, "tried_gaps": [*state["tried_gaps"], *(g["key"] for g in open_gaps)]}
            await self.log(state, "replan", f"Replanned: {plan['reason']}", plan=plan, gaps=open_gaps,
                           anomalies=[a["message"] for a in state["anomalies"]])
        else:
            await self.log(state, "plan", plan["reason"], plan=plan)
        await self.deps.db.sessions.update_one({"_id": state["session_id"]}, {"$set": {"plan": plan}, "$push": {"plans": plan}})
        return update

    # ---- Tools --------------------------------------------------------------------------------

    @step
    async def run_tools(self, state: ResearchState, budget: Budget) -> Update:
        plan, hashes, notes = state["plan"], list(state["call_hashes"]), list(state["observations"])
        steps = [PlanStep(**s) for s in plan["steps"]]
        if state["cycle"] == 0 and not any(s.tool == "detect_anomalies" for s in steps):
            # Looking for the unexpected is not optional, so code adds it when the plan does not.
            steps.append(_step("check", "detect_anomalies", "Check for unexpected movements", company_ids=plan["company_ids"],
                               periods=plan["periods"], basis=_basis(plan)))
        allowed = self.deps.tools.allowed(set(TOOL_GROUPS))
        todo: list[PlanStep] = []
        for s in steps:
            key = hashlib.sha1(f"{s.tool}{as_json(dict(sorted(s.args.present().items())))}".encode()).hexdigest()[:16]
            if key in hashes:
                notes.append(f"{s.tool} already ran with the same arguments")
            elif budget.tool_calls >= budget.max_tool_calls or \
                    (s.tool == "web_search" and budget.web_searches >= budget.max_web_searches):
                notes.append(f"{s.tool} was skipped: the session's tool limit was reached")
            else:
                hashes.append(key)
                budget.tool_calls += 1
                budget.web_searches += s.tool == "web_search"
                todo.append(s)
        gate = asyncio.Semaphore(PARALLEL_TOOLS)

        async def run(s: PlanStep) -> tuple[PlanStep, dict[str, Any]]:
            async with gate:
                started = time.monotonic()
                await self.log(state, "tool_start", s.purpose, tool=s.tool, args=s.args.present())
                result = await self.deps.tools.call(allowed, s.tool, s.args.present())
                data = result.get("data") or {}
                summary = f"{s.tool}: {_describe(data)}" if result["ok"] else f"{s.tool} failed: {result['error']}"
                await self.log(state, "tool", summary, tool=s.tool, ok=result["ok"], purpose=s.purpose,
                               seconds=round(time.monotonic() - started, 1), downloads=data.get("downloads", 0),
                               documents=[{k: d[k] for k in ("id", "title", "score", "decision", "url")}
                                          for d in data.get("documents", []) if d.get("decision")][:8])
                return s, result
        anomalies = list(state["anomalies"])

        async def run_all(batch: list[PlanStep]) -> None:
            for s, result in await asyncio.gather(*(run(s) for s in batch)):
                if not result["ok"]:
                    notes.append(f"{s.tool} failed: {result['error']}")
                    continue
                data = result["data"]
                await store.add_result(self.deps.db, state["session_id"], data)
                notes.extend(data.get("notes", []))
                seen = {(a["rule"], a["company_id"], a["period"]) for a in anomalies}
                anomalies.extend({k: a[k] for k in ("rule", "company_id", "period", "message")} for a in data.get("anomalies", [])
                              if (a["rule"], a["company_id"], a["period"]) not in seen and a["period"] in plan["periods"])
        await run_all(todo)
        missing = _missing_figures(plan, await store.load(self.deps.db, state["session_id"]))
        if missing and "missing" not in hashes and "extract_financial_tables" in allowed and not state["options"].get("no_documents") \
                and not any(s.tool == "extract_financial_tables" for s in todo) and budget.tool_calls < budget.max_tool_calls:
            # Data providers lack some years. The filing has them, and reading it needs no model call.
            budget.tool_calls += 1
            hashes.append("missing")
            await run_all([_step("missing", "extract_financial_tables", f"Read figures the data provider lacks: {_years(missing)}",
                                 company_ids=sorted({c for c, _ in missing}), periods=plan["periods"], basis=_basis(plan))])
        return {"call_hashes": hashes, "observations": list(dict.fromkeys(notes)), "anomalies": anomalies}

    # ---- Analyst ------------------------------------------------------------------------------

    @step
    async def analyst(self, state: ResearchState, budget: Budget) -> Update:
        evidence = await store.load(self.deps.db, state["session_id"])
        plan = state["plan"]
        body = [f"Intent: {plan['intent']}. Years: {', '.join(plan['periods'])}.",
                "FIGURES\n" + store.table(evidence, state["question"], plan["periods"]),
                "UNEXPECTED MOVEMENTS\n" + ("\n".join(f"- {a['company_id']} {a['period']}: {a['message']}" for a in state["anomalies"]) or "none"),
                *_ranked_lines(evidence, plan),
                *_tested(state, evidence),
                "Gaps already tried: " + (", ".join(state["tried_gaps"]) or "none")]
        challenge = state["options"].get("mode") == "challenge"
        if challenge:
            body.append("The user states an opinion. Give findings against it first, then findings for it.")
        if plan["intent"] == "overview":
            body.append("This is an overview: give facts and calculations only. Give a critical gap only if the evidence does not answer the question.")
        if state["observations"]:
            body.append("Tool notes: " + "; ".join(state["observations"][-5:]))
        prompt = Prompt(system_prompt(ANALYST), "\n\n".join(body), store.passage_lines(evidence), f"Question: {state['question']}")
        try:
            out: AnalystOutput = await self.ask(ANALYST, state, prompt, budget)
        except (InvalidOutput, BudgetExceeded) as e:
            await self.log(state, "analyst_failed", f"No usable analysis: {e}")
            out = AnalystOutput(possible_explanations=[], findings=[], gaps=[])
        gaps = [g.model_dump() for g in out.gaps[:4]]
        if plan["intent"] == "overview":
            for g in gaps:  # shown as unresolved, but an overview does not replan
                g["unresolved"], g["critical"] = g["critical"], False
        read_filing = any(r["kind"] == "passage" and r["source"] == "filing" for r in evidence.values())
        wants_filing = any(g["critical"] and g["suggested_source"] == "filing" for g in gaps)
        if state["options"].get("no_documents"):
            for g in gaps:
                g["suggested_source"] = "web" if g["suggested_source"] == "filing" else g["suggested_source"]
        elif plan["intent"] == "investigate" and (state["anomalies"] or challenge) and not read_filing and not wants_filing \
                and FILING_GAP not in state["tried_gaps"]:
            # A cause may not be stated from figures alone: someone has to read what the company says.
            gaps.append({"key": FILING_GAP, "question": f"What does the filing say about this: {state['anomalies'][0]['message'].rstrip('.')}?"
                         if state["anomalies"] else "What reasons does the filing give for the main movements?",
                         "why_it_matters": "The figures show the movement but not its cause", "suggested_source": "filing",
                         "critical": True})
        missing = _missing_figures(plan, evidence)
        if missing:  # the filings were tried too, so the report says what is missing
            dollars = any(r["kind"] == "fact" and r["currency"] == "USD" for r in evidence.values())
            gaps.append({"key": MISSING_GAP, "question": f"No {'rupee ' if dollars or len(plan['company_ids']) > 1 else ''}figures were found for {_years(missing)}.", "why_it_matters": "",
                         "suggested_source": "filing", "critical": False, "unresolved": True})
        findings = [{"id": f"c{i}", **f.model_dump()} for i, f in enumerate(out.findings[:6], start=1)]
        await self.log(state, "analyst", f"Findings: {len(findings)}. Open questions: {sum(g['critical'] for g in gaps)}",
                       explanations=out.possible_explanations[:5], gaps=gaps)
        return {"findings": findings, "gaps": gaps, "explanations": out.possible_explanations[:5]}

    # ---- Critic -------------------------------------------------------------------------------

    @step
    async def critic(self, state: ResearchState, budget: Budget) -> Update:
        evidence = await store.load(self.deps.db, state["session_id"])
        verdicts: list[dict[str, Any]] = []
        if state["options"].get("no_critic"):
            verdicts = [{"claim_id": f["id"], "problems": [], "verdict": None, "reason": None} for f in state["findings"]]
        else:
            fact_ids = [r["fact_id"] for r in evidence.values() if r["kind"] == "fact"]
            stored = {f.id: f for f in await load_facts(self.deps.db, id={"$in": fact_ids})}
            pages = await self._pages(evidence)
            verdicts = [{"claim_id": f["id"], "verdict": None, "reason": None,
                         "problems": checks.check_claim(f, evidence, stored, lambda d, n: pages.get((d, n)))}
                        for f in state["findings"]]
        by_id = {v["claim_id"]: v for v in verdicts}
        judge = [f for f in state["findings"] if not by_id[f["id"]]["problems"] and (f["kind"] == "interpretation" or any(
            r[0] == "P" for r in [*checks.refs_in(f["text"]), *f["evidence_ids"]]))]
        # The last call is kept for the writer, and an overview is not worth one.
        if judge and budget.calls_left >= 2 and state["plan"]["intent"] != "overview" \
                and not state["options"].keys() & {"no_critic", "single_agent"}:
            await self._judge(state, budget, judge, evidence, by_id)
        for f in state["findings"]:
            v = by_id[f["id"]]
            v["label"] = "Unsupported" if v["problems"] else checks.label(f, evidence, v["verdict"])
            if v["problems"]:
                v["reason"] = "; ".join(v["problems"])
        await self._save_verdicts(state, by_id, evidence)
        reasons = [f for f in state["findings"] if f["kind"] == "interpretation"]
        standing = [f for f in reasons if by_id[f["id"]]["label"] not in ("Unsupported", "Unresolved")]
        failed = state["plan"]["intent"] == "investigate" and bool(reasons) and not standing
        rejected = [v for v in verdicts if v["label"] == "Unsupported"]
        await self.log(state, "critic", f"{len(verdicts) - len(rejected)} of {len(verdicts)} claims passed",
                       verdicts=[{"claim": f["text"], "label": by_id[f["id"]]["label"], "reason": by_id[f["id"]]["reason"]}
                                 for f in state["findings"]])
        return {"verdicts": verdicts, "failed_critical": failed}

    async def _pages(self, evidence: store.Evidence) -> dict[tuple[str, int], str]:
        """Text of every cited page that is still in the cache."""
        out: dict[tuple[str, int], str] = {}
        cited = {(r["document_id"], r["page"]) for r in evidence.values() if r["kind"] == "passage" and r["document_id"]}
        for document_id in {d for d, _ in cited}:
            doc = await self.deps.db.documents.find_one({"_id": document_id}, {"sha256": 1, "same_as": 1}) or {}
            content = self.deps.cache.get_json("text", doc.get("sha256") or doc.get("same_as") or "missing")
            for page in content["pages"] if content else []:
                if (document_id, page["n"]) in cited:
                    out[document_id, page["n"]] = readable_text(page) + "\n" + page["text"]
        return out

    async def _judge(self, state: ResearchState, budget: Budget, findings: list[dict[str, Any]], evidence: store.Evidence,
                     by_id: dict[str, dict[str, Any]]) -> None:
        """One call for all interpretations, each shown with only its own evidence."""
        blocks = []
        for f in findings:
            refs = list(dict.fromkeys([*checks.refs_in(f["text"]), *f["evidence_ids"]]))
            figures = [f"{r['ref']}: {r['metric']} {r['period']} {store.show_number(r['value'], r['unit'])} {r['unit']} {r['currency']}"
                       for r in (evidence[i] for i in refs) if r["kind"] != "passage"]
            passages = store.passage_lines(evidence, [i for i in refs if i[0] == "P"])[:2]
            blocks.append("\n".join([f"CLAIM {f['id']}: {f['text']}", *figures, *passages]))
        effects = [f"{r['metric']} {r['period']}: {store.show_number(r['value'])} {r['unit']} {r['currency']}"
                   for r in report.drivers(evidence, state["plan"]["periods"])]
        body = ("Cash flow lines against the year before:\n" + "\n".join(effects)) if effects else ""
        prompt = Prompt(system_prompt(CRITIC), body, blocks, "Judge every claim above.")
        try:
            out: CriticOutput = await self.ask(CRITIC, state, prompt, budget)
        except (InvalidOutput, BudgetExceeded) as e:
            await self.log(state, "critic_failed", f"Meaning was not checked: {e}")
            return
        for v in out.verdicts:
            if v.claim_id in by_id:
                by_id[v.claim_id] |= {"verdict": v.verdict, "reason": v.reason, "alternative": v.alternative}

    async def _save_verdicts(self, state: ResearchState, by_id: dict[str, dict[str, Any]], evidence: store.Evidence) -> None:
        used: dict[str, list[dict[str, Any]]] = {}
        for f in state["findings"]:
            for ref in {*checks.refs_in(f["text"]), *f["evidence_ids"]} & set(evidence):
                v = by_id[f["id"]]
                used.setdefault(ref, []).append({"claim": f["text"], "label": v["label"], "reason": v["reason"]})
        for ref, claims in used.items():
            await self.deps.db.evidence.update_one({"_id": f"{state['session_id']}:{ref}"}, {"$set": {"checks": claims,
                                                   "verdict": claims[0]["label"]}})
        for c in checks.contradictions(evidence):
            for a, b in ((c["preferred"], c["other"]), (c["other"], c["preferred"])):
                await self.deps.db.evidence.update_one({"_id": f"{state['session_id']}:{a}"}, {"$addToSet": {"contradicts": b}})

    # ---- Report -------------------------------------------------------------------------------

    @step
    async def writer(self, state: ResearchState, budget: Budget) -> Update:
        evidence = await store.load(self.deps.db, state["session_id"])
        if state["options"].get("single_agent"):
            return await self._finish(state, None, evidence)
        claims = _claims(state)
        lines = [f"- [{c['label']}] {c['text']} (evidence: {', '.join(c['evidence_ids'])})" for c in claims
                 if c["label"] not in ("Unsupported", "Unresolved")]
        alternatives = [v["alternative"] for v in state["verdicts"] if v.get("alternative")]
        unresolved = [g["question"] for g in state["gaps"] if g["critical"] or g.get("unresolved")] + [c["text"] for c in claims if c["label"] == "Unresolved"]
        body = ["CHECKED CLAIMS\n" + ("\n".join(lines) or "none"), "FIGURES\n" + store.table(evidence, state["question"], state["plan"]["periods"], 3_000),
                *_ranked_lines(evidence, state["plan"]),
                *_tested(state, evidence),
                "Explanations considered: " + ("; ".join(state["explanations"]) or "none"),
                "Other explanations that would fit: " + ("; ".join(alternatives) or "none"),
                "Unresolved: " + ("; ".join(unresolved) or "none")]
        challenge = state["options"].get("mode") == "challenge"
        prompt = Prompt(system_prompt(CHALLENGE_WRITER if challenge else WRITER), "\n\n".join(body), question=f"Question: {state['question']}")
        try:
            draft: dict[str, str] = (await self.ask(CHALLENGE_WRITER if challenge else WRITER, state, prompt, budget)).model_dump()
            if challenge:
                draft = {"summary": draft["summary"], "counter_arguments": draft["evidence_against"],
                         "what_changed_and_why": draft["evidence_for"], "risks": draft["risks"]}
        except (InvalidOutput, BudgetExceeded) as e:
            await self.log(state, "writer_failed", f"The report is built by code instead: {e}")
            return await self._finish(state, None, evidence)
        return await self._finish(state, draft, evidence)

    @step
    async def code_report(self, state: ResearchState, budget: Budget) -> Update:
        return await self._finish(state, None, await store.load(self.deps.db, state["session_id"]))

    async def _finish(self, state: ResearchState, draft: dict[str, str] | None, evidence: store.Evidence) -> Update:
        reason = _stop_reason(state)
        result = make_report(state, draft, evidence, reason)
        for s in result["audit"]["removed_sentences"]:
            await self.log(state, "sentence_removed", f"Removed a sentence: {s['reason']}", text=s["text"])
        await self.deps.db.sessions.update_one({"_id": state["session_id"]}, {"$set": {"report": result, "stop_reason": reason}})
        await self.log(state, "report", f"Report ready with {len(result['sources'])} sources")
        return {"stop_reason": reason}


def make_report(state: ResearchState, draft: dict[str, str] | None, evidence: store.Evidence, reason: str) -> dict[str, Any]:
    periods = state["plan"].get("periods", [])
    return report.build(state["question"], draft, _claims(state), evidence, state["anomalies"], state["gaps"],
                        _still_true(state["observations"], evidence), reason, periods,
                        _tests(state, evidence), state["options"].get("mode") == "challenge")


def _tests(state: ResearchState, evidence: store.Evidence) -> list[dict[str, Any]]:
    plan = state["plan"]
    return explanations.test(state["question"], evidence, plan.get("periods", [])) if plan.get("intent") == "investigate" else []


def _tested(state: ResearchState, evidence: store.Evidence) -> list[str]:
    tests = _tests(state, evidence)
    return ["EXPLANATIONS ALREADY TESTED against the figures by code. Do not contradict them. They do not say why something happened\n"
            + explanations.lines(tests)] if tests else []


def _still_true(notes: list[str], evidence: store.Evidence) -> list[str]:
    """Drop "No ... figures found for <company> <year>" when a later step did find them."""
    have = {(r["company_id"], r["period"]) for r in evidence.values() if r["kind"] == "fact"}

    def found(note: str) -> bool:
        years = re.findall(r"FY\d{4}", note)
        # The longest name, because "Bank of India" is also part of "State Bank of India".
        company = max((c for c in load_companies().values() if c.name in note), key=lambda c: len(c.name), default=None)
        return bool(re.match(r"No .*figures", note)) and bool(years) and company is not None and all((company.id, y) in have for y in years)
    return [n for n in notes if not found(n)]


def _claims(state: ResearchState) -> list[dict[str, Any]]:
    by_id = {v["claim_id"]: v for v in state["verdicts"]}
    unchecked: dict[str, Any] = {"label": "Interpretation, meaning not checked", "reason": None, "problems": []}
    return [{**f, **{k: by_id.get(f["id"], unchecked).get(k) for k in ("label", "reason", "problems")}} for f in state["findings"]]


def _stop_reason(state: ResearchState) -> str:
    open_gaps = [g for g in state["gaps"] if g["critical"]]
    if any(g.get("unresolved") and g["key"] != MISSING_GAP for g in state["gaps"]):
        return "The evidence found does not answer the question."
    if not open_gaps and not state["failed_critical"]:
        return "The evidence was sufficient."
    if state["calls_left"] < 3:
        return "The budget for language model calls was nearly used up."
    if state["cycle"] >= state["max_cycles"]:
        return "The limit on replans was reached."
    return "The remaining questions had already been tried."


def _years(missing: list[tuple[str, str]]) -> str:
    return ", ".join(f"{load_companies()[c].name} {p}" for c, p in missing)


def _company_lines(state: ResearchState) -> str:
    known = load_companies()
    return "; ".join(f"{c} = {known[c].name}{' (lender or insurer: no cash flow analysis)' if is_lender(c) else ''}"
                     for c in state["company_ids"]) or "none"


def _missing_figures(plan: dict[str, Any], evidence: store.Evidence) -> list[tuple[str, str]]:
    """Company years that were asked for, have been reported by now, and still have no revenue figure (net profit for a lender).

    These companies report in rupees, so a dollar figure from the SEC does not count."""
    have = {(r["company_id"], r["period"]) for r in evidence.values() if r["kind"] == "fact"
            and r["metric"] == ("net_profit" if is_lender(r["company_id"]) else "revenue")
            and r["currency"] == "INR"}
    return [(c, p) for c in plan["company_ids"] for p in plan["periods"] if (c, p) not in have and p <= latest_period()]


def _ranked_lines(evidence: store.Evidence, plan: dict[str, Any]) -> list[str]:
    rows = report.drivers(evidence, plan["periods"]) if plan["intent"] == "investigate" else []
    return ["CASH FLOW LINES by effect on operating cash flow, most negative first\n" + "\n".join(
        f"- {r['metric']} {store.show_number(r['value'])} [[{r['ref']}]]" for r in rows)] if rows else []


def _describe(data: dict[str, Any]) -> str:
    counts = [(len(data.get(k, [])), name) for k, name in (("facts", "figures"), ("calculations", "calculations"),
              ("anomalies", "unexpected movements"), ("passages", "passages"))]
    return ", ".join(f"{n} {name}" for n, name in counts if n) or "nothing found"


def _basis(plan: dict[str, Any]) -> str:
    return next((s["args"]["basis"] for s in plan["steps"] if s["args"]["basis"]), "consolidated")


def _step(id: str, tool: str, purpose: str, **args: Any) -> PlanStep:
    empty = dict.fromkeys(ToolArgs.model_fields)
    return PlanStep(id=id, tool=tool, purpose=purpose, args=ToolArgs(**{**empty, **args}))


def _tidy(plan: ResearchPlan, state: ResearchState, allowed: set[str]) -> dict[str, Any]:
    """Keep what is valid: known companies, well-formed years, allowed tools, six steps."""
    known = set(state["company_ids"] or load_companies())  # the question decides the companies, not the model
    companies = [c for c in plan.company_ids if c in known] or state["company_ids"] or state["plan"].get("company_ids", [])
    periods = sorted({p for p in plan.periods if re.fullmatch(r"FY20\d\d", p)}) or state["periods"] or \
        state["plan"].get("periods") or [f"FY{int(latest_period()[2:]) - 1}", latest_period()]
    steps = []
    for s in plan.steps:
        if s.tool not in allowed:
            continue
        if s.args.company_ids is not None:
            s.args.company_ids = [c for c in s.args.company_ids if c in known] or companies
        elif s.tool not in ("web_search", "fetch_webpage", "search_document", "read_pages", "resolve_company") \
                and not s.args.document_id:
            s.args.company_ids = companies
        if s.args.periods is not None:
            s.args.periods = [p for p in s.args.periods if re.fullmatch(r"FY20\d\d", p)] or periods
        elif s.args.company_ids and s.tool != "web_search":
            s.args.periods = periods
        steps.append(s)
    return {**plan.model_dump(), "company_ids": companies, "periods": periods, "steps": [s.model_dump() for s in steps[:MAX_STEPS]]}


def default_plan(state: ResearchState, plan: dict[str, Any], gaps: list[dict[str, Any]], allowed: set[str]) -> dict[str, Any]:
    """Used when the Planner fails twice or returns nothing usable."""
    companies = plan.get("company_ids") or state["company_ids"] or list(load_companies())[:MAX_COMPANIES]
    periods = plan.get("periods") or state["periods"] or [f"FY{int(latest_period()[2:]) - 1}", latest_period()]
    why = re.search(r"\b(why|cause|reason|explain)\b", state["question"], re.I)
    intent = plan.get("intent") or ("compare" if len(companies) > 1 else "investigate" if why else "overview")
    args = {"company_ids": companies, "periods": periods, "basis": "consolidated"}
    if gaps:
        steps = [_step("d1", "research_filings", gaps[0]["question"], query=gaps[0]["question"], **args),
                 _step("d2", "extract_financial_tables", "Read the official figures behind the movement", **args)]
    elif state["options"].get("single_agent"):
        steps = [_step("d1", "calculate_metrics", "Get the figures, growth and margins", **args),
                 _step("d2", "research_filings", "Read what the filings say", query=state["question"], **args),
                 _step("d3", "extract_financial_tables", "Read the official figures", **args)]
    else:
        steps = [_step("d1", "calculate_metrics", "Get the figures, growth and margins", **args),
                 _step("d2", "detect_anomalies", "Check for unexpected movements", **args)]
    return {"company_ids": companies, "periods": periods, "intent": intent, "stop": False,
            "reason": "Standard steps for this kind of question", "steps": [s.model_dump() for s in steps if s.tool in allowed]}
