"use client";

import { useState } from "react";
import type { Product } from "@/lib/api";
import { modelName, onTone, rupees } from "@/lib/format";

type Props = {
  product: Product;
  onAdd: (productId: string, size?: string) => Promise<string | null>;
};

export function ProductCard({ product: p, onAdd }: Props) {
  const [size, setSize] = useState<string | undefined>();
  const [state, setState] = useState<{ busy: boolean; msg: string | null; bad: boolean }>({
    busy: false,
    msg: null,
    bad: false,
  });
  const needsSize = p.sizes.length > 0;
  const off = p.mrp > p.price ? Math.round((1 - p.price / p.mrp) * 100) : 0;
  const ink = onTone(p.tone);

  async function add() {
    if (needsSize && !size) {
      setState({ busy: false, msg: "Pick a size", bad: true });
      return;
    }
    setState({ busy: true, msg: null, bad: false });
    const err = await onAdd(p.id, size);
    setState({ busy: false, msg: err ?? "In your bag", bad: !!err });
  }

  return (
    <article className="item">
      <div className="swatch" style={{ background: p.tone, color: ink }}>
        <div className="top">
          <span>{p.brand}</span>
          <span>{p.id}</span>
        </div>
        <div className="model">{modelName(p.name, p.brand)}</div>
        <div className="bottom">
          <span>{p.subcategory}</span>
          <span>{p.colors.join(" · ")}</span>
        </div>
        {!p.in_stock && <span className="stamp">sold out</span>}
      </div>
      <div className="body">
        <div className="name">{p.name}</div>
        <div className="price">
          {rupees(p.price)}
          {off > 0 && (
            <>
              <s>{rupees(p.mrp)}</s>
              <span className="off">−{off}%</span>
            </>
          )}
        </div>
        <div className="facts">
          {p.rating.toFixed(1)} of 5 · {p.review_count} reviews
          {p.tags.length > 0 && <> · {p.tags.slice(0, 2).join(", ")}</>}
        </div>
        {needsSize && (
          <div className="sizes" role="group" aria-label={`Sizes for ${p.name}`}>
            {p.sizes.map((s) => {
              const available = p.sizes_in_stock.includes(s);
              return (
                <button
                  key={s}
                  disabled={!available}
                  aria-pressed={size === s}
                  onClick={() => {
                    setSize(s);
                    setState((st) => ({ ...st, msg: null }));
                  }}
                  title={available ? undefined : "Out of stock"}
                >
                  {s.replace(/^UK /, "")}
                </button>
              );
            })}
          </div>
        )}
        <div className="add">
          <button className="bagbtn" onClick={add} disabled={!p.in_stock || state.busy}>
            {state.busy ? "Adding…" : "Add to bag"}
          </button>
          {state.msg && <span className={`say${state.bad ? " bad" : ""}`}>{state.msg}</span>}
        </div>
      </div>
    </article>
  );
}

export function Shelf({ items, onAdd }: { items: Product[]; onAdd: Props["onAdd"] }) {
  if (!items.length) return null;
  return (
    <div className="shelf">
      {items.map((p) => (
        <ProductCard key={p.id} product={p} onAdd={onAdd} />
      ))}
    </div>
  );
}
