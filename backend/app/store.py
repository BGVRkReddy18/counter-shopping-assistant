"""Domain logic for the store. Both the REST API and the agent's tools go through here,
so the rules (stock, return windows, what can be cancelled) live in exactly one place."""

import json
import random
from datetime import datetime, timedelta

from app.db import connect, row_to_dict

RETURN_WINDOW_DAYS = 15
FREE_SHIPPING_MIN = 999
SHIPPING_FEE = 79
CANCELLABLE = {"placed", "packed"}
NON_RETURNABLE_SUBCATS = {"Headphones & earbuds"}  # hygiene rule for in-ear products, see returns.md


class StoreError(Exception):
    """A business-rule failure the agent should explain to the customer, not retry."""


def now() -> datetime:
    return datetime.now()


# ---------------------------------------------------------------- products

def get_product(product_id: str) -> dict | None:
    with connect() as conn:
        return row_to_dict(conn.execute("SELECT * FROM products WHERE id = ?", (product_id.strip().upper(),)).fetchone())


def get_products(ids: list[str]) -> list[dict]:
    if not ids:
        return []
    with connect() as conn:
        q = f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))})"
        rows = {r["id"]: row_to_dict(r) for r in conn.execute(q, [i.strip().upper() for i in ids])}
    return [rows[i.strip().upper()] for i in ids if i.strip().upper() in rows]


def all_products() -> list[dict]:
    with connect() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id")]


def categories() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT category, subcategory, COUNT(*) AS n FROM products GROUP BY category, subcategory ORDER BY category")]


def in_stock(p: dict, size: str | None = None) -> bool:
    if size:
        return p["stock"].get(size, 0) > 0
    return any(v > 0 for v in p["stock"].values())


def product_card(p: dict) -> dict:
    """The shape the UI renders. Kept small on purpose."""
    return {
        "id": p["id"], "name": p["name"], "brand": p["brand"], "category": p["category"],
        "subcategory": p["subcategory"], "price": p["price"], "mrp": p["mrp"], "rating": p["rating"],
        "review_count": p["review_count"], "colors": p["colors"], "sizes": p["sizes"],
        "sizes_in_stock": [s for s, q in p["stock"].items() if q > 0 and s != "one"],
        "in_stock": in_stock(p), "tags": p["tags"], "tone": p["tone"], "description": p["description"],
    }


# ---------------------------------------------------------------- users & memory

def get_user(user_id: str) -> dict | None:
    with connect() as conn:
        return row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def list_users() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT id, name, city FROM users ORDER BY member_since")]


def get_prefs(user_id: str) -> dict[str, str]:
    with connect() as conn:
        return {r["key"]: r["value"] for r in conn.execute(
            "SELECT key, value FROM user_prefs WHERE user_id = ? ORDER BY key", (user_id,))}


