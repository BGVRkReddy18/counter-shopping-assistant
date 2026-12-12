"""Builds the demo store: ~250 products, three customers with order history, and policy docs.

Deterministic (fixed seed) so evals are reproducible. Run:  uv run python -m scripts.seed
"""

import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.db import connect, init_schema  # noqa: E402

rng = random.Random(7)
NOW = datetime.now().replace(minute=0, second=0, microsecond=0)  # relative, so return windows stay meaningful

COLOR_HEX = {
    "black": "#1f1f1d", "charcoal": "#3b3b38", "white": "#efece4", "off-white": "#e6e0d2",
    "navy": "#24324a", "olive": "#5b6140", "rust": "#9c4a2c", "sand": "#c9b48f",
    "forest": "#2f4a38", "slate": "#5d6873", "maroon": "#5e2430", "mustard": "#c49a2f",
    "grey": "#8a8a85", "indigo": "#34406b", "terracotta": "#b05f3c", "cream": "#ede3cc",
    "steel": "#7d868c", "red": "#a8322b", "teal": "#2d6466", "brown": "#5c4030",
}

# Each template: subcategory, brand pool, name pool, price band, sizes, colours, material,
# and feature fragments that become tags + description. Fragments are written so semantic
# search has something real to match ("flat feet" -> "stability", "arch support").
TEMPLATES = [
    # ---------------- Footwear ----------------
    dict(cat="Footwear", sub="Running shoes", brands=["Stridewell", "Northpaw", "Kestrel"],
         names=["Tempo", "Glide", "Pacer", "Cadence", "Drift", "Longrun", "Steady"],
         price=(2499, 8999), sizes=["UK 6", "UK 7", "UK 8", "UK 9", "UK 10", "UK 11"],
         colors=["black", "navy", "grey", "white", "teal", "rust"], material="engineered mesh upper, EVA midsole",
         features=[
             ("stability", "medial post and firm arch support, good for flat feet and overpronation"),
             ("max-cushion", "thick foam stack that soaks up impact on long road runs"),
             ("lightweight", "under 240 g per shoe, built for tempo days and race pace"),
             ("wide-fit", "roomy toe box available for wide feet"),
             ("breathable", "open mesh that keeps feet cool in humid weather"),
             ("daily-trainer", "a dependable everyday trainer for 5k to half-marathon mileage"),
         ]),
    dict(cat="Footwear", sub="Trail shoes", brands=["Northpaw", "Tarn"],
         names=["Ridge", "Scree", "Switchback", "Cairn"], price=(3999, 10999),
         sizes=["UK 6", "UK 7", "UK 8", "UK 9", "UK 10", "UK 11"], colors=["olive", "rust", "charcoal", "forest"],
         material="ripstop upper, rubber lugged outsole",
         features=[
             ("waterproof", "waterproof membrane for wet trails and monsoon treks"),
             ("grippy", "5 mm lugs that bite into mud and loose gravel"),
             ("rock-plate", "rock plate underfoot to protect against sharp stones"),
             ("stability", "wide base and supportive heel counter for uneven ground"),
         ]),
    dict(cat="Footwear", sub="Sneakers", brands=["Loomwell", "Common Thread", "Halden"],
         names=["Court", "Low", "Classic", "Plimsoll", "Field"], price=(1799, 5499),
         sizes=["UK 5", "UK 6", "UK 7", "UK 8", "UK 9", "UK 10"], colors=["white", "off-white", "black", "navy", "sand"],
         material="canvas or full-grain leather upper",
         features=[
             ("minimal", "clean minimal silhouette that goes with jeans or chinos"),
             ("leather", "full-grain leather that softens with wear"),
             ("vegan", "vegan materials, no animal products"),
             ("all-day", "cushioned insole for all-day walking"),
         ]),
    dict(cat="Footwear", sub="Sandals", brands=["Tarn", "Halden"], names=["Strap", "Slide", "Ferry"],
         price=(899, 2999), sizes=["UK 6", "UK 7", "UK 8", "UK 9", "UK 10"], colors=["black", "brown", "olive"],
         material="contoured footbed, rubber sole",
         features=[("contoured", "contoured footbed with arch support"),
                   ("water-friendly", "quick-drying straps, fine for the beach and rain")]),
    # ---------------- Apparel ----------------
    dict(cat="Apparel", sub="T-shirts", brands=["Loomwell", "Common Thread"],
         names=["Everyday Tee", "Heavyweight Tee", "Pocket Tee", "Pima Crew", "Henley"], price=(499, 1499),
         sizes=["S", "M", "L", "XL", "XXL"], colors=["white", "black", "olive", "navy", "rust", "cream", "grey"],
         material="100% cotton",
         features=[("heavyweight", "240 GSM cotton that holds its shape"),
                   ("organic", "GOTS-certified organic cotton"),
                   ("relaxed-fit", "relaxed fit with dropped shoulders"),
                   ("breathable", "light and breathable for hot days")]),
    dict(cat="Apparel", sub="Hoodies & sweatshirts", brands=["Loomwell", "Halden"],
         names=["Fleece Hoodie", "Loopback Crew", "Zip Hoodie"], price=(1299, 3499),
         sizes=["S", "M", "L", "XL"], colors=["grey", "black", "forest", "maroon", "navy"], material="cotton-poly fleece",
         features=[("brushed-fleece", "brushed fleece inside, warm without bulk"),
                   ("oversized", "oversized boxy fit"),
                   ("winter", "good layering piece for Bengaluru and Delhi winters")]),
    dict(cat="Apparel", sub="Jeans & chinos", brands=["Common Thread", "Halden"],
         names=["Slim Jean", "Straight Jean", "Tapered Chino", "Relaxed Chino"], price=(1499, 3999),
         sizes=["28", "30", "32", "34", "36"], colors=["indigo", "black", "sand", "olive", "navy"],
         material="cotton twill with 2% stretch",
         features=[("stretch", "a little stretch for comfort when sitting all day"),
                   ("selvedge", "selvedge denim that fades well over time"),
                   ("office-ready", "smart enough for the office")]),
    dict(cat="Apparel", sub="Rain jackets", brands=["Tarn", "Northpaw"],
         names=["Monsoon Shell", "Packable Rain Jacket", "Storm Parka"], price=(2499, 7999),
         sizes=["S", "M", "L", "XL"], colors=["olive", "navy", "mustard", "black"], material="2.5-layer nylon",
         features=[("waterproof", "fully taped seams, 10k waterproof rating"),
                   ("packable", "packs into its own pocket"),
                   ("breathable", "pit zips for ventilation on humid days")]),
    dict(cat="Apparel", sub="Kurtas", brands=["Loomwell", "Common Thread"],
         names=["Cotton Kurta", "Linen Kurta", "Short Kurta"], price=(899, 2799),
         sizes=["S", "M", "L", "XL"], colors=["white", "cream", "indigo", "maroon", "mustard"],
         material="handloom cotton or linen",
         features=[("handloom", "woven on handlooms in Telangana"),
                   ("festive", "a good pick for festivals and family functions"),
                   ("linen", "linen that gets softer with every wash", ["Linen"])]),
    # ---------------- Home & Kitchen ----------------
    dict(cat="Home & Kitchen", sub="Cookware", brands=["Kettle & Co", "Ferro"],
         names=["Cast Iron Skillet", "Tawa", "Kadai", "Saucepan", "Dutch Oven"], price=(999, 5999), sizes=[],
         colors=["black", "steel"], material="cast iron or tri-ply stainless steel",
         features=[("pre-seasoned", "pre-seasoned cast iron, ready to use", ["Skillet", "Tawa", "Kadai", "Dutch"]),
                   ("induction", "works on induction and gas"),
                   ("tri-ply", "tri-ply steel for even heating", ["Saucepan", "Kadai"]),
                   ("toxin-free", "no non-stick coating, no PFAS")]),
    dict(cat="Home & Kitchen", sub="Coffee & tea", brands=["Kettle & Co", "Mosswood"],
         names=["Pour-Over Kettle", "French Press", "Pour-Over Dripper", "Tea Infuser Mug", "Hand Grinder"],
         price=(699, 4999), sizes=[], colors=["black", "white", "steel", "cream"], material="borosilicate glass and steel",
         features=[("gooseneck", "gooseneck spout for a slow, controlled pour", ["Kettle"]),
                   ("temperature", "built-in thermometer", ["Kettle"]),
                   ("burr", "conical steel burrs for an even grind", ["Grinder"]),
                   ("gift", "a nice gift for someone getting into coffee")]),
    dict(cat="Home & Kitchen", sub="Knives & tools", brands=["Ferro"],
         names=["Chef's Knife", "Santoku", "Paring Knife", "Bread Knife"], price=(899, 6999), sizes=[],
         colors=["steel", "black"], material="high-carbon stainless steel",
         features=[("full-tang", "full-tang with a riveted wooden handle"),
                   ("sharp", "15-degree edge that ships razor sharp"),
                   ("beginner", "a forgiving first good knife")]),
    dict(cat="Home & Kitchen", sub="Bedding", brands=["Mosswood", "Loomwell"],
         names=["Percale Sheet Set", "Linen Duvet Cover", "Cotton Dohar", "Pillow Pair"], price=(1299, 5999),
         sizes=["Single", "Queen", "King"], colors=["white", "sand", "slate", "terracotta", "cream"],
         material="long-staple cotton or washed linen",
         features=[("cooling", "percale weave that sleeps cool in summer", ["Percale"]),
                   ("washed-linen", "stone-washed linen, soft from day one", ["Linen"]),
                   ("400tc", "400 thread count", ["Percale", "Pillow"])]),
    # ---------------- Electronics ----------------
    dict(cat="Electronics", sub="Headphones & earbuds", brands=["Arcadia Audio", "Quillon"],
         names=["Buds", "Buds Pro", "Over-Ear", "Studio", "Sport Buds"], price=(1499, 14999), sizes=[],
         colors=["black", "white", "navy", "sand"], material=None,
         features=[("anc", "active noise cancellation for flights and open offices", ["Pro", "Over-Ear", "Studio"]),
                   ("long-battery", "up to 40 hours of battery life"),
                   ("sweatproof", "IPX5 sweat resistant, stays put while running", ["Buds"]),
                   ("multipoint", "connects to laptop and phone at the same time"),
                   ("calls", "clear call quality with four beamforming mics")]),
    dict(cat="Electronics", sub="Chargers & power", brands=["Quillon", "Voltway"],
         names=["Power Bank 10K", "Power Bank 20K", "65W GaN Charger", "USB-C Hub", "Wireless Pad"],
         price=(799, 4999), sizes=[], colors=["black", "white", "grey"], material=None,
         features=[("fast-charge", "65 W USB-C PD fast charging", ["Charger", "Power Bank 20K"]),
                   ("travel", "flight-safe capacity, slim enough for a jeans pocket", ["Power Bank"]),
                   ("laptop", "can charge a laptop", ["Charger", "Power Bank 20K", "Hub"]),
                   ("multiport", "multiple ports so one charger covers phone, watch and laptop", ["Charger", "Hub"])]),
    dict(cat="Electronics", sub="Keyboards & mice", brands=["Quillon", "Keyfield"],
         names=["Mechanical Keyboard", "Low-Profile Keyboard", "Wireless Mouse", "Vertical Mouse"],
         price=(1199, 8999), sizes=[], colors=["black", "grey", "cream"], material=None,
         features=[("hot-swap", "hot-swappable switches", ["Keyboard"]),
                   ("wireless", "Bluetooth and 2.4 GHz wireless"),
                   ("ergonomic", "ergonomic shape that eases wrist strain", ["Mouse", "Low-Profile"]),
                   ("quiet", "quiet switches suitable for shared spaces", ["Keyboard"])]),
    dict(cat="Electronics", sub="Smartwatches", brands=["Arcadia Audio", "Voltway"],
         names=["Pulse", "Pulse Pro", "Trail GPS"], price=(2999, 17999), sizes=[],
         colors=["black", "grey", "olive"], material=None,
         features=[("gps", "built-in GPS for runs without your phone", ["Pro", "GPS"]),
                   ("battery", "two weeks of battery"),
                   ("health", "heart rate, SpO2 and sleep tracking"),
                   ("amoled", "bright AMOLED display readable in sunlight")]),
    # ---------------- Outdoor ----------------
    dict(cat="Outdoor", sub="Backpacks", brands=["Tarn", "Northpaw"],
         names=["Daypack 22L", "Commuter 28L", "Trek 45L", "Travel 40L"], price=(1499, 7999), sizes=[],
         colors=["black", "olive", "navy", "rust", "charcoal"], material="recycled nylon",
         features=[("laptop", "padded sleeve that fits a 16-inch laptop", ["Commuter", "Travel", "Daypack"]),
                   ("rain-cover", "built-in rain cover", ["Trek", "Daypack"]),
                   ("carry-on", "carry-on size for most airlines", ["Travel", "Commuter"]),
                   ("ventilated", "ventilated back panel")]),
    dict(cat="Outdoor", sub="Camping", brands=["Tarn"],
         names=["2-Person Tent", "Sleeping Bag", "Camp Stove", "Headlamp", "Trekking Poles"], price=(599, 9999),
         sizes=[], colors=["olive", "rust", "mustard"], material=None,
         features=[("lightweight", "light enough for multi-day treks"),
                   ("weatherproof", "handles Himalayan wind and rain", ["Tent", "Sleeping"]),
                   ("beginner", "easy for first-time campers")]),
    dict(cat="Outdoor", sub="Bottles", brands=["Mosswood", "Tarn"],
         names=["Insulated Bottle 750ml", "Insulated Bottle 1L", "Trail Flask"], price=(599, 1999), sizes=[],
         colors=["olive", "black", "white", "terracotta", "teal"], material="double-wall stainless steel",
         features=[("insulated", "keeps water cold for 24 hours"),
                   ("leakproof", "leakproof lid, safe in a bag")]),
]


