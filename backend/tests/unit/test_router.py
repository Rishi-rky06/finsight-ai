import itertools

import pytest

from finsight.graph.router import after_analyst, after_critic, after_planner


def state(**kw):
    return {"gaps": [], "tried_gaps": [], "cycle": 0, "max_cycles": 2, "calls_left": 6, "failed_critical": False,
            "plan": {"steps": [1]}, **kw}


GAP = {"key": "a", "critical": True}


@pytest.mark.parametrize("change,expected", [
    ({}, "critic"),
    ({"gaps": [GAP]}, "planner"),
    ({"gaps": [{**GAP, "critical": False}]}, "critic"),
    ({"gaps": [GAP], "tried_gaps": ["a"]}, "critic"),
    ({"gaps": [GAP], "cycle": 2}, "critic"),
    ({"gaps": [GAP], "calls_left": 4}, "planner"),
    ({"gaps": [GAP], "calls_left": 3}, "critic"),
    ({"gaps": [GAP], "max_cycles": 0}, "critic"),
])
def test_after_analyst(change, expected):
    assert after_analyst(state(**change)) == expected


@pytest.mark.parametrize("change,expected", [
    ({}, "writer"),
    ({"calls_left": 0}, "code_report"),
    ({"failed_critical": True}, "planner"),
    ({"failed_critical": True, "calls_left": 2}, "writer"),
    ({"failed_critical": True, "cycle": 2}, "writer"),
])
def test_after_critic(change, expected):
    assert after_critic(state(**change)) == expected


def test_after_planner():
    assert after_planner(state()) == "tools" and after_planner(state(plan={"steps": []})) == "critic"


def test_no_path_can_use_more_than_8_calls():
    """Walk every possible sequence of outcomes, spending one call at each LLM step."""
    longest = 0
    for choices in itertools.product([True, False], repeat=6):
        s, step, calls, i = state(calls_left=8), "planner", 0, 0
        while step not in ("writer", "code_report"):
            calls += 1  # planner, analyst or critic
            s["calls_left"] -= 1
            if step == "planner":
                step = "analyst"
                continue
            answer, i = choices[i % 6], i + 1
            if step == "analyst":
                s["gaps"] = [{"key": f"g{i}", "critical": answer}]
                step = after_analyst(s)
            else:
                s["failed_critical"] = answer
                step = after_critic(s)
            s["cycle"] += step == "planner"
        calls += step == "writer"
        longest = max(longest, calls)
    assert longest == 8
