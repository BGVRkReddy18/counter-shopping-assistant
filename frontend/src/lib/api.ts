export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Product = {
  id: string;
  name: string;
  brand: string;
  category: string;
  subcategory: string;
  price: number;
  mrp: number;
  rating: number;
  review_count: number;
  colors: string[];
  sizes: string[];
  sizes_in_stock: string[];
  in_stock: boolean;
  tags: string[];
  tone: string;
  description: string;
};

export type CartLine = {
  product_id: string;
  name: string;
  brand: string;
  size: string;
  color: string;
  qty: number;
  unit_price: number;
  mrp: number;
  line_total: number;
  tone: string;
  available: number;
  issue: string | null;
};

export type Cart = {
  lines: CartLine[];
  item_count: number;
  subtotal: number;
  savings: number;
  shipping: number;
  total: number;
};

export type OrderItem = { product_id: string; name: string; size: string; color: string; qty: number; unit_price: number };
export type Order = {
  id: string;
  status: string;
  created_at: string;
  eta: string | null;
  delivered_at: string | null;
  total: number;
  courier: string | null;
  tracking_no: string | null;
  payment_label: string;
  items: OrderItem[];
  events: { ts: string; status: string; note: string }[];
  return: { id: string; status: string; refund_amount: number } | null;
};
export type OrderBrief = { id: string; status: string; placed: string; eta: string | null; total: number; items: string[] };

export type Me = {
  id: string;
  name: string;
  city: string;
  address: string;
  payment_label: string;
  prefs: Record<string, string>;
};

export type ApprovalPayload = {
  action: "place_order" | "cancel_order" | "request_return";
  title: string;
  confirm_label: string;
  lines?: CartLine[];
  items?: OrderItem[];
  subtotal?: number;
  shipping?: number;
  savings?: number;
  total?: number;
  refund?: number;
  address?: string;
  payment?: string;
  eta?: string;
  reason?: string;
  order_id?: string;
  days_left?: number;
  not_returnable?: string[];
};

export type StreamEvent =
  | { event: "route"; data: { route: string; fast_path?: boolean } }
  | { event: "tool"; data: { name: string; label: string } }
  | { event: "token"; data: { id: string; text: string } }
  | { event: "message"; data: { id: string; text: string; node: string } }
  | { event: "products"; data: { query: string | null; items: Product[] } }
  | { event: "compare"; data: { items: Product[] } }
  | { event: "cart"; data: { cart: Cart; highlight?: string } }
  | { event: "orders"; data: { items: OrderBrief[] } }
  | { event: "order"; data: { order: Order } }
  | { event: "memory"; data: { key: string; value: string } }
  | { event: "sources"; data: { items: { source: string; section: string }[] } }
  | { event: "notice"; data: { text: string } }
  | { event: "guardrail"; data: { reason: string } }
  | { event: "approval"; data: ApprovalPayload }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: { elapsed_ms: number } };

function headers(userId: string, json = false): HeadersInit {
  return { "X-User-Id": userId, ...(json ? { "Content-Type": "application/json" } : {}) };
}

async function asJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  health: () => fetch(`${API}/api/health`).then((r) => asJson<{ ok: boolean; provider: string }>(r)),
  users: () => fetch(`${API}/api/users`).then((r) => asJson<{ id: string; name: string; city: string }[]>(r)),
  me: (uid: string) => fetch(`${API}/api/me`, { headers: headers(uid) }).then((r) => asJson<Me>(r)),
  forget: (uid: string, key: string) =>
    fetch(`${API}/api/me/prefs/${encodeURIComponent(key)}`, { method: "DELETE", headers: headers(uid) }).then((r) =>
      asJson<Record<string, string>>(r),
    ),
  cart: (uid: string) => fetch(`${API}/api/cart`, { headers: headers(uid) }).then((r) => asJson<Cart>(r)),
  addToCart: (uid: string, product_id: string, size?: string) =>
    fetch(`${API}/api/cart`, {
      method: "POST",
      headers: headers(uid, true),
      body: JSON.stringify({ product_id, size, qty: 1 }),
    }).then((r) => asJson<Cart>(r)),
  setQty: (uid: string, product_id: string, size: string, qty: number) =>
    fetch(`${API}/api/cart`, {
      method: "PATCH",
      headers: headers(uid, true),
      body: JSON.stringify({ product_id, size, qty }),
    }).then((r) => asJson<Cart>(r)),
  orders: (uid: string) => fetch(`${API}/api/orders`, { headers: headers(uid) }).then((r) => asJson<Order[]>(r)),
  history: (uid: string, thread: string) =>
    fetch(`${API}/api/chat/${thread}`, { headers: headers(uid) }).then((r) =>
      asJson<{
        messages: { role: "user" | "assistant"; id: string; text: string; products?: Product[] }[];
        pending: ApprovalPayload | null;
      }>(r),
    ),
};

/** POSTs and yields parsed SSE events. EventSource can't POST, so we read the body stream ourselves. */
export async function* stream(
  path: "/api/chat" | "/api/chat/resume",
  userId: string,
  body: object,
  signal: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const res = await fetch(`${API}${path}`, {
    method: "POST",
    headers: headers(userId, true),
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    const detail = await res.json().catch(() => ({}));
    yield { event: "error", data: { message: detail.detail ?? `The counter didn't answer (${res.status}).` } };
    yield { event: "done", data: { elapsed_ms: 0 } };
    return;
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    // sse-starlette separates events with \r\n\r\n
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      let event = "message";
      const data: string[] = [];
      for (const line of part.split(/\r?\n/)) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
      }
      if (!data.length) continue;
      try {
        yield { event, data: JSON.parse(data.join("\n")) } as StreamEvent;
      } catch {
        /* keep-alive or malformed chunk */
      }
    }
  }
}