def round_price(p: int) -> int:
    return int(round(p / 100.0) * 100 - 1)


def make_products() -> list[dict]:
    products, counter = [], {}
    for t in TEMPLATES:
        n = 18 if t["cat"] == "Footwear" and t["sub"] == "Running shoes" else rng.randint(9, 14)
        for _ in range(n):
            brand = rng.choice(t["brands"])
            base = rng.choice(t["names"])
            gen = rng.choice(["", " 2", " 3", " Lite", " Plus", " Pro", " SE"])
            gen = "" if gen.strip() and gen.strip() in base else gen
            base_full = base + gen
            # A feature may name the product types it applies to (a kettle shouldn't get "burr").
            fitting = [f[:2] for f in t["features"] if len(f) == 2 or any(w in base_full for w in f[2])]
            if not fitting:
                fitting = [f[:2] for f in t["features"] if len(f) == 2] or [t["features"][0][:2]]
            feats = rng.sample(fitting, k=min(len(fitting), rng.randint(2, 3)))
            name = f"{brand} {base_full}".replace("  ", " ")
            if any(p["name"] == name for p in products):
                name = f"{name} {rng.choice(['Edit', 'Mk II', 'Studio', 'Field'])}"
            price = round_price(rng.randint(*t["price"]))
            mrp = price if rng.random() < 0.55 else round_price(int(price * rng.uniform(1.1, 1.45)))
            colors = rng.sample(t["colors"], k=min(len(t["colors"]), rng.randint(1, 3)))
            stock = {s: rng.choice([0, 2, 5, 12, 30]) for s in t["sizes"]} if t["sizes"] else {"one": rng.choice([0, 4, 15, 40])}
            prefix = {"Footwear": "FW", "Apparel": "AP", "Home & Kitchen": "HK", "Electronics": "EL", "Outdoor": "OD"}[t["cat"]]
            counter[prefix] = counter.get(prefix, 0) + 1
            pid = f"{prefix}-{counter[prefix]:04d}"
            desc_bits = [f for _, f in feats]
            description = (
                f"{t['sub']} by {brand}. "
                + ". ".join(d[0].upper() + d[1:] for d in desc_bits) + "."
                + (f" Made from {t['material']}." if t["material"] else "")
            )
            products.append(dict(
                id=pid, name=name, brand=brand, category=t["cat"], subcategory=t["sub"],
                price=price, mrp=max(mrp, price),
                rating=round(min(5.0, max(3.1, rng.gauss(4.2, 0.35))), 1),
                review_count=int(rng.lognormvariate(4.5, 1.1)),
                colors=colors, sizes=t["sizes"], stock=stock,
                tags=[k for k, _ in feats], material=t["material"], description=description,
                tone=COLOR_HEX[colors[0]],
            ))
    return products


