"""Policy Q&A: retrieve, grade, answer, check the answer, and retry within fixed limits."""
import asyncio
import logging
import time
from typing import Literal, TypedDict, TypeVar

from langchain_core.documents import Document
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.config import NotConfigured, get_settings
from app.llm import ask_structured
from app.rag import prompts
from app.rag.documents import normalise
from app.rag.vector_store import search

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

RERANK_TOP_N = 5  # per query variant
MAX_DOCS = 6
MAX_DOCS_TARGETED = 10  # after a second search for missing aspects
SCORE_FLOOR = 0.02  # low on purpose: the grader judges relevance, this only drops noise
MAX_MISSING_ASPECTS = 3
RECURSION_LIMIT = 100  # a safety net; the retry limits end the loop well before this

NOT_FOUND = "I couldn't find an answer to that in the company policies. Please check with HR."
TIMED_OUT = "I ran out of time before I could answer that. Please try again."
UNCONFIRMED = "I couldn't confirm a complete answer. The policy does say:"


# --- What each LLM call returns. Strict mode needs every field to be required. ---

class Queries(BaseModel):
    queries: list[str]


class Relevance(BaseModel):
    coverage: Literal["full", "partial", "none"]
    missing_aspects: list[str]


class Draft(BaseModel):
    answer: str
    cited_clause_ids: list[str]


class Evidence(BaseModel):
    clause_id: str
    quote: str


class Support(BaseModel):
    verdict: Literal["fully_supported", "partially", "not_supported"]
    evidence: list[Evidence]
    unsupported: list[str]


class Usefulness(BaseModel):
    useful: bool


class RewrittenQuery(BaseModel):
    query: str


class PolicyAnswer(BaseModel):
    status: Literal["answered", "unverified", "not_found", "timed_out"]
    answer: str
    cited_clause_ids: list[str] = []
    verified: bool = False
    support_retries: int = 0
    rewrite_tries: int = 0
    latency_ms: int = 0


class RagState(TypedDict):
    question: str  # what was asked; never changes
    query: str  # what is searched for; changes on rewrite
    deadline: float
    variants: list[str]
    docs: list[Document]
    relevance: Relevance | None
    targeted: bool  # the second search for missing aspects has been used
    draft: Draft | None
    support: Support | None
    useful: bool | None
    support_retries: int
    rewrite_tries: int
    partial: list[Evidence]  # supported quotes kept from an earlier round
    result: PolicyAnswer | None


def new_state(question: str, deadline: float) -> RagState:
    return RagState(
        question=question, query=question, deadline=deadline, variants=[], docs=[],
        relevance=None, targeted=False, draft=None, support=None, useful=None,
        support_retries=0, rewrite_tries=0, partial=[], result=None,
    )


async def _try(schema: type[T], system: str, user: str) -> T | None:
    """A helper call the flow can do without. None means it failed."""
    try:
        return await ask_structured("quick", schema, system, user)
    except NotConfigured:
        raise
    except Exception:
        log.exception("%s call failed", schema.__name__)
        return None


# --- Retrieval ---

def _score(doc: Document) -> float:
    return doc.metadata["relevance_score"]


def merge_results(per_variant: list[list[Document]], limit: int = MAX_DOCS) -> list[Document]:
    """Combine results so that every variant is represented, not just the strongest one."""
    ranked = [
        sorted((d for d in docs if _score(d) >= SCORE_FLOOR), key=_score, reverse=True)
        for docs in per_variant
    ]
    best: dict[str, Document] = {}
    for doc in (d for docs in ranked for d in docs):
        if doc.id not in best or _score(doc) > _score(best[doc.id]):
            best[doc.id] = doc

    keep_each = 2 if len(ranked) * 2 <= limit else 1
    kept = {d.id for docs in ranked for d in docs[:keep_each]}
    by_score = sorted(best.values(), key=_score, reverse=True)
    ordered = [d for d in by_score if d.id in kept] + [d for d in by_score if d.id not in kept]
    return sorted(ordered[:limit], key=_score, reverse=True)


async def _search_all(queries: list[str]) -> list[list[Document]]:
    return list(await asyncio.gather(
        *(asyncio.to_thread(search, q, RERANK_TOP_N) for q in queries)
    ))


