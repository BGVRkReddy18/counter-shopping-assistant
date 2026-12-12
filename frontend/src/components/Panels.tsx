"use client";

import { useState } from "react";
import type { ApprovalPayload, Cart, Order, OrderBrief, Product } from "@/lib/api";
import { rupees, STATUS_LABEL, weekday } from "@/lib/format";

/* ---------------------------------------------------------------- compare */

export function Compare({ items }: { items: Product[] }) {
  const rows: [string, (p: Product) => React.ReactNode][] = [
    ["price", (p) => <span className="mono">{rupees(p.price)}</span>],
    ["rating", (p) => `${p.rating.toFixed(1)} (${p.review_count})`],
    ["good at", (p) => p.tags.join(", ")],
    ["colours", (p) => p.colors.join(", ")],
    ["in stock", (p) => (p.sizes.length ? p.sizes_in_stock.join(", ") || "none" : p.in_stock ? "yes" : "no")],
  ];
  return (
    <table className="compare">
      <thead>
        <tr>
          <th />
          {items.map((p) => (
            <td key={p.id}>{p.name}</td>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, cell]) => (
          <tr key={label}>
            <th scope="row">{label}</th>
            {items.map((p) => (
              <td key={p.id}>{cell(p)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/* ---------------------------------------------------------------- orders */

export function OrderTicket({ order }: { order: Order }) {
  const when = (ts: string) =>
    new Date(ts).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
  return (
    <section className="ticket">
      <header>
        <span className="status">{STATUS_LABEL[order.status] ?? order.status}</span>
        <span className="label">
          {order.id} · {rupees(order.total)}
        </span>
      </header>
      <ol className="timeline">
        {order.events.map((e, i) => (
          <li key={i}>
            <span className="when">{when(e.ts)}</span>
            <span>{e.note}</span>
          </li>
        ))}
      </ol>
      <footer>
        {order.items.map((it) => `${it.name}${it.size ? ` (${it.size})` : ""}`).join(" · ")}
        {order.eta && order.status !== "delivered" && <> — expected {weekday(order.eta)}</>}
        {order.tracking_no && (
          <>
            <br />
            <span className="mono">
              {order.courier} {order.tracking_no}
            </span>
          </>
        )}
      </footer>
    </section>
  );
}

export function OrderRows({ items }: { items: OrderBrief[] }) {
  return (
    <ul className="orderrows">
      {items.map((o) => (
        <li key={o.id}>
          <span className="mono">{o.id}</span>
          <span>
            {STATUS_LABEL[o.status] ?? o.status}
            <span className="label"> · {o.items.length === 1 ? o.items[0] : `${o.items.length} items`}</span>
          </span>
          <span className="mono">{rupees(o.total)}</span>
        </li>
      ))}
    </ul>
  );
}

/* ---------------------------------------------------------------- approval */

function Leader({ left, right, className = "" }: { left: React.ReactNode; right: React.ReactNode; className?: string }) {
  return (
    <div className={`leader ${className}`}>
      <span>{left}</span>
      <span className="dots" />
      <span>{right}</span>
    </div>
  );
}

export function Approval({
  payload,
  decided,
  onDecide,
}: {
  payload: ApprovalPayload;
  decided: "approved" | "declined" | null;
  onDecide: (approved: boolean) => void;
}) {
  const [busy, setBusy] = useState(false);
  const decide = (yes: boolean) => {
    setBusy(true);
    onDecide(yes);
  };
  const p = payload;
  return (
    <div className="approval">
      <div className="slip">
        <div className="title">{p.title}</div>
        {p.action === "place_order" && p.lines && (
          <>
            <hr />
            {p.lines.map((l) => (
              <div className="line" key={`${l.product_id}-${l.size}`}>
                <div className="what">{l.name}</div>
                <Leader
                  left={
                    <span className="variant">
                      {[l.size, l.color].filter(Boolean).join(" / ")} × {l.qty}
                    </span>
                  }
                  right={rupees(l.line_total)}
                />
              </div>
            ))}
            <hr />
            <Leader left="Subtotal" right={rupees(p.subtotal!)} />
            <Leader left="Delivery" right={p.shipping ? rupees(p.shipping) : "free"} />
            <Leader className="total" left="Total" right={rupees(p.total!)} />
            <hr />
            <div className="addr">
              To {p.address}
              <br />
              Paying with {p.payment} · arrives by {weekday(p.eta)}
            </div>
          </>
        )}
        {(p.action === "cancel_order" || p.action === "request_return") && (
          <>
            <hr />
            {p.items?.map((it) => (
              <Leader
                key={`${it.product_id}-${it.size}`}
                left={<span className="what">{it.name}</span>}
                right={rupees(it.unit_price * it.qty)}
              />
            ))}
            <hr />
            <Leader left="Reason" right={<span style={{ fontFamily: "var(--sans)" }}>{p.reason}</span>} />
            <Leader className="total" left="Refund" right={rupees(p.refund ?? 0)} />
            <div className="addr" style={{ marginTop: 8 }}>
              Back to {p.payment}
              {p.action === "request_return" && p.days_left !== undefined && (
                <>
                  {" "}
                  · {p.days_left} day{p.days_left === 1 ? "" : "s"} left in the return window
                </>
              )}
              {p.not_returnable && p.not_returnable.length > 0 && (
                <>
                  <br />
                  Not included: {p.not_returnable.join(", ")} (non-returnable)
                </>
              )}
            </div>
          </>
        )}
        {decided ? (
          <div className="decided">
            {decided === "approved" ? "Confirmed." : "Declined. Nothing changed."}
          </div>
        ) : (
          <div className="actions">
            <button className="checkout" disabled={busy} onClick={() => decide(true)}>
              {busy ? "One moment…" : p.confirm_label}
            </button>
            <button className="textbtn" disabled={busy} onClick={() => decide(false)}>
              Not now
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- receipt (cart) */

export function Receipt({
  cart,
  flash,
  busy,
  onQty,
  onCheckout,
}: {
  cart: Cart | null;
  flash: string | null;
  busy: boolean;
  onQty: (productId: string, size: string, qty: number) => void;
  onCheckout: () => void;
}) {
  const blocked = cart?.lines.some((l) => l.issue);
  return (
    <div className="slip">
      <div className="head">
        <b>Your bag</b>
        <span className="label">
          {cart?.item_count ? `${cart.item_count} item${cart.item_count === 1 ? "" : "s"}` : "empty"}
        </span>
      </div>
      <hr />
      {!cart || cart.lines.length === 0 ? (
        <div className="empty">
          Nothing in here yet.
          <br />
          Add things from the cards, or ask for them.
        </div>
      ) : (
        <>
          {cart.lines.map((l) => (
            <div className={`line${flash === l.product_id ? " flash" : ""}`} key={`${l.product_id}-${l.size}-${l.color}`}>
              <div className="what">{l.name}</div>
              <Leader
                left={
                  <span className="variant">
                    <span className="qty" style={{ marginRight: 8 }}>
                      <button aria-label="One fewer" onClick={() => onQty(l.product_id, l.size, l.qty - 1)}>
                        −
                      </button>
                      <span>{l.qty}</span>
                      <button aria-label="One more" onClick={() => onQty(l.product_id, l.size, l.qty + 1)}>
                        +
                      </button>
                    </span>
                    {[l.size, l.color].filter(Boolean).join(" / ")}
                  </span>
                }
                right={rupees(l.line_total)}
              />
              {l.issue && <div className="warn">{l.issue}</div>}
            </div>
          ))}
          <hr />
          <Leader left="Subtotal" right={rupees(cart.subtotal)} />
          {cart.savings > 0 && <Leader left="You save" right={`−${rupees(cart.savings)}`} />}
          <Leader left="Delivery" right={cart.shipping ? rupees(cart.shipping) : "free"} />
          <Leader className="total" left="Total" right={rupees(cart.total)} />
          {cart.shipping > 0 && (
            <div className="note">Add {rupees(999 - cart.subtotal)} more for free delivery.</div>
          )}
          <button className="checkout" disabled={busy || blocked} onClick={onCheckout}>
            {blocked ? "Fix the items above first" : "Check out"}
          </button>
          <div className="note">
            Checking out asks the counter to prepare your order. Nothing is charged until you confirm the slip.
          </div>
        </>
      )}
    </div>
  );
}