USERS = [
    dict(id="u_priya", name="Priya Raman", email="priya@example.com", city="Bengaluru",
         address="14, 3rd Cross, Indiranagar, Bengaluru 560038", payment_label="UPI · priya@okaxis",
         member_since="2023-04-02"),
    dict(id="u_arjun", name="Arjun Mehta", email="arjun@example.com", city="Pune",
         address="B-702, Lodha Belmondo, Gahunje, Pune 412101", payment_label="Visa ···· 4417",
         member_since="2024-11-19"),
    dict(id="u_sana", name="Sana Qureshi", email="sana@example.com", city="Hyderabad",
         address="Flat 3B, Road No. 12, Banjara Hills, Hyderabad 500034", payment_label="Cash on delivery",
         member_since="2025-08-30"),
]

PREFS = [
    ("u_priya", "shoe_size", "UK 7"), ("u_priya", "clothing_size", "M"),
    ("u_priya", "style", "prefers muted colours, dislikes loud logos"),
    ("u_arjun", "shoe_size", "UK 9"), ("u_arjun", "budget", "usually under ₹5,000 for shoes"),
    ("u_arjun", "activity", "runs 25 km a week, training for a half marathon"),
]

COURIERS = ["Delhivery", "Blue Dart", "Ekart", "XpressBees"]


