"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, type ApprovalPayload, type Cart, type Me, type Order, type OrderBrief, type Product, stream, type StreamEvent } from "./api";

export type Block =
  | { kind: "text"; id: string; text: string }
  | { kind: "products"; items: Product[] }
  | { kind: "compare"; items: Product[] }
  | { kind: "orders"; items: OrderBrief[] }
  | { kind: "order"; order: Order }
  | { kind: "memory"; key: string; value: string }
  | { kind: "sources"; items: { source: string; section: string }[] }
  | { kind: "notice"; text: string }
  | { kind: "error"; text: string }
  | { kind: "approval"; payload: ApprovalPayload; decided: "approved" | "declined" | null };

export type Turn = {
  id: string;
  ask: string;
  blocks: Block[];
  route?: string;
  fastPath?: boolean;
  tools: string[];
  live: string | null; // current activity label while streaming
  streaming: boolean;
  elapsedMs?: number;
};

const newId = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);

/* The signed-in demo customer and their conversation id live in localStorage, which is an external
   store as far as React is concerned. useSyncExternalStore reads it without a setState-in-effect dance
   and without a hydration mismatch (the server snapshot is the default customer). */
const DEFAULT_USER = "u_priya";
const USER_KEY = "counter.user";
const threadKey = (uid: string) => `counter.thread.${uid}`;
const listeners = new Set<() => void>();

const session = {
  subscribe(cb: () => void) {
    listeners.add(cb);
    window.addEventListener("storage", cb);
    return () => {
      listeners.delete(cb);
      window.removeEventListener("storage", cb);
    };
  },
  snapshot(): string {
    const uid = localStorage.getItem(USER_KEY) ?? DEFAULT_USER;
    let thread = localStorage.getItem(threadKey(uid));
    if (!thread) {
      thread = newId();
      localStorage.setItem(threadKey(uid), thread);
    }
    return `${uid}|${thread}`;
  },
  serverSnapshot: () => `${DEFAULT_USER}|`,
  write(uid: string, thread?: string) {
    localStorage.setItem(USER_KEY, uid);
    if (thread) localStorage.setItem(threadKey(uid), thread);
    listeners.forEach((l) => l());
  },
};

function rebuild(messages: Awaited<ReturnType<typeof api.history>>["messages"], pending: ApprovalPayload | null) {
  const turns: Turn[] = [];
  for (const m of messages) {
    if (m.role === "user") {
      turns.push({ id: m.id, ask: m.text, blocks: [], tools: [], live: null, streaming: false });
    } else if (turns.length) {
      const t = turns[turns.length - 1];
      if (m.products?.length) t.blocks.push({ kind: "products", items: m.products });
      t.blocks.push({ kind: "text", id: m.id, text: m.text });
    }
  }
  if (pending && turns.length) turns[turns.length - 1].blocks.push({ kind: "approval", payload: pending, decided: null });
  return turns;
}

