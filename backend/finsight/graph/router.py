"""Where to go next. Plain code, so the path never depends on a model's mood."""

from typing import Any


def after_planner(s: dict[str, Any]) -> str:
    return "tools" if s["plan"]["steps"] else "critic"


def after_analyst(s: dict[str, Any]) -> str:
    gap = any(g["critical"] and g["key"] not in s["tried_gaps"] for g in s["gaps"])
    if gap and s["cycle"] < s["max_cycles"] and s["calls_left"] >= 4:  # plan, analyse, critic, write
        return "planner"
    return "critic"


def after_critic(s: dict[str, Any]) -> str:
    if s["failed_critical"] and s["cycle"] < s["max_cycles"] and s["calls_left"] >= 3:  # plan, analyse, write
        return "planner"
    return "writer" if s["calls_left"] >= 1 else "code_report"
