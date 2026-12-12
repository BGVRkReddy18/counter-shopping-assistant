"""HTTP layer. REST for the store, Server-Sent Events for the agent.

SSE event types sent to the browser:
  route      {route}                      which specialist took the turn
  tool       {name, status}               a tool started (lets the UI say "Searching the catalogue…")
  token      {id, text}                   streamed assistant text
  message    {id, text}                   a whole assistant message that wasn't streamed (approval results, guardrails)
  products / compare / cart / orders / order / memory / sources / notice   structured UI payloads from tools
  approval   {...summary}                 the graph is paused waiting for the customer
  error      {message}
  done       {}
"""

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app import store
from app.agent.graph import SPECIALISTS, build_graph
from app.config import settings
from app.db import init_schema
from app.llm import text_of
from app.retrieval import Filters, policy_index, product_index

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("counter")

TOOL_LABELS = {
    "search_products": "Searching the catalogue", "get_product_details": "Reading the product page",
    "compare_products": "Comparing", "view_cart": "Checking your cart", "add_to_cart": "Adding to cart",
    "update_cart": "Updating the cart", "remember_preference": "Making a note", "start_checkout": "Preparing checkout",
    "list_orders": "Looking up your orders", "get_order": "Checking the order", "cancel_order": "Checking if it can be cancelled",
    "request_return": "Checking the return window", "search_policies": "Reading store policy",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_schema()
    if not store.list_users():
        # Fresh host (e.g. a free cloud instance with an empty disk): build the demo store.
        log.info("database is empty, seeding the demo store")
        from scripts.seed import main as seed
        seed()
    product_index(), policy_index()  # warm the indexes (and embedding model) before the first request
    async with AsyncSqliteSaver.from_conn_string(str(settings.checkpoint_path)) as saver:
        app.state.graph = build_graph(saver)
        model = {"anthropic": settings.anthropic_model, "ollama": settings.ollama_model,
                 "groq": settings.groq_model}[settings.llm_provider]
        log.info("ready: provider=%s model=%s", settings.llm_provider, model)
        yield


app = FastAPI(title="Counter API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


def current_user(x_user_id: str = Header(default="u_priya")) -> str:
    # Demo auth: the UI picks one of the seeded customers. Swap for real sessions in production.
    if not store.get_user(x_user_id):
        raise HTTPException(401, "Unknown user")
    return x_user_id


def thread_config(user_id: str, thread_id: str) -> dict:
    # Namespacing by user means one customer can never load another's conversation by guessing an id.
    return {"configurable": {"thread_id": f"{user_id}:{thread_id}", "user_id": user_id}, "recursion_limit": 40}


# ------------------------------------------------------------------ store REST

@app.get("/api/health")
async def health():
    return {"ok": True, "provider": settings.llm_provider}


@app.get("/api/users")
async def users():
    return store.list_users()


@app.get("/api/me")
async def me(uid: str = Depends(current_user)):
    return {**store.get_user(uid), "prefs": store.get_prefs(uid)}


@app.delete("/api/me/prefs/{key}")
async def forget(key: str, uid: str = Depends(current_user)):
    store.delete_pref(uid, key)
    return store.get_prefs(uid)


@app.get("/api/categories")
async def categories():
    return store.categories()


@app.get("/api/products")
async def products(q: str = "", category: str | None = None, subcategory: str | None = None,
                   max_price: int | None = None, limit: int = 24):
    items = product_index().search(q, Filters(category=category, subcategory=subcategory, max_price=max_price,
                                              in_stock_only=False), k=min(limit, 60))
    return [store.product_card(p) for p in items]


@app.get("/api/products/{product_id}")
async def product(product_id: str):
    p = store.get_product(product_id)
    if not p:
        raise HTTPException(404, "Not found")
    return {**store.product_card(p), "stock": p["stock"], "material": p["material"]}


class CartAdd(BaseModel):
    product_id: str
    size: str | None = None
    color: str | None = None
    qty: int = 1


class CartSet(BaseModel):
    product_id: str
    size: str | None = None
    qty: int


@app.get("/api/cart")
async def cart(uid: str = Depends(current_user)):
    return store.get_cart(uid)


@app.post("/api/cart")
async def cart_add(body: CartAdd, uid: str = Depends(current_user)):
    try:
        return store.add_to_cart(uid, body.product_id, body.size, body.color, body.qty)
    except store.StoreError as e:
        raise HTTPException(409, str(e))


@app.patch("/api/cart")
async def cart_set(body: CartSet, uid: str = Depends(current_user)):
    try:
        return store.set_cart_qty(uid, body.product_id, body.qty, body.size)
    except store.StoreError as e:
        raise HTTPException(409, str(e))


@app.get("/api/orders")
async def orders(uid: str = Depends(current_user)):
    return store.list_orders(uid)


@app.get("/api/graph", response_model=None)
async def graph_diagram():
    return {"mermaid": app.state.graph.get_graph().draw_mermaid()}


# ------------------------------------------------------------------ agent (SSE)

class ChatIn(BaseModel):
    thread_id: str = Field(min_length=4, max_length=64)
    message: str = Field(min_length=1, max_length=4000)


class ResumeIn(BaseModel):
    thread_id: str = Field(min_length=4, max_length=64)
    approved: bool


def sse(event: str, data: dict) -> dict:
    return {"event": event, "data": json.dumps(data, ensure_ascii=False, default=str)}


async def run_graph(graph_input, config: dict) -> AsyncIterator[dict]:
    graph = app.state.graph
    streamed_ids: set[str] = set()
    started = time.perf_counter()
    first_token_at: float | None = None
    try:
        async for mode, chunk in graph.astream(graph_input, config, stream_mode=["messages", "custom", "updates"]):
            if mode == "messages":
                msg, meta = chunk
                if meta.get("langgraph_node") not in SPECIALISTS:
                    continue  # skip router's structured output
                if isinstance(msg, AIMessageChunk):
                    text = text_of(msg.content)
                    for tc in msg.tool_call_chunks or []:
                        if tc.get("name"):
                            yield sse("tool", {"name": tc["name"], "label": TOOL_LABELS.get(tc["name"], tc["name"])})
                    if text:
                        first_token_at = first_token_at or time.perf_counter()
                        streamed_ids.add(msg.id)
                        yield sse("token", {"id": msg.id, "text": text})
            elif mode == "custom":
                yield sse(chunk.get("type", "custom"), chunk)
            elif mode == "updates":
                if "__interrupt__" in chunk:
                    for intr in chunk["__interrupt__"]:
                        yield sse("approval", intr.value)
                    continue
                for node, update in chunk.items():
                    for m in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                        if isinstance(m, AIMessage) and m.id not in streamed_ids and not m.tool_calls:
                            text = text_of(m.content)
                            if text:
                                yield sse("message", {"id": m.id or str(uuid.uuid4()), "text": text, "node": node})
    except Exception as e:
        log.exception("graph run failed")
        yield sse("error", {"message": _friendly_error(e)})
    finally:
        total = time.perf_counter() - started
        ttft = (first_token_at - started) if first_token_at else None
        log.info("turn finished in %.2fs (first token %s)", total, f"{ttft:.2f}s" if ttft else "n/a")
        yield sse("done", {"elapsed_ms": int(total * 1000)})


def _friendly_error(e: Exception) -> str:
    name = type(e).__name__
    if "Authentication" in name or "api_key" in str(e).lower():
        return "The assistant isn't configured with a valid API key. Check ANTHROPIC_API_KEY in .env."
    if "RateLimit" in name:
        return "The assistant is busy right now. Try again in a few seconds."
    if "Connect" in name:
        return "Couldn't reach the language model. Is it running?"
    return "Something went wrong on our side. Try again."


@app.post("/api/chat")
async def chat(body: ChatIn, uid: str = Depends(current_user)):
    config = thread_config(uid, body.thread_id)
    graph_input = {"messages": [HumanMessage(content=body.message)], "user_id": uid}
    return EventSourceResponse(run_graph(graph_input, config))


@app.post("/api/chat/resume")
async def resume(body: ResumeIn, uid: str = Depends(current_user)):
    config = thread_config(uid, body.thread_id)
    state = await app.state.graph.aget_state(config)
    if not any(t.interrupts for t in state.tasks):
        raise HTTPException(409, "Nothing is waiting for confirmation.")
    return EventSourceResponse(run_graph(Command(resume={"approved": body.approved}), config))


@app.get("/api/chat/{thread_id}")
async def history(thread_id: str, uid: str = Depends(current_user)):
    """Rebuild the visible conversation from the checkpoint, including product cards (from tool results)."""
    state = await app.state.graph.aget_state(thread_config(uid, thread_id))
    out, cards = [], []
    for m in state.values.get("messages", []):
        if isinstance(m, HumanMessage):
            out.append({"role": "user", "id": m.id, "text": text_of(m.content) if not isinstance(m.content, str) else m.content})
        elif isinstance(m, ToolMessage) and m.name in ("search_products", "compare_products"):
            try:
                payload = json.loads(m.content)
                rows = payload.get("results", []) if isinstance(payload, dict) else payload
                cards = [store.product_card(p) for p in store.get_products([r["id"] for r in rows])]
            except (ValueError, KeyError, TypeError):
                pass
        elif isinstance(m, AIMessage) and not m.tool_calls:
            text = text_of(m.content)
            if text:
                out.append({"role": "assistant", "id": m.id, "text": text, "products": cards})
                cards = []
    pending = next((i.value for t in state.tasks for i in t.interrupts), None)
    return {"messages": out, "pending": pending}
