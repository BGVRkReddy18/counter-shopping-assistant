"""The LangGraph state machine.

    START -> guard -> router -> shopping | orders | policy | general
                                   |  ^
                                   v  |
                                  tools            (loop until the specialist stops calling tools)
                                   |
                                   v
                               approval            (interrupt: the customer confirms or declines)
                                   |
                                  END

Design choices worth calling out:
- One router call per turn, then a specialist with a small, focused toolset. Fewer tools per prompt means
  better tool selection and cheaper calls than one agent holding all twelve.
- Irreversible actions are two-phase. A tool validates and *stages* the action; a deterministic node asks
  the customer via `interrupt()` and only then executes. The model can't place an order on its own.
- Context management: earlier turns are compacted to plain user/assistant text (tool calls and results
  dropped); the current turn keeps everything. Long chats stay cheap and the prefix stays stable.
"""

import logging
import re
from datetime import date
from typing import Literal

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from app import store
from app.agent import guardrails, prompts
from app.agent.state import Route, ShopState
from app.agent.tools import ALL_TOOLS, TOOLSETS
from app.config import settings
from app.llm import chat_model, structured, text_of
from app.retrieval import product_index

log = logging.getLogger(__name__)
SPECIALISTS: tuple[Route, ...] = ("shopping", "orders", "policy", "general")


def _emit(event: dict) -> None:
    try:
        get_stream_writer()(event)
    except Exception:
        pass


