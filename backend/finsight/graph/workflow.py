"""The research graph: plan, run tools, analyse, criticise, write, with loops back to the plan."""

from typing import Any

from langgraph.graph import END, START, StateGraph

from finsight.graph.nodes import Deps, Nodes
from finsight.graph.router import after_analyst, after_critic, after_planner
from finsight.graph.state import ResearchState


def build_graph(deps: Deps, checkpointer: Any) -> Any:
    nodes = Nodes(deps)
    g: Any = StateGraph(ResearchState)
    g.add_node("planner", nodes.planner)
    g.add_node("tools", nodes.run_tools)
    g.add_node("analyst", nodes.analyst)
    g.add_node("critic", nodes.critic)
    g.add_node("writer", nodes.writer)
    g.add_node("code_report", nodes.code_report)
    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", after_planner, ["tools", "critic"])
    g.add_edge("tools", "analyst")
    g.add_conditional_edges("analyst", after_analyst, ["planner", "critic"])
    g.add_conditional_edges("critic", after_critic, ["planner", "writer", "code_report"])
    g.add_edge("writer", END)
    g.add_edge("code_report", END)
    return g.compile(checkpointer=checkpointer)
