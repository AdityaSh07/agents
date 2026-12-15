"""How the agent's steps connect.

    regex_guard -> understand -> generate_direct ---------------------------------+
                              -> policy_rag --------------------------------------+
                              -> planner -> executor -> respond ------------------+
                                               |                                  |
                                               +-> rule_engine -> manager_checks  |
                                                        -> plan_card              |
                                                        -> approval (waits)       |
                                                             edit -> executor     |
                                                             approve              |
                                                        -> issue_approvals        |
                                                        -> execute_writes --------+-> update_history
"""
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent import nodes
from app.agent.planning import WRITES
from app.agent.state import AgentContext, AgentState


def after_guard(state: AgentState) -> str:
    return "understand" if state["understanding"]["is_safe"] else "refuse"


def after_understand(state: AgentState) -> str:
    understanding = state["understanding"]
    if not understanding["is_safe"]:
        return "refuse"
    return {"direct": "generate_direct", "policy_question": "policy_rag", "action": "planner"}[
        understanding["route"]
    ]


def after_planning(state: AgentState) -> str:
    """No steps means a question or an explanation has already been given."""
    return "executor" if state["steps"] else "update_history"


def after_executor(state: AgentState) -> str:
    return "rule_engine" if any(s["tool"] in WRITES for s in state["steps"]) else "respond"


def after_card(state: AgentState) -> str:
    return "approval" if state["plan_card"]["can_approve"] else "update_history"


def after_approval(state: AgentState) -> str:
    return {"approve": "issue_approvals", "edit": "apply_edits", "reject": "reject"}[
        state["decision"]["decision"]
    ]


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    graph = StateGraph(AgentState, context_schema=AgentContext)
    for node in (
        nodes.regex_guard, nodes.understand, nodes.refuse, nodes.generate_direct,
        nodes.policy_rag, nodes.planner, nodes.executor, nodes.respond, nodes.rule_engine,
        nodes.manager_checks, nodes.plan_card, nodes.approval, nodes.apply_edits, nodes.reject,
        nodes.issue_approvals, nodes.execute_writes, nodes.update_history,
    ):
        graph.add_node(node.__name__, node)

    graph.add_edge(START, "regex_guard")
    for source, route, targets in (
        ("regex_guard", after_guard, ["understand", "refuse"]),
        ("understand", after_understand, ["refuse", "generate_direct", "policy_rag", "planner"]),
        ("planner", after_planning, ["executor", "update_history"]),
        ("executor", after_executor, ["rule_engine", "respond"]),
        ("plan_card", after_card, ["approval", "update_history"]),
        ("approval", after_approval, ["issue_approvals", "apply_edits", "reject"]),
        ("apply_edits", after_planning, ["executor", "update_history"]),
    ):
        graph.add_conditional_edges(source, route, targets)
    graph.add_edge("rule_engine", "manager_checks")
    graph.add_edge("manager_checks", "plan_card")
    graph.add_edge("issue_approvals", "execute_writes")
    for source in (
        "refuse", "generate_direct", "policy_rag", "respond", "reject", "execute_writes"
    ):
        graph.add_edge(source, "update_history")
    graph.add_edge("update_history", END)
    return graph.compile(checkpointer=checkpointer)