def make_orders(products: list[dict]) -> tuple[list, list, list]:
    """Each customer gets orders in different states so every support flow has something to act on."""
    plan = {
        "u_priya": [("delivered", 6), ("shipped", 2), ("delivered", 48)],
        "u_arjun": [("out_for_delivery", 3), ("delivered", 11), ("placed", 0), ("cancelled", 20)],
        "u_sana": [("packed", 1), ("delivered", 4)],
    }
    by_id = {p["id"]: p for p in products}
    orders, items, events = [], [], []
    seq = 41020
    for user in USERS:
        for status, days_ago in plan[user["id"]]:
            seq += rng.randint(3, 40)
            oid = f"CG-{seq}"
            created = NOW - timedelta(days=days_ago + rng.randint(2, 4), hours=rng.randint(0, 10))
            chosen = rng.sample(list(by_id.values()), k=rng.randint(1, 3))
            subtotal = 0
            for p in chosen:
                qty = 1 if p["category"] != "Apparel" else rng.choice([1, 1, 2])
                size = rng.choice(p["sizes"]) if p["sizes"] else ""
                items.append(dict(order_id=oid, product_id=p["id"], name=p["name"], size=size,
                                  color=p["colors"][0], qty=qty, unit_price=p["price"]))
                subtotal += qty * p["price"]
            shipping = 0 if subtotal >= 999 else 79
            courier = rng.choice(COURIERS)
            delivered = None
            timeline = [("placed", created, "Order confirmed")]
            flow = ["packed", "shipped", "out_for_delivery", "delivered"]
            if status in flow:
                for i, s in enumerate(flow[: flow.index(status) + 1]):
                    ts = created + timedelta(hours=10 + i * 22)
                    note = {"packed": "Packed at Hosur warehouse", "shipped": f"Handed to {courier}",
                            "out_for_delivery": f"Out for delivery in {user['city']}", "delivered": "Delivered"}[s]
                    timeline.append((s, ts, note))
                if status == "delivered":
                    delivered = NOW - timedelta(days=days_ago)
                    timeline[-1] = ("delivered", delivered, "Delivered, handed to resident")
            if status == "cancelled":
                timeline.append(("cancelled", created + timedelta(hours=3), "Cancelled by customer"))
            eta = None if status in ("delivered", "cancelled") else (NOW + timedelta(days={"placed": 5, "packed": 4, "shipped": 2, "out_for_delivery": 0}[status])).date().isoformat()
            orders.append(dict(
                id=oid, user_id=user["id"], status=status, created_at=created.isoformat(timespec="minutes"),
                eta=eta, delivered_at=delivered.isoformat(timespec="minutes") if delivered else None,
                subtotal=subtotal, shipping=shipping, total=subtotal + shipping, address=user["address"],
                payment_label=user["payment_label"],
                courier=courier if status not in ("placed", "cancelled") else None,
                tracking_no=f"{courier[:2].upper()}{rng.randint(10**9, 10**10 - 1)}" if status not in ("placed", "cancelled", "packed") else None,
            ))
            events += [dict(order_id=oid, ts=ts.isoformat(timespec="minutes"), status=s, note=n) for s, ts, n in timeline]
    return orders, items, events


