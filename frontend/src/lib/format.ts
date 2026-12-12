const inr = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export const rupees = (n: number) => `₹${inr.format(n)}`;

export function shortDate(iso: string | null | undefined) {
  if (!iso) return "";
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function weekday(iso: string | null | undefined) {
  if (!iso) return "";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
}

/** Pick ink or paper text for a product's tone swatch. */
export function onTone(hex: string) {
  const n = parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  const lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return lum > 0.6 ? "#1c1b18" : "#f6f2e9";
}

export const STATUS_LABEL: Record<string, string> = {
  placed: "Placed",
  packed: "Packed",
  shipped: "On its way",
  out_for_delivery: "Out for delivery",
  delivered: "Delivered",
  cancelled: "Cancelled",
  return_requested: "Return booked",
  returned: "Returned",
};

export const DESK: Record<string, string> = {
  shopping: "shop floor",
  orders: "orders desk",
  policy: "help desk",
  general: "front counter",
};

/** Model name without the brand, for the big type on a swatch: "Northpaw Glide SE" -> "Glide SE". */
export function modelName(name: string, brand: string) {
  return name.startsWith(brand) ? name.slice(brand.length).trim() : name;
}
