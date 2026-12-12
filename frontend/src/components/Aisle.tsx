"use client";

import type { Me, Order } from "@/lib/api";
import { STATUS_LABEL } from "@/lib/format";

type Props = {
  me: Me | null;
  orders: Order[];
  freshPref: string | null;
  engine: string;
  onForget: (key: string) => void;
  onAsk: (text: string) => void;
};

export function Aisle({ me, orders, freshPref, engine, onForget, onAsk }: Props) {
  const prefs = Object.entries(me?.prefs ?? {});
  return (
    <aside className="aisle">
      <section className="memory">
        <h2>What we remember</h2>
        <p className="hint">Things you&apos;ve told the counter. It uses them next time. Hover to forget one.</p>
        {prefs.length === 0 ? (
          <p className="hint">Nothing yet.</p>
        ) : (
          <dl>
            {prefs.map(([k, v]) => (
              <div className={`fact${freshPref === k ? " fresh" : ""}`} key={k}>
                <dt>{k.replace(/_/g, " ")}</dt>
                <dd>{v}</dd>
                <button className="forget" aria-label={`Forget ${k}`} onClick={() => onForget(k)}>
                  ×
                </button>
              </div>
            ))}
          </dl>
        )}
      </section>

      <section>
        <h2>Recent orders</h2>
        <p className="hint">Click one to ask about it.</p>
        <ul className="orderlist">
          {orders.slice(0, 6).map((o) => (
            <li key={o.id}>
              <button onClick={() => onAsk(`What's happening with ${o.id}?`)}>
                <span className="oid">{o.id}</span>
                <span className="ostatus">{STATUS_LABEL[o.status] ?? o.status}</span>
                <span className="oitems">{o.items.map((i) => i.name).join(", ")}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <div className="engine label">
        {engine}
        <br />
        LangGraph · hybrid retrieval
      </div>
    </aside>
  );
}
