"use client";

import { useEffect, useState } from "react";
import { Aisle } from "@/components/Aisle";
import { Composer } from "@/components/Composer";
import { Receipt } from "@/components/Panels";
import { Transcript } from "@/components/Transcript";
import { api } from "@/lib/api";
import { rupees } from "@/lib/format";
import { useCounter } from "@/lib/useCounter";

export default function CounterPage() {
  const c = useCounter();
  const [users, setUsers] = useState<{ id: string; name: string; city: string }[]>([]);
  const [engine, setEngine] = useState("connecting…");
  const [bagOpen, setBagOpen] = useState(false);

  useEffect(() => {
    api.users().then(setUsers).catch(() => setEngine("backend offline"));
    api
      .health()
      .then((h) => setEngine(h.provider === "anthropic" ? "Claude Opus 5.5" : `Ollama (local)`))
      .catch(() => setEngine("backend offline"));
  }, []);

  const firstName = c.me?.name.split(" ")[0];

  return (
    <div className="shell">
      <header className="masthead">
        <span className="wordmark">
          Common Goods <em>counter</em>
        </span>
        <span className="where label">est. 2019 · Hosur</span>
        <span className="spacer" />
        <label className="who">
          <span className="as">Shopping as</span>
          <select value={c.userId} onChange={(e) => c.switchUser(e.target.value)}>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </select>
        </label>
        <button className="textbtn newchat" onClick={c.newConversation}>
          New conversation
        </button>
      </header>

      <Aisle
        me={c.me}
        orders={c.orders}
        freshPref={c.freshPref}
        engine={engine}
        onForget={c.forget}
        onAsk={c.send}
      />

      <main className="counter">
        <Transcript turns={c.turns} firstName={firstName} onAsk={c.send} onDecide={c.decide} onAdd={c.addToBag} />
        <Composer busy={c.busy} onSend={c.send} onStop={c.stop} />
      </main>

      <aside className={`till${bagOpen ? " open" : ""}`}>
        <Receipt
          cart={c.cart}
          flash={c.flash}
          busy={c.busy}
          onQty={c.setQty}
          onCheckout={() => {
            setBagOpen(false);
            c.send("I'd like to check out.");
          }}
        />
      </aside>

      <button className="bagbar" onClick={() => setBagOpen((o) => !o)} aria-expanded={bagOpen}>
        <span>Bag · {c.cart?.item_count ?? 0} items</span>
        <span>{rupees(c.cart?.total ?? 0)}</span>
      </button>
    </div>
  );
}