def main() -> None:
    for p in (settings.db_path, settings.checkpoint_path):
        for suffix in ("", "-wal", "-shm"):
            Path(str(p) + suffix).unlink(missing_ok=True)
    init_schema()
    products = make_products()
    orders, items, events = make_orders(products)
    with connect() as conn:
        conn.executemany(
            "INSERT INTO products VALUES (:id,:name,:brand,:category,:subcategory,:price,:mrp,:rating,:review_count,"
            ":colors,:sizes,:stock,:tags,:material,:description,:tone)",
            [{**p, **{k: json.dumps(p[k]) for k in ("colors", "sizes", "stock", "tags")}} for p in products],
        )
        conn.executemany("INSERT INTO users VALUES (:id,:name,:email,:city,:address,:payment_label,:member_since)", USERS)
        conn.executemany("INSERT INTO user_prefs VALUES (?,?,?,?)", [(*p, NOW.isoformat()) for p in PREFS])
        conn.executemany(
            "INSERT INTO orders VALUES (:id,:user_id,:status,:created_at,:eta,:delivered_at,:subtotal,:shipping,:total,"
            ":address,:payment_label,:courier,:tracking_no)", orders)
        conn.executemany("INSERT INTO order_items VALUES (:order_id,:product_id,:name,:size,:color,:qty,:unit_price)", items)
        conn.executemany("INSERT INTO order_events VALUES (:order_id,:ts,:status,:note)", events)
    # Drop any cached embeddings so they get rebuilt for the new catalog.
    for f in settings.db_path.parent.glob("*.npy"):
        f.unlink()
    print(f"Seeded {len(products)} products, {len(USERS)} users, {len(orders)} orders -> {settings.db_path}")


if __name__ == "__main__":
    main()