export function useCounter() {
  const [userId, threadId] = useSyncExternalStore(session.subscribe, session.snapshot, session.serverSnapshot).split("|");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [flash, setFlash] = useState<string | null>(null);
  const [freshPref, setFreshPref] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const refreshSide = useCallback(async (uid: string) => {
    const [c, m, o] = await Promise.allSettled([api.cart(uid), api.me(uid), api.orders(uid)]);
    if (c.status === "fulfilled") setCart(c.value);
    if (m.status === "fulfilled") setMe(m.value);
    if (o.status === "fulfilled") setOrders(o.value);
  }, []);

  // Whenever the customer or conversation changes, load their side panels and the saved transcript.
  useEffect(() => {
    if (!threadId) return; // server render
    let cancelled = false;
    Promise.allSettled([api.cart(userId), api.me(userId), api.orders(userId)]).then(([c, m, o]) => {
      if (cancelled) return;
      if (c.status === "fulfilled") setCart(c.value);
      if (m.status === "fulfilled") setMe(m.value);
      if (o.status === "fulfilled") setOrders(o.value);
    });
    api
      .history(userId, threadId)
      .then(({ messages, pending }) => {
        if (!cancelled) setTurns(rebuild(messages, pending));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [userId, threadId]);

  const patchTurn = (id: string, fn: (t: Turn) => Turn) =>
    setTurns((ts) => ts.map((t) => (t.id === id ? fn(t) : t)));

  const consume = useCallback(
    async (turnId: string, events: AsyncGenerator<StreamEvent>) => {
      for await (const ev of events) {
        switch (ev.event) {
          case "route":
            patchTurn(turnId, (t) => ({ ...t, route: ev.data.route, fastPath: !!ev.data.fast_path }));
            break;
          case "tool":
            patchTurn(turnId, (t) => ({ ...t, tools: [...t.tools, ev.data.name], live: ev.data.label }));
            break;
          case "token":
          case "message":
            patchTurn(turnId, (t) => {
              const blocks = [...t.blocks];
              const i = blocks.findIndex((b) => b.kind === "text" && b.id === ev.data.id);
              if (i >= 0) {
                const b = blocks[i] as Extract<Block, { kind: "text" }>;
                blocks[i] = { ...b, text: ev.event === "token" ? b.text + ev.data.text : ev.data.text };
              } else {
                blocks.push({ kind: "text", id: ev.data.id, text: ev.data.text });
              }
              return { ...t, blocks, live: null };
            });
            break;
          case "products":
            if (ev.data.items.length)
              patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "products", items: ev.data.items }] }));
            break;
          case "compare":
            patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "compare", items: ev.data.items }] }));
            break;
          case "orders":
            patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "orders", items: ev.data.items }] }));
            break;
          case "order":
            patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "order", order: ev.data.order }] }));
            break;
          case "cart":
            setCart(ev.data.cart);
            if (ev.data.highlight) {
              setFlash(ev.data.highlight);
              setTimeout(() => setFlash(null), 1800);
            }
            break;
          case "memory":
            patchTurn(turnId, (t) => ({
              ...t,
              blocks: [...t.blocks, { kind: "memory", key: ev.data.key, value: ev.data.value }],
            }));
            setFreshPref(ev.data.key);
            break;
          case "sources":
            patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "sources", items: ev.data.items }] }));
            break;
          case "notice":
            patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "notice", text: ev.data.text }] }));
            break;
          case "approval":
            patchTurn(turnId, (t) => ({
              ...t,
              blocks: [...t.blocks, { kind: "approval", payload: ev.data, decided: null }],
            }));
            break;
          case "error":
            patchTurn(turnId, (t) => ({ ...t, blocks: [...t.blocks, { kind: "error", text: ev.data.message }] }));
            break;
          case "done":
            patchTurn(turnId, (t) => ({ ...t, streaming: false, live: null, elapsedMs: ev.data.elapsed_ms }));
            break;
        }
      }
    },
    [],
  );

  const run = useCallback(
    async (turnId: string, path: "/api/chat" | "/api/chat/resume", body: object) => {
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setBusy(true);
      try {
        await consume(turnId, stream(path, userId, body, ctrl.signal));
      } catch (e) {
        if ((e as Error).name !== "AbortError") {
          patchTurn(turnId, (t) => ({
            ...t,
            blocks: [...t.blocks, { kind: "error", text: "Lost the connection to the counter. Is the backend running?" }],
          }));
        }
      } finally {
        patchTurn(turnId, (t) => ({ ...t, streaming: false, live: null }));
        setBusy(false);
        abortRef.current = null;
        refreshSide(userId);
      }
    },
    [consume, userId, refreshSide],
  );

  const send = useCallback(
    (text: string) => {
      const ask = text.trim();
      if (!ask || busy) return;
      const id = newId();
      // Any approval still open is superseded by a new message.
      setTurns((ts) => [
        ...ts.map((t) => ({
          ...t,
          blocks: t.blocks.map((b) => (b.kind === "approval" && !b.decided ? { ...b, decided: "declined" as const } : b)),
        })),
        { id, ask, blocks: [], tools: [], live: "Reading your message", streaming: true },
      ]);
      run(id, "/api/chat", { thread_id: threadId, message: ask });
    },
    [busy, run, threadId],
  );

  const decide = useCallback(
    (turnId: string, approved: boolean) => {
      patchTurn(turnId, (t) => ({
        ...t,
        streaming: true,
        live: approved ? "Confirming" : null,
        blocks: t.blocks.map((b) =>
          b.kind === "approval" && !b.decided ? { ...b, decided: approved ? "approved" : "declined" } : b,
        ),
      }));
      run(turnId, "/api/chat/resume", { thread_id: threadId, approved });
    },
    [run, threadId],
  );

  const stop = useCallback(() => abortRef.current?.abort(), []);

  const switchUser = useCallback((uid: string) => {
    abortRef.current?.abort();
    setTurns([]);
    session.write(uid);
  }, []);

  const newConversation = useCallback(() => {
    abortRef.current?.abort();
    setTurns([]);
    session.write(userId, newId());
  }, [userId]);

  const addToBag = useCallback(
    async (productId: string, size?: string): Promise<string | null> => {
      try {
        setCart(await api.addToCart(userId, productId, size));
        setFlash(productId);
        setTimeout(() => setFlash(null), 1800);
        return null;
      } catch (e) {
        return (e as Error).message;
      }
    },
    [userId],
  );

  const setQty = useCallback(
    async (productId: string, size: string, qty: number) => {
      try {
        setCart(await api.setQty(userId, productId, size, qty));
      } catch {
        /* stock limits are shown on the line; ignore */
      }
    },
    [userId],
  );

  const forget = useCallback(
    async (key: string) => {
      const prefs = await api.forget(userId, key);
      setMe((m) => (m ? { ...m, prefs } : m));
    },
    [userId],
  );

  return {
    userId, threadId, turns, cart, me, orders, flash, freshPref, busy,
    send, decide, stop, switchUser, newConversation, addToBag, setQty, forget,
  };
}
