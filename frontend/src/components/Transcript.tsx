"use client";

import { useEffect, useRef } from "react";
import type { Block, Turn } from "@/lib/useCounter";
import { DESK } from "@/lib/format";
import { Prose } from "./Prose";
import { Shelf } from "./ProductCard";
import { Approval, Compare, OrderRows, OrderTicket } from "./Panels";

const ASKS = [
  "Running shoes for flat feet, under ₹5,000",
  "A gift for someone getting into pour-over coffee",
  "Where's my last order?",
  "Compare two noise-cancelling headphones",
  "Can I still return something from my last delivery?",
  "How long do refunds take for cash on delivery?",
];

type Props = {
  turns: Turn[];
  firstName: string | undefined;
  onAsk: (text: string) => void;
  onDecide: (turnId: string, approved: boolean) => void;
  onAdd: (productId: string, size?: string) => Promise<string | null>;
};

export function Transcript({ turns, firstName, onAsk, onDecide, onAdd }: Props) {
  const end = useRef<HTMLDivElement>(null);
  const last = turns[turns.length - 1];
  const fingerprint = last ? `${turns.length}:${last.blocks.length}:${last.live}` : "";

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [fingerprint]);

  if (!turns.length) {
    return (
      <div className="transcript">
        <div className="transcript-inner opening">
          <h1>
            The counter is open{firstName ? <>, <em>{firstName}</em></> : null}.
          </h1>
          <p>
            Ask the way you&apos;d ask someone behind the counter. I can look through the shelves, put things in your
            bag, check where an order has got to, and read you the fine print on returns.
          </p>
          <ol className="asks" aria-label="Things people ask">
            {ASKS.map((a, i) => (
              <li key={a}>
                <button onClick={() => onAsk(a)}>
                  <span className="n">{String(i + 1).padStart(2, "0")}</span>
                  {a}
                  <span className="arrow">→</span>
                </button>
              </li>
            ))}
          </ol>
        </div>
      </div>
    );
  }

  return (
    <div className="transcript" aria-live="polite">
      <div className="transcript-inner">
        {turns.map((t) => (
          <TurnView key={t.id} turn={t} onDecide={onDecide} onAdd={onAdd} />
        ))}
        <div ref={end} />
      </div>
    </div>
  );
}

function TurnView({ turn: t, onDecide, onAdd }: { turn: Turn } & Pick<Props, "onDecide" | "onAdd">) {
  const lastTextIdx = t.blocks.map((b) => b.kind).lastIndexOf("text");
  const meta = [
    t.route && `${DESK[t.route] ?? t.route}${t.fastPath ? " (direct)" : ""}`,
    t.tools.length > 0 && [...new Set(t.tools)].join(", "),
    t.route && t.elapsedMs ? `${(t.elapsedMs / 1000).toFixed(1)}s` : null,
  ].filter(Boolean) as string[];
  return (
    <section className="turn">
      <div className="ask">
        <span className="label">you</span>
        <p>{t.ask}</p>
      </div>
      <div className="reply">
        {t.blocks.map((b, i) => (
          <BlockView
            key={i}
            block={b}
            live={t.streaming && i === lastTextIdx && i === t.blocks.length - 1}
            onDecide={(yes) => onDecide(t.id, yes)}
            onAdd={onAdd}
          />
        ))}
        {t.streaming && t.live && (
          <div className="activity">
            <span className="live">{t.live}…</span>
          </div>
        )}
        {!t.streaming && meta.length > 0 && (
          <div className="meta">
            {meta.map((m, i) => (
              <span key={i}>
                {i > 0 && <span className="sep">/</span>}
                {m}
              </span>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

function BlockView({
  block: b,
  live,
  onDecide,
  onAdd,
}: {
  block: Block;
  live: boolean;
  onDecide: (yes: boolean) => void;
  onAdd: Props["onAdd"];
}) {
  switch (b.kind) {
    case "text":
      return <Prose text={b.text} live={live} />;
    case "products":
      return <Shelf items={b.items} onAdd={onAdd} />;
    case "compare":
      return <Compare items={b.items} />;
    case "orders":
      return <OrderRows items={b.items} />;
    case "order":
      return <OrderTicket order={b.order} />;
    case "memory":
      return (
        <div className="jotted">
          Noted for next time: {b.key.replace(/_/g, " ")} — {b.value}
        </div>
      );
    case "sources":
      return <div className="sources">From: {b.items.map((s) => `${s.source.replace(".md", "")} › ${s.section}`).join("; ")}</div>;
    case "notice":
      return <div className="notice">{b.text}</div>;
    case "error":
      return <div className="error">{b.text}</div>;
    case "approval":
      return <Approval payload={b.payload} decided={b.decided} onDecide={onDecide} />;
  }
}
