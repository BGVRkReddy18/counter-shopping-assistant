"""Tools the specialist agents can call.

Two output channels per tool:
- the return value goes back to the model (compact JSON, only what it needs to reason)
- `emit(...)` pushes a structured event to the UI over the stream (product cards, cart, order timeline)

Irreversible actions (placing an order, cancelling, returning) don't execute here. They validate, then
return a Command that sets `pending_action`; the graph's approval node interrupts for the customer.
"""

import json
from typing import Annotated, Any

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.config import get_stream_writer
from langgraph.types import Command

from app import store
from app.retrieval import Filters, policy_index, product_index


def _uid(config: RunnableConfig) -> str:
    return config["configurable"]["user_id"]


def emit(event: dict[str, Any]) -> None:
    try:
        get_stream_writer()(event)
    except Exception:  # not running inside a streamed graph (tests, evals)
        pass


def _j(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _brief(p: dict) -> dict:
    """What the model sees about a product in search results."""
    return {"id": p["id"], "name": p["name"], "price": p["price"], "mrp": p["mrp"], "rating": p["rating"],
            "reviews": p["review_count"], "tags": p["tags"], "colors": p["colors"],
            "sizes_in_stock": [s for s, q in p["stock"].items() if q > 0 and s != "one"] or None}


def _cart_brief(cart: dict) -> dict:
    return {"items": [{"id": line["product_id"], "name": line["name"], "size": line["size"] or None, "color": line["color"],
                       "qty": line["qty"], "line_total": line["line_total"], "issue": line["issue"]} for line in cart["lines"]],
            "subtotal": cart["subtotal"], "shipping": cart["shipping"], "total": cart["total"]}


# ------------------------------------------------------------------ shopping

@tool
async def search_products(
    query: str,
    category: str | None = None,
    subcategory: str | None = None,
    brand: str | None = None,
    min_price: int | None = None,
    max_price: int | None = None,
    size: str | None = None,
    color: str | None = None,
    min_rating: float | None = None,
    limit: int = 6,
) -> str:
    """Search the catalogue. `query` is free text describing what the customer wants (use, features, feel).
    Filters are hard constraints. category is one of: Footwear, Apparel, Home & Kitchen, Electronics, Outdoor.
    subcategory examples: Running shoes, Trail shoes, Sneakers, Sandals, T-shirts, Hoodies & sweatshirts,
    Jeans & chinos, Rain jackets, Kurtas, Cookware, Coffee & tea, Knives & tools, Bedding, Headphones & earbuds,
    Chargers & power, Keyboards & mice, Smartwatches, Backpacks, Camping, Bottles.
    size is e.g. "UK 9", "M", "32", "Queen" and only returns items in stock in that size. Prices are in rupees."""
    f = Filters(category=category, subcategory=subcategory, brand=brand, min_price=min_price, max_price=max_price,
                size=size, color=color, min_rating=min_rating)
    results = product_index().search(query, f, k=max(1, min(limit, 8)))
    emit({"type": "products", "query": query, "items": [store.product_card(p) for p in results]})
    if not results:
        return _j({"results": [], "note": "Nothing matched these filters. Consider relaxing price, size or colour."})
    return _j({"results": [_brief(p) for p in results]})


@tool
async def get_product_details(product_id: str) -> str:
    """Full details for one product: description, material, stock by size, colours."""
    p = store.get_product(product_id)
    if not p:
        return _j({"error": f"No product {product_id}"})
    emit({"type": "products", "query": None, "items": [store.product_card(p)]})
    return _j({k: p[k] for k in ("id", "name", "brand", "subcategory", "price", "mrp", "rating", "review_count",
                                 "colors", "stock", "tags", "material", "description")})


@tool
async def compare_products(product_ids: list[str]) -> str:
    """Side-by-side comparison of 2-4 products by id."""
    ps = store.get_products(product_ids[:4])
    if len(ps) < 2:
        return _j({"error": "Need at least two valid product ids to compare."})
    emit({"type": "compare", "items": [store.product_card(p) for p in ps]})
    return _j([{**_brief(p), "description": p["description"]} for p in ps])


@tool
async def view_cart(config: RunnableConfig) -> str:
    """Show the customer's current cart with totals."""
    cart = store.get_cart(_uid(config))
    emit({"type": "cart", "cart": cart})
    return _j(_cart_brief(cart))


@tool
async def add_to_cart(product_id: str, config: RunnableConfig, size: str | None = None,
                      color: str | None = None, quantity: int = 1) -> str:
    """Add a product to the cart. Sized products (shoes, clothes, bedding) need a size."""
    try:
        cart = store.add_to_cart(_uid(config), product_id, size, color, quantity)
    except store.StoreError as e:
        return _j({"ok": False, "reason": str(e)})
    product_index().refresh()
    emit({"type": "cart", "cart": cart, "highlight": product_id.upper()})
    return _j({"ok": True, "cart": _cart_brief(cart)})


@tool
async def update_cart(product_id: str, quantity: int, config: RunnableConfig, size: str | None = None) -> str:
    """Change the quantity of a cart item. quantity 0 removes it."""
    try:
        cart = store.set_cart_qty(_uid(config), product_id, quantity, size)
    except store.StoreError as e:
        return _j({"ok": False, "reason": str(e)})
    emit({"type": "cart", "cart": cart})
    return _j({"ok": True, "cart": _cart_brief(cart)})


@tool
async def remember_preference(key: str, value: str, config: RunnableConfig) -> str:
    """Save a durable fact about the customer for future conversations, e.g. key "shoe_size" value "UK 9",
    key "budget", "favourite_brands", "avoid", "activity". Overwrites the previous value for that key."""
    store.set_pref(_uid(config), key, value)
    emit({"type": "memory", "key": key, "value": value})
    return _j({"ok": True})


@tool
async def start_checkout(config: RunnableConfig, tool_call_id: Annotated[str, InjectedToolCallId]) -> Command:
    """Begin checkout for everything in the cart. Validates the cart and opens a confirmation panel for the
    customer. The order is only placed if they confirm."""
    try:
        preview = store.checkout_preview(_uid(config))
    except store.StoreError as e:
        return Command(update={"messages": [ToolMessage(_j({"ok": False, "reason": str(e)}), tool_call_id=tool_call_id)]})
    msg = _j({"ok": True, "status": "awaiting_customer_confirmation", "total": preview["total"],
              "eta": preview["eta"], "pay_with": preview["payment_label"]})
    return Command(update={"pending_action": {"type": "place_order"},
                           "messages": [ToolMessage(msg, tool_call_id=tool_call_id)]})


# ------------------------------------------------------------------ orders

def _order_brief(o: dict) -> dict:
    return {"id": o["id"], "status": o["status"], "placed": o["created_at"][:10], "eta": o["eta"],
            "delivered": (o["delivered_at"] or "")[:10] or None, "total": o["total"],
            "items": [f"{i['name']}{' (' + i['size'] + ')' if i['size'] else ''} x{i['qty']}" for i in o["items"]]}


@tool
async def list_orders(config: RunnableConfig) -> str:
    """List the customer's orders, newest first."""
    orders = store.list_orders(_uid(config))
    emit({"type": "orders", "items": [_order_brief(o) for o in orders]})
    return _j([_order_brief(o) for o in orders])


@tool
async def get_order(order_id: str, config: RunnableConfig) -> str:
    """Status, courier, tracking number and delivery timeline for one order (e.g. CG-41079)."""
    try:
        o = store.get_order(_uid(config), order_id)
    except store.StoreError as e:
        return _j({"error": str(e)})
    emit({"type": "order", "order": o})
    return _j({**_order_brief(o), "courier": o["courier"], "tracking_no": o["tracking_no"],
               "timeline": [f"{e['ts']} {e['status']}: {e['note']}" for e in o["events"]], "return": o["return"]})


@tool
async def cancel_order(order_id: str, reason: str, config: RunnableConfig,
                       tool_call_id: Annotated[str, InjectedToolCallId]) -> Command:
    """Request cancellation of an order that hasn't shipped. Opens a confirmation panel for the customer."""
    try:
        o = store.check_cancellable(_uid(config), order_id)
    except store.StoreError as e:
        return Command(update={"messages": [ToolMessage(_j({"ok": False, "reason": str(e)}), tool_call_id=tool_call_id)]})
    return Command(update={
        "pending_action": {"type": "cancel_order", "order_id": o["id"], "reason": reason},
        "messages": [ToolMessage(_j({"ok": True, "status": "awaiting_customer_confirmation", "refund": o["total"]}),
                                 tool_call_id=tool_call_id)]})


@tool
async def request_return(order_id: str, reason: str, config: RunnableConfig,
                         tool_call_id: Annotated[str, InjectedToolCallId]) -> Command:
    """Request a return and refund for a delivered order. Checks the return window and non-returnable items,
    then opens a confirmation panel for the customer."""
    try:
        o = store.check_returnable(_uid(config), order_id)
    except store.StoreError as e:
        return Command(update={"messages": [ToolMessage(_j({"ok": False, "reason": str(e)}), tool_call_id=tool_call_id)]})
    return Command(update={
        "pending_action": {"type": "request_return", "order_id": o["id"], "reason": reason},
        "messages": [ToolMessage(_j({"ok": True, "status": "awaiting_customer_confirmation",
                                     "refund": o["refund_amount"], "days_left_in_window": o["days_left"],
                                     "not_returnable": o["non_returnable"]}), tool_call_id=tool_call_id)]})


# ------------------------------------------------------------------ policy

@tool
async def search_policies(question: str) -> str:
    """Search the store's policy documents (shipping, returns, refunds, cancellations, warranty, payments, sizing)."""
    hits = policy_index().search(question, k=3)
    emit({"type": "sources", "items": [{"source": h["source"], "section": h["section"]} for h in hits]})
    return _j([{"source": f"{h['title']} › {h['section']}", "text": h["text"]} for h in hits])


SHOPPING_TOOLS = [search_products, get_product_details, compare_products, view_cart, add_to_cart, update_cart,
                  remember_preference, start_checkout]
ORDER_TOOLS = [list_orders, get_order, cancel_order, request_return]
POLICY_TOOLS = [search_policies]
TOOLSETS = {"shopping": SHOPPING_TOOLS, "orders": ORDER_TOOLS, "policy": POLICY_TOOLS, "general": []}
ALL_TOOLS = SHOPPING_TOOLS + ORDER_TOOLS + POLICY_TOOLS