async def multi_query(state: RagState) -> dict:
    """The query itself plus reworded versions. Searching still works if rewording fails."""
    count = get_settings().multi_query_n - 1
    extra: list[str] = []
    if count > 0:
        reply = await _try(
            Queries, prompts.MULTI_QUERY.format(count=count), state["query"]
        )
        extra = [q.strip() for q in reply.queries if q.strip()][:count] if reply else []
    return {"variants": list(dict.fromkeys([state["query"], *extra]))}


async def retrieve(state: RagState) -> dict:
    return {"docs": merge_results(await _search_all(state["variants"]))}


async def targeted_retrieve(state: RagState) -> dict:
    """Search again for what the grader said was missing, keeping what was already found."""
    found = merge_results(
        await _search_all(state["relevance"].missing_aspects[:MAX_MISSING_ASPECTS])
    )
    have = {d.id for d in state["docs"]}
    docs = state["docs"] + [d for d in found if d.id not in have]
    return {"docs": docs[:MAX_DOCS_TARGETED], "targeted": True}


# --- LLM steps ---

def _prompt(state: RagState, **sections: str) -> str:
    parts = [
        prompts.as_context(state["docs"]),
        f"<question>\n{state['question']}\n</question>",
        *(f"<{name}>\n{text}\n</{name}>" for name, text in sections.items()),
    ]
    return "\n\n".join(parts)


async def grade_relevance(state: RagState) -> dict:
    relevance = await _try(Relevance, prompts.GRADE_RELEVANCE, _prompt(state))
    # If grading fails, carry on: the answer is still checked against the clauses afterwards
    return {"relevance": relevance or Relevance(coverage="full", missing_aspects=[])}


def _clean(draft: Draft, docs: list[Document]) -> Draft:
    """Drop citations to clauses the model was not given."""
    known = {d.id for d in docs}
    cited = [c for c in dict.fromkeys(draft.cited_clause_ids) if c in known]
    return Draft(answer=draft.answer.strip(), cited_clause_ids=cited)


async def generate_from_context(state: RagState) -> dict:
    draft = await ask_structured("quick", Draft, prompts.GENERATE, _prompt(state))
    return {"draft": _clean(draft, state["docs"]), "support": None}


async def is_sup(state: RagState) -> dict:
    """Check the draft against the clauses, then check the checker's quotes in code."""
    draft = state["draft"]
    support = await _try(
        Support, prompts.CHECK_SUPPORT, _prompt(state, answer=draft.answer)
    )
    if support is None:
        return {"support": None}  # the answer stays unverified

    texts = {d.id: normalise(d.page_content) for d in state["docs"]}
    evidence = [
        e for e in support.evidence
        if normalise(e.quote) and normalise(e.quote) in texts.get(e.clause_id, "")
    ]
    verdict = support.verdict
    if verdict == "fully_supported" and not (evidence and draft.cited_clause_ids):
        verdict = "partially"  # no real quote or no citation, so it is not proven
    return {"support": Support(
        verdict=verdict, evidence=evidence, unsupported=support.unsupported
    )}


async def revise_answer(state: RagState) -> dict:
    unsupported = "\n".join(f"- {s}" for s in state["support"].unsupported)
    draft = await ask_structured("quick", Draft, prompts.REVISE, _prompt(
        state, answer=state["draft"].answer,
        unsupported=unsupported or "- Not every statement could be matched to a clause.",
    ))
    return {
        "draft": _clean(draft, state["docs"]), "support": None,
        "support_retries": state["support_retries"] + 1,
    }


async def is_use(state: RagState) -> dict:
    reply = await _try(
        Usefulness, prompts.CHECK_USEFUL,
        f"<question>\n{state['question']}\n</question>\n\n"
        f"<answer>\n{state['draft'].answer}\n</answer>",
    )
    return {"useful": reply.useful if reply else True}  # already supported, so keep it


async def rewrite_question(state: RagState) -> dict:
    """Start a new round with a new query. Supported quotes are the only thing kept."""
    failed = state["draft"].answer if state["draft"] else "Nothing relevant was found."
    reply = await ask_structured(
        "quick", RewrittenQuery, prompts.REWRITE,
        f"<question>\n{state['question']}\n</question>\n\n"
        f"<previous_query>\n{state['query']}\n</previous_query>\n\n"
        f"<failed_answer>\n{failed}\n</failed_answer>",
    )
    partial = state["partial"]
    if state["support"] and state["useful"] is None:
        partial = state["support"].evidence or partial
    return {
        **new_state(state["question"], state["deadline"]),
        "query": reply.query.strip() or state["question"],
        "rewrite_tries": state["rewrite_tries"] + 1,
        "partial": partial,
    }