def _rupees(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return f"₹{s}"
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


def _last_human_index(messages: list[AnyMessage]) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return i
    return 0


def build_context(messages: list[AnyMessage], keep_turns: int, full_current_turn: bool = True) -> list[AnyMessage]:
    """Earlier turns -> plain text only. Current turn -> as-is (tool calls, results, thinking blocks),
    so the tool loop is append-only within a turn."""
    cut = _last_human_index(messages)
    compact: list[AnyMessage] = []
    for m in messages[:cut]:
        if isinstance(m, HumanMessage):
            compact.append(HumanMessage(content=m.content))
        elif isinstance(m, AIMessage) and not m.tool_calls:
            text = text_of(m.content).strip()
            if text:
                compact.append(AIMessage(content=text))
    compact = compact[-keep_turns * 2:]
    while compact and not isinstance(compact[0], HumanMessage):
        compact.pop(0)
    current = messages[cut:] if full_current_turn else [HumanMessage(content=messages[cut].content)]
    return compact + current


# ------------------------------------------------------------------ nodes

async def guard(state: ShopState) -> dict:
    msgs = state["messages"]
    last = msgs[-1]
    result = guardrails.check(text_of(last.content) if not isinstance(last.content, str) else last.content)
    update: dict = {"pending_action": None, "tool_rounds": 0, "blocked": False}
    if result.redacted:
        # Same id -> add_messages replaces the original, so the raw card number is never checkpointed.
        update["messages"] = [HumanMessage(content=result.text, id=last.id)]
        _emit({"type": "notice", "text": guardrails.REDACTION_NOTE})
    if result.blocked_reason:
        update["blocked"] = True
        update.setdefault("messages", []).append(AIMessage(content=guardrails.REFUSALS[result.blocked_reason]))
        _emit({"type": "guardrail", "reason": result.blocked_reason})
    return update


class RouteDecision(BaseModel):
    route: Route = Field(description="Which specialist should handle the latest message.")


ORDER_ID = re.compile(r"\bcg-?\d{4,6}\b", re.I)
MY_ORDER = re.compile(r"\b(my|last|latest|recent)\s+(order|parcel|package|delivery|return|refund)s?\b"
                      r"|\bwhere('?s| is)\s+my\b|\btrack(ing)?\b|\bcancel (it|my|the|order)\b"
                      r"|\b(return|exchange) (my|the|this|these|it)\b", re.I)
POLICY_Q = re.compile(r"\b(return|refund|cancellation|shipping|delivery|warranty|exchange)\s+(window|policy|policies|time|timeline|charges?|fees?|period)\b"
                      r"|\bhow (long|many days)\b.*\b(refund|deliver|shipping|return)|\b(warranty|emi|cash on delivery|cod|size chart)\b", re.I)
SMALLTALK = {"hi", "hello", "hey", "thanks", "thank you", "ok", "okay", "bye", "cool", "great", "good morning"}


def fast_route(text: str) -> Route | None:
    """Deterministic routing for unambiguous messages; skips an LLM call. Returns None when unsure,
    including anything that could refer back to earlier results ("add the second one")."""
    t = text.lower().strip().rstrip("!.?")
    if t in SMALLTALK:
        return "general"
    if ORDER_ID.search(t) or MY_ORDER.search(t):
        return "orders"
    if POLICY_Q.search(t):
        return "policy"
    return None


def _fallback_route(text: str) -> Route:
    t = text.lower()
    if any(w in t for w in ("order", "deliver", "parcel", "refund", "return")):
        return "orders"
    return "shopping"


async def router(state: ShopState) -> dict:
    recent = build_context(state["messages"], keep_turns=3, full_current_turn=False)
    transcript = "\n".join(
        f"{'Customer' if isinstance(m, HumanMessage) else 'Assistant'}: {text_of(m.content)[:400]}" for m in recent[:-1])
    latest = text_of(recent[-1].content)
    if (route := fast_route(latest)) is not None:
        _emit({"type": "route", "route": route, "fast_path": True})
        return {"route": route}
    prompt = f"Conversation so far:\n{transcript or '(none)'}\n\nLatest customer message:\n{latest}"
    try:
        decision = await structured(chat_model("router"), RouteDecision).ainvoke(
            [SystemMessage(content=prompts.ROUTER), HumanMessage(content=prompt)])
        route = decision.route
    except Exception as e:  # malformed output or provider hiccup: don't fail the turn over routing
        log.warning("router fell back to heuristic: %s", e)
        route = _fallback_route(latest)
    _emit({"type": "route", "route": route})
    return {"route": route}


def make_specialist(route: Route):
    tools = TOOLSETS[route]

    async def specialist(state: ShopState, config: RunnableConfig) -> dict:
        uid = config["configurable"]["user_id"]
        rounds = state.get("tool_rounds", 0)
        if rounds >= settings.max_tool_rounds:
            return {"messages": [AIMessage(content="I'm going round in circles on that one. Could you tell me a bit more "
                                                   "specifically what you need?")]}
        user = store.get_user(uid)
        system = prompts.system_for(route, user, store.get_prefs(uid))
        history = build_context(state["messages"], settings.history_turns, full_current_turn=bool(tools))
        model = chat_model("agent")
        if tools:
            model = model.bind_tools(tools)
        response = await model.ainvoke([SystemMessage(content=system), *history], config)
        if response.response_metadata.get("stop_reason") == "refusal":
            response = AIMessage(content="I can't help with that one. I'm happy to help you find something, "
                                         "check an order or explain a store policy.")
        return {"messages": [response], "tool_rounds": rounds + (1 if getattr(response, "tool_calls", None) else 0)}

    specialist.__name__ = route
    return specialist


def _action_summary(action: dict, uid: str) -> dict:
    if action["type"] == "place_order":
        p = store.checkout_preview(uid)
        return {"title": "Place this order?", "lines": p["lines"], "subtotal": p["subtotal"], "shipping": p["shipping"],
                "savings": p["savings"], "total": p["total"], "address": p["address"], "payment": p["payment_label"],
                "eta": p["eta"], "confirm_label": f"Pay {_rupees(p['total'])}"}
    if action["type"] == "cancel_order":
        o = store.check_cancellable(uid, action["order_id"])
        return {"title": f"Cancel order {o['id']}?", "order_id": o["id"], "items": o["items"], "total": o["total"],
                "reason": action["reason"], "refund": o["total"], "payment": o["payment_label"],
                "confirm_label": "Cancel order"}
    if action["type"] == "request_return":
        o = store.check_returnable(uid, action["order_id"])
        return {"title": f"Return order {o['id']}?", "order_id": o["id"], "items": o["items"], "reason": action["reason"],
                "refund": o["refund_amount"], "payment": o["payment_label"], "not_returnable": o["non_returnable"],
                "days_left": o["days_left"], "confirm_label": "Book return pickup"}
    raise ValueError(f"unknown action {action['type']}")


async def approval(state: ShopState, config: RunnableConfig) -> dict:
    uid = config["configurable"]["user_id"]
    action = state["pending_action"]
    try:
        summary = _action_summary(action, uid)
    except store.StoreError as e:
        return {"pending_action": None, "messages": [AIMessage(content=f"I couldn't go ahead: {e}")]}

    # Execution pauses here. The API surfaces `summary` to the UI; the customer's answer resumes the graph
    # with Command(resume={"approved": bool}). On resume this node re-runs from the top, which is why
    # everything above this line is read-only.
    decision = interrupt({"action": action["type"], **summary})
    approved = isinstance(decision, dict) and decision.get("approved") is True

    if not approved:
        text = {"place_order": "Okay, I haven't placed the order. Everything is still in your cart.",
                "cancel_order": "Okay, the order stays as it is.",
                "request_return": "Okay, no return booked."}[action["type"]]
        return {"pending_action": None, "messages": [AIMessage(content=text)]}

    try:
        if action["type"] == "place_order":
            o = store.place_order(uid)
            product_index().refresh()
            _emit({"type": "cart", "cart": store.get_cart(uid)})
            eta = date.fromisoformat(o["eta"])
            text = (f"Done. Order **{o['id']}** is placed: {_rupees(o['total'])} on {o['payment_label']}, "
                    f"arriving by {eta:%a %d %b}. You can ask me where it is any time.")
        elif action["type"] == "cancel_order":
            o = store.cancel_order(uid, action["order_id"], action["reason"])
            refund = ("Nothing was charged, so there's no refund to wait for." if o["payment_label"] == "Cash on delivery"
                      else f"{_rupees(o['total'])} goes back to {o['payment_label']} in 3–5 working days.")
            text = f"Order **{o['id']}** is cancelled. {refund}"
        else:
            o = store.request_return(uid, action["order_id"], action["reason"])
            r = o["return"]
            text = (f"Return **{r['id']}** is booked for {o['id']}. A courier will pick it up in 1–2 days. "
                    f"Once it passes the quality check, {_rupees(r['refund_amount'])} is refunded to {o['payment_label']}.")
        _emit({"type": "order", "order": o})
    except store.StoreError as e:
        text = f"That didn't go through: {e}"
    return {"pending_action": None, "messages": [AIMessage(content=text)]}


# ------------------------------------------------------------------ edges

def after_guard(state: ShopState) -> Literal["router", "__end__"]:
    return END if state.get("blocked") else "router"


def pick_specialist(state: ShopState) -> Route:
    return state["route"]


def after_specialist(state: ShopState) -> Literal["tools", "approval", "__end__"]:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    if state.get("pending_action"):
        return "approval"
    return END


def back_to_specialist(state: ShopState) -> Route:
    return state["route"]


def build_graph(checkpointer=None):
    g = StateGraph(ShopState)
    g.add_node("guard", guard)
    g.add_node("router", router)
    for r in SPECIALISTS:
        g.add_node(r, make_specialist(r))
    g.add_node("tools", ToolNode(ALL_TOOLS, handle_tool_errors=True))
    g.add_node("approval", approval)

    g.add_edge(START, "guard")
    g.add_conditional_edges("guard", after_guard)
    g.add_conditional_edges("router", pick_specialist, list(SPECIALISTS))
    for r in SPECIALISTS:
        g.add_conditional_edges(r, after_specialist, ["tools", "approval", END])
    g.add_conditional_edges("tools", back_to_specialist, list(SPECIALISTS))
    g.add_edge("approval", END)
    return g.compile(checkpointer=checkpointer)

