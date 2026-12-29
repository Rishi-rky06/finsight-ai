"""What a session carries between steps. IDs and short text only; the rest is in the database."""

from typing import Any, TypedDict


class ResearchState(TypedDict):
    session_id: str
    question: str
    company_ids: list[str]
    periods: list[str]
    plan: dict[str, Any]
    anomalies: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    explanations: list[str]
    gaps: list[dict[str, Any]]
    tried_gaps: list[str]
    verdicts: list[dict[str, Any]]
    failed_critical: bool
    observations: list[str]  # notes and errors from tools, shown to the Planner and in the limitations
    call_hashes: list[str]
    cycle: int  # replans so far
    max_cycles: int
    calls_left: int
    budget: dict[str, Any]
    stop_reason: str | None
    options: dict[str, Any]  # evaluation switches, and for a case or challenge its mode and warning


def initial_state(session_id: str, question: str, company_ids: list[str], periods: list[str], budget: dict[str, Any],
                  options: dict[str, Any]) -> ResearchState:
    return ResearchState(
        session_id=session_id, question=question, company_ids=company_ids, periods=periods, plan={},
        anomalies=[options["anomaly"]] if options.get("anomaly") else [],
        findings=[], explanations=[], gaps=[], tried_gaps=[], verdicts=[], failed_critical=False, observations=[],
        call_hashes=[], cycle=0, max_cycles=budget["max_cycles"], calls_left=budget["max_calls"], budget=budget,
        stop_reason=None, options=options)