def finish(state: RagState) -> dict:
    """Turn the final state into an answer. Only a fully checked answer is verified."""
    draft, support = state["draft"], state["support"]
    counts = {k: state[k] for k in ("support_retries", "rewrite_tries")}

    if draft and state["useful"] is not False:
        supported = support is not None and support.verdict == "fully_supported"
        if supported or support is None:  # support is None when the check did not run
            return {"result": PolicyAnswer(
                status="answered" if supported else "unverified", answer=draft.answer,
                cited_clause_ids=draft.cited_clause_ids, verified=supported, **counts,
            )}

    evidence = state["partial"]
    if support and state["useful"] is None:
        evidence = support.evidence or evidence
    if evidence:
        quotes = list(dict.fromkeys(f'- "{e.quote.strip()}"' for e in evidence))
        return {"result": PolicyAnswer(
            status="unverified", answer="\n".join([UNCONFIRMED, *quotes]),
            cited_clause_ids=list(dict.fromkeys(e.clause_id for e in evidence)), **counts,
        )}
    if _expired(state):
        return {"result": PolicyAnswer(status="timed_out", answer=TIMED_OUT, **counts)}
    return {"result": PolicyAnswer(status="not_found", answer=NOT_FOUND, **counts)}


# --- Routing. Every path to an LLM call goes through here, so the time limit applies. ---

def _expired(state: RagState) -> bool:
    return time.monotonic() >= state["deadline"]


def _rewrite_or_finish(state: RagState) -> str:
    tries_left = state["rewrite_tries"] < get_settings().max_rewrite_retries
    return "rewrite_question" if tries_left else "finish"


def after_retrieve(state: RagState) -> str:
    if _expired(state):
        return "finish"
    return "grade_relevance" if state["docs"] else _rewrite_or_finish(state)


def after_grade(state: RagState) -> str:
    if _expired(state):
        return "finish"
    relevance = state["relevance"]
    if relevance.coverage == "none":
        return _rewrite_or_finish(state)
    if relevance.coverage == "partial" and relevance.missing_aspects and not state["targeted"]:
        return "targeted_retrieve"
    return "generate_from_context"


def after_draft(state: RagState) -> str:
    return "finish" if _expired(state) else "is_sup"


def after_support(state: RagState) -> str:
    support = state["support"]
    if _expired(state) or support is None:
        return "finish"
    if support.verdict == "fully_supported":
        return "is_use"
    if state["support_retries"] < get_settings().max_support_retries:
        return "revise_answer"
    return _rewrite_or_finish(state)


def after_use(state: RagState) -> str:
    if state["useful"] or _expired(state):
        return "finish"
    return _rewrite_or_finish(state)


def after_rewrite(state: RagState) -> str:
    return "finish" if _expired(state) else "multi_query"


def build_graph():
    graph = StateGraph(RagState)
    for node in (
        multi_query, retrieve, targeted_retrieve, grade_relevance, generate_from_context,
        is_sup, revise_answer, is_use, rewrite_question, finish,
    ):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "multi_query")
    graph.add_edge("multi_query", "retrieve")
    for source, route, targets in (
        ("retrieve", after_retrieve, ["grade_relevance", "rewrite_question"]),
        ("targeted_retrieve", after_retrieve, ["grade_relevance", "rewrite_question"]),
        ("grade_relevance", after_grade,
         ["targeted_retrieve", "generate_from_context", "rewrite_question"]),
        ("generate_from_context", after_draft, ["is_sup"]),
        ("revise_answer", after_draft, ["is_sup"]),
        ("is_sup", after_support, ["is_use", "revise_answer", "rewrite_question"]),
        ("is_use", after_use, ["rewrite_question"]),
        ("rewrite_question", after_rewrite, ["multi_query"]),
    ):
        graph.add_conditional_edges(source, route, [*targets, "finish"])
    graph.add_edge("finish", END)
    return graph.compile()


policy_rag = build_graph()


# --- Entry point ---

async def answer_policy_question(question: str) -> PolicyAnswer:
    """Answer one question, always from fresh state."""
    started = time.monotonic()
    deadline = started + get_settings().rag_time_budget_seconds
    state = await policy_rag.ainvoke(
        new_state(question, deadline), {"recursion_limit": RECURSION_LIMIT}
    )
    latency_ms = int((time.monotonic() - started) * 1000)
    return state["result"].model_copy(update={"latency_ms": latency_ms})
