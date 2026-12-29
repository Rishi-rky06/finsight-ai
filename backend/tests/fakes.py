"""Hand-written stand-ins. ScriptedLLM is NOT a language model and its output is not a recording of one.

It follows fixed rules: it reads evidence IDs out of the prompt and returns valid JSON, so the
workflow around a model can be tested without spending quota.
"""

import asyncio
import json
import re

from finsight.llm.provider import LLMResult
from finsight.schemas import ToolArgs


def args(**kw):
    return {**dict.fromkeys(ToolArgs.model_fields), **kw}


def plan_step(id, tool, purpose, **kw):
    return {"id": id, "tool": tool, "purpose": purpose, "args": args(**kw)}


class ScriptedLLM:
    name, model = "scripted", "scripted-test-double"

    def __init__(self, *, always_gap=False, critic="supports", blame_receivables=False, overrides=None, delay=0.0):
        self.delay = delay
        self.always_gap, self.critic, self.blame = always_gap, critic, blame_receivables
        self.overrides = overrides or {}  # role schema name -> list of raw texts or exceptions, used first
        self.calls: list[str] = []
        self.prompts: list[str] = []

    async def complete(self, messages, schema, max_output_tokens):
        await asyncio.sleep(self.delay)
        text = messages[1]["content"]
        self.calls.append(schema.__name__)
        self.prompts.append(text)
        waiting = self.overrides.get(schema.__name__)
        if waiting:
            item = waiting.pop(0)
            if isinstance(item, BaseException):
                raise item
            out = item
        else:
            out = json.dumps(getattr(self, schema.__name__)(text))
        return LLMResult(out, sum(len(m["content"]) for m in messages) // 4, len(out) // 4)

    def ResearchPlan(self, text):
        question = text.rsplit("Question: ", 1)[1]
        listed = re.search(r"Companies: (.*)", text)
        named = re.findall(r"(\w+) = ", listed.group(1)) if listed else ["infosys"]
        years = re.search(r"Years: ([^.]*)\.", text)
        periods = re.findall(r"FY\d{4}", years.group(1)) if years else []
        intent = "compare" if len(named) > 1 else "investigate" if "why" in question.lower() else "overview"
        base = dict(company_ids=named, periods=periods or None, basis="consolidated")
        if "REPLAN" in text:
            steps = [plan_step("r1", "research_filings", "Read what the filing says about the movement",
                               query=question + " working capital", **base),
                     plan_step("r2", "extract_financial_tables", "Get the official figures", **base)]
        else:
            steps = [plan_step("s1", "calculate_metrics", "Get growth, margins and cash conversion", **base)]
        return {"company_ids": named, "periods": periods, "intent": intent, "steps": steps, "stop": False,
                "reason": "Look at the filing behind the movement" if "REPLAN" in text else "Figures first"}

    @staticmethod
    def ids(text, metric):
        line = re.search(rf"^- {metric}: (.*)$", text, re.M)
        return re.findall(r"\[\[([FC]\d+)\]\]", line.group(1)) if line else []

    def AnalystOutput(self, text):
        findings, gaps = [], []
        cash, revenue = self.ids(text, "operating_cash_flow"), self.ids(text, "revenue")
        if len(cash) >= 2 and len(revenue) >= 2:
            findings.append({"kind": "fact", "evidence_ids": [cash[-2], cash[-1], revenue[-1]],
                             "text": f"Operating cash flow moved from [[{cash[-2]}]] to [[{cash[-1]}]], with revenue at [[{revenue[-1]}]]."})
        passages = re.findall(r'<passage id="(P\d+)"', text)
        effects = {m: self.ids(text, f"{m}_effect") for m in ("change_other_liabilities", "change_payables", "income_taxes_paid",
                                                              "change_receivables")}
        if "Intent: investigate" in text:
            if self.blame and effects["change_receivables"]:
                c = effects["change_receivables"][-1]
                findings.append({"kind": "interpretation", "evidence_ids": [c],
                                 "text": f"Operating cash flow fell because receivables grew [[{c}]]."})
            elif passages and effects["change_other_liabilities"]:
                used = [effects[m][-1] for m in ("change_other_liabilities", "change_payables", "income_taxes_paid")]
                findings.append({"kind": "interpretation", "evidence_ids": [*used, passages[0]],
                                 "text": f"Cash flow fell mainly because of other liabilities [[{used[0]}]], trade payables "
                                         f"[[{used[1]}]] and income taxes paid [[{used[2]}]]."})
            tried = re.search(r"Gaps already tried: (.*)", text).group(1)
            if self.always_gap or not passages:
                gaps.append({"key": f"gap-{len(tried.split(','))}-{len(self.calls)}", "question": "What does the company say caused it?",
                             "why_it_matters": "The figures do not give a cause", "suggested_source": "filing", "critical": True})
        return {"possible_explanations": ["Working capital", "Higher taxes"], "findings": findings, "gaps": gaps}

    def PromiseList(self, text):
        """Quotes the first words of two passages, and once words that no passage has."""
        found = re.findall(r'<passage id="(P\d+)"[^>]*>\n(.*?)\n</passage>', text, re.S)[:2]
        plans = [{"topic": "growth", "promise": "Grow the business", "quote": " ".join(body.split()[:10]), "passage_id": ref,
                  "search_words": "growth revenue"} for ref, body in found]
        return {"promises": [*plans, {"topic": "other", "promise": "Invented", "quote": "we will certainly open a base on the moon",
                                      "passage_id": found[0][0], "search_words": "moon"}] if found else []}

    def OutcomeList(self, text):
        out = []
        for number, block in re.findall(r"^PLAN (\d+):(.*?)(?=^PLAN |\Z)", text, re.M | re.S):
            ref, body = re.search(r'<passage id="(P\d+)"[^>]*>\n(.*?)\n</passage>', block, re.S).groups()
            real = number == "1"
            out.append({"promise_number": int(number), "outcome": "partly", "passage_id": ref, "reason": "Scripted outcome",
                        "quote": " ".join(body.split()[:10]) if real else "words that are not in the later report"})
        return {"outcomes": out}

    def CriticOutput(self, text):
        return {"verdicts": [{"claim_id": c, "verdict": self.critic, "reason": "Scripted verdict", "alternative": None}
                             for c in re.findall(r"^CLAIM (c\d+):", text, re.M)]}

    def ReportDraft(self, text):
        claims = re.findall(r"^- \[[^\]]+\] (.*?) \(evidence:", text, re.M)
        return {"summary": claims[0] if claims else "This question is unresolved.",
                "what_changed_and_why": " ".join(claims[1:]), "counter_arguments": "", "risks": "This rests on one filing."}

    def ChallengeDraft(self, text):
        d = self.ReportDraft(text)
        return {"summary": d["summary"], "evidence_against": "", "evidence_for": d["what_changed_and_why"], "risks": d["risks"]}


def scripted_yahoo(symbol):
    """Made-up round numbers with the shape of Yahoo's tables."""
    import pandas as pd

    def frame(**rows):
        return pd.DataFrame({pd.Timestamp(f"{y}-03-31"): {k.replace("_", " "): v[i] for k, v in rows.items()}
                             for i, y in enumerate((2022, 2023))})
    if symbol == "TITAN.NS":  # the one company with something to find: its stock eats up the cash
        return {"currency": "INR",
                "income": frame(Total_Revenue=(1e12, 1.1e12), Net_Income_Including_Noncontrolling_Interests=(1e11, 1.3e11)),
                "cash": frame(Operating_Cash_Flow=(1.2e11, 2e10), Change_In_Inventory=(-1e9, -1.1e11), Change_In_Receivables=(-1e9, 1e9)),
                "balance": frame(Total_Assets=(9e11, 9.5e11), Inventory=(1e11, 2.2e11))}
    return {"currency": "INR",
            "income": frame(Total_Revenue=(1e12, 1.1e12), Net_Income_Including_Noncontrolling_Interests=(2e11, 2.2e11)),
            "cash": frame(Operating_Cash_Flow=(2.1e11, 2.3e11)), "balance": frame(Total_Assets=(9e11, 9.5e11))}