def set_pref(user_id: str, key: str, value: str) -> None:
    key = key.strip().lower().replace(" ", "_")[:40]
    with connect() as conn:
        conn.execute(
            "INSERT INTO user_prefs VALUES (?,?,?,?) ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (user_id, key, value.strip()[:200], now().isoformat()))


def delete_pref(user_id: str, key: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM user_prefs WHERE user_id = ? AND key = ?", (user_id, key))


# ---------------------------------------------------------------- cart

def _resolve_variant(p: dict, size: str | None, color: str | None) -> tuple[str, str]:
    if p["sizes"]:
        if not size:
            raise StoreError(f"{p['name']} comes in sizes {', '.join(p['sizes'])}. Which size?")
        match = next((s for s in p["sizes"] if s.lower().replace(" ", "") == size.lower().replace(" ", "")), None)
        if match is None:
            raise StoreError(f"{p['name']} isn't made in size {size}. Available sizes: {', '.join(p['sizes'])}.")
        size = match
    else:
        size = ""
    if color:
        cmatch = next((c for c in p["colors"] if c.lower() == color.lower().strip()), None)
        if cmatch is None:
            raise StoreError(f"{p['name']} comes in {', '.join(p['colors'])}, not {color}.")
        color = cmatch
    else:
        color = p["colors"][0]
    return size, color


def get_cart(user_id: str) -> dict:
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM cart_items WHERE user_id = ? ORDER BY added_at", (user_id,))]
    products = {p["id"]: p for p in get_products([r["product_id"] for r in rows])}
    lines, subtotal, savings = [], 0, 0
    for r in rows:
        p = products.get(r["product_id"])
        if not p:
            continue
        stock_key = r["size"] or "one"
        available = p["stock"].get(stock_key, 0)
        line_total = p["price"] * r["qty"]
        subtotal += line_total
        savings += (p["mrp"] - p["price"]) * r["qty"]
        lines.append({
            "product_id": p["id"], "name": p["name"], "brand": p["brand"], "size": r["size"],
            "color": r["color"], "qty": r["qty"], "unit_price": p["price"], "mrp": p["mrp"],
            "line_total": line_total, "tone": p["tone"], "available": available,
            "issue": None if available >= r["qty"] else ("out of stock" if available == 0 else f"only {available} left"),
        })
    shipping = 0 if subtotal >= FREE_SHIPPING_MIN or subtotal == 0 else SHIPPING_FEE
    return {"lines": lines, "item_count": sum(line["qty"] for line in lines), "subtotal": subtotal,
            "savings": savings, "shipping": shipping, "total": subtotal + shipping}


def add_to_cart(user_id: str, product_id: str, size: str | None = None, color: str | None = None, qty: int = 1) -> dict:
    p = get_product(product_id)
    if not p:
        raise StoreError(f"No product with id {product_id}.")
    size, color = _resolve_variant(p, size, color)
    qty = int(qty)
    if not 1 <= qty <= 10:
        raise StoreError("You can add between 1 and 10 of an item at a time.")
    available = p["stock"].get(size or "one", 0)
    with connect() as conn:
        existing = conn.execute(
            "SELECT qty FROM cart_items WHERE user_id=? AND product_id=? AND size=? AND color=?",
            (user_id, p["id"], size, color)).fetchone()
        new_qty = qty + (existing["qty"] if existing else 0)
        if new_qty > 10:
            raise StoreError("That would put more than 10 of one item in the cart.")
        if available == 0:
            raise StoreError(f"{p['name']}{' in ' + size if size else ''} is out of stock.")
        if new_qty > available:
            raise StoreError(f"Only {available} of {p['name']}{' in ' + size if size else ''} left in stock.")
        conn.execute(
            "INSERT INTO cart_items VALUES (?,?,?,?,?,?) ON CONFLICT(user_id, product_id, size, color) DO UPDATE SET qty=excluded.qty",
            (user_id, p["id"], size, color, new_qty, now().isoformat()))
    return get_cart(user_id)


def set_cart_qty(user_id: str, product_id: str, qty: int, size: str | None = None, color: str | None = None) -> dict:
    product_id = product_id.strip().upper()
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM cart_items WHERE user_id=? AND product_id=?", (user_id, product_id))]
        if size is not None:
            rows = [r for r in rows if r["size"].lower().replace(" ", "") == size.lower().replace(" ", "")]
        if color:
            rows = [r for r in rows if r["color"].lower() == color.lower()]
        if not rows:
            raise StoreError("That item isn't in the cart.")
        if len(rows) > 1:
            raise StoreError("There are several variants of that item in the cart: "
                             + ", ".join(f"{r['size'] or 'one size'}/{r['color']}" for r in rows) + ". Which one?")
        r = rows[0]
        if qty <= 0:
            conn.execute("DELETE FROM cart_items WHERE user_id=? AND product_id=? AND size=? AND color=?",
                         (user_id, product_id, r["size"], r["color"]))
        else:
            p = get_product(product_id)
            available = p["stock"].get(r["size"] or "one", 0) if p else 0
            if qty > min(available, 10):
                raise StoreError(f"Only {available} left in stock." if qty > available else "Maximum 10 of one item.")
            conn.execute("UPDATE cart_items SET qty=? WHERE user_id=? AND product_id=? AND size=? AND color=?",
                         (qty, user_id, product_id, r["size"], r["color"]))
    return get_cart(user_id)


def clear_cart(user_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))


# ---------------------------------------------------------------- orders

def _order_with_items(conn, order: dict) -> dict:
    order["items"] = [dict(r) for r in conn.execute("SELECT * FROM order_items WHERE order_id=?", (order["id"],))]
    order["events"] = [dict(r) for r in conn.execute(
        "SELECT ts, status, note FROM order_events WHERE order_id=? ORDER BY ts", (order["id"],))]
    ret = conn.execute("SELECT * FROM returns WHERE order_id=? ORDER BY created_at DESC", (order["id"],)).fetchone()
    order["return"] = dict(ret) if ret else None
    return order


def list_orders(user_id: str) -> list[dict]:
    with connect() as conn:
        orders = [dict(r) for r in conn.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC", (user_id,))]
        return [_order_with_items(conn, o) for o in orders]


def get_order(user_id: str, order_id: str) -> dict:
    oid = order_id.strip().upper()
    if not oid.startswith("CG-"):
        oid = f"CG-{oid}"
    with connect() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, user_id)).fetchone()
        if not row:
            # Same message whether it doesn't exist or belongs to someone else: don't leak order ids.
            raise StoreError(f"I couldn't find order {oid} on your account.")
        return _order_with_items(conn, dict(row))


def checkout_preview(user_id: str) -> dict:
    cart = get_cart(user_id)
    if not cart["lines"]:
        raise StoreError("The cart is empty.")
    problems = [f"{line['name']} ({line['size'] or 'one size'}): {line['issue']}" for line in cart["lines"] if line["issue"]]
    if problems:
        raise StoreError("Some items can't be ordered right now: " + "; ".join(problems))
    user = get_user(user_id)
    eta = (now() + timedelta(days=3 if user["city"] in {"Bengaluru", "Hyderabad", "Pune", "Chennai", "Mumbai"} else 6)).date()
    return {**cart, "address": user["address"], "payment_label": user["payment_label"],
            "eta": eta.isoformat(), "name": user["name"]}


def place_order(user_id: str) -> dict:
    preview = checkout_preview(user_id)
    oid = f"CG-{random.randint(50000, 99999)}"
    ts = now().isoformat(timespec="minutes")
    with connect() as conn:
        # Re-check and decrement stock inside the same transaction as the insert.
        for line in preview["lines"]:
            p = row_to_dict(conn.execute("SELECT * FROM products WHERE id=?", (line["product_id"],)).fetchone())
            key = line["size"] or "one"
            if p["stock"].get(key, 0) < line["qty"]:
                raise StoreError(f"{p['name']} just went out of stock.")
            p["stock"][key] -= line["qty"]
            conn.execute("UPDATE products SET stock=? WHERE id=?", (json.dumps(p["stock"]), p["id"]))
        conn.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (oid, user_id, "placed", ts, preview["eta"], None, preview["subtotal"], preview["shipping"],
                      preview["total"], preview["address"], preview["payment_label"], None, None))
        conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?,?,?)",
                         [(oid, line["product_id"], line["name"], line["size"], line["color"], line["qty"], line["unit_price"])
                          for line in preview["lines"]])
        conn.execute("INSERT INTO order_events VALUES (?,?,?,?)", (oid, ts, "placed", "Order confirmed"))
        conn.execute("DELETE FROM cart_items WHERE user_id=?", (user_id,))
    return get_order(user_id, oid)


def check_cancellable(user_id: str, order_id: str) -> dict:
    order = get_order(user_id, order_id)
    if order["status"] not in CANCELLABLE:
        raise StoreError(f"Order {order['id']} is {order['status'].replace('_', ' ')}, so it can't be cancelled any more. "
                         "Once it's delivered you can request a return.")
    return order


def cancel_order(user_id: str, order_id: str, reason: str) -> dict:
    order = check_cancellable(user_id, order_id)
    ts = now().isoformat(timespec="minutes")
    with connect() as conn:
        for it in order["items"]:
            p = row_to_dict(conn.execute("SELECT * FROM products WHERE id=?", (it["product_id"],)).fetchone())
            if p:
                key = it["size"] or "one"
                p["stock"][key] = p["stock"].get(key, 0) + it["qty"]
                conn.execute("UPDATE products SET stock=? WHERE id=?", (json.dumps(p["stock"]), p["id"]))
        conn.execute("UPDATE orders SET status='cancelled', eta=NULL WHERE id=?", (order["id"],))
        conn.execute("INSERT INTO order_events VALUES (?,?,?,?)", (order["id"], ts, "cancelled", f"Cancelled: {reason}"))
    return get_order(user_id, order["id"])


def check_returnable(user_id: str, order_id: str) -> dict:
    order = get_order(user_id, order_id)
    if order["status"] in ("return_requested", "returned"):
        raise StoreError(f"A return is already {order['status'].replace('_', ' ')} for {order['id']}.")
    if order["status"] != "delivered":
        raise StoreError(f"Order {order['id']} is {order['status'].replace('_', ' ')}; returns open once it's delivered.")
    delivered = datetime.fromisoformat(order["delivered_at"])
    days = (now() - delivered).days
    if days > RETURN_WINDOW_DAYS:
        raise StoreError(f"Order {order['id']} was delivered {days} days ago, outside the {RETURN_WINDOW_DAYS}-day return window. "
                         "If it's faulty, it may still be covered by warranty.")
    products = {p["id"]: p for p in get_products([i["product_id"] for i in order["items"]])}
    blocked = [i["name"] for i in order["items"] if products.get(i["product_id"], {}).get("subcategory") in NON_RETURNABLE_SUBCATS]
    refund = sum(i["qty"] * i["unit_price"] for i in order["items"]
                 if products.get(i["product_id"], {}).get("subcategory") not in NON_RETURNABLE_SUBCATS)
    if refund == 0:
        raise StoreError(f"Nothing in {order['id']} can be returned: opened earbuds and headphones are non-returnable for hygiene reasons.")
    if order["total"] < FREE_SHIPPING_MIN:
        refund -= SHIPPING_FEE
    order["refund_amount"] = refund
    order["days_left"] = RETURN_WINDOW_DAYS - days
    order["non_returnable"] = blocked
    return order


def request_return(user_id: str, order_id: str, reason: str) -> dict:
    order = check_returnable(user_id, order_id)
    ts = now().isoformat(timespec="minutes")
    rid = f"RT-{random.randint(10000, 99999)}"
    with connect() as conn:
        conn.execute("INSERT INTO returns VALUES (?,?,?,?,?,?,?)",
                     (rid, order["id"], user_id, reason, "pickup_scheduled", order["refund_amount"], ts))
        conn.execute("UPDATE orders SET status='return_requested' WHERE id=?", (order["id"],))
        conn.execute("INSERT INTO order_events VALUES (?,?,?,?)",
                     (order["id"], ts, "return_requested", f"Return {rid} raised; pickup in 1–2 days"))
    return get_order(user_id, order["id"])
