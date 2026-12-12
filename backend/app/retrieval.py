"""Hybrid retrieval: BM25 for exact terms ("UK 9", "gooseneck", brand names) + dense embeddings
for intent ("something for flat feet"), merged with reciprocal rank fusion. Structured filters
(price, size, colour, rating) are applied *before* ranking so the model never sees items that
violate a hard constraint.

Embeddings are optional: if fastembed can't load (offline, no model download), we fall back to
BM25-only and say so in the logs rather than failing."""

import hashlib
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from app import store
from app.config import settings

log = logging.getLogger(__name__)
TOKEN = re.compile(r"[a-z0-9]+")
STOP = {"a", "an", "the", "for", "and", "or", "with", "to", "of", "in", "on", "my", "me", "i", "some", "something",
        "want", "need", "looking", "show", "find", "get", "good", "best", "under", "below", "above", "is", "that", "it"}
RRF_K = 60


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP]


@lru_cache(maxsize=1)
def _embedder():
    if not settings.use_embeddings:
        return None
    try:
        from fastembed import TextEmbedding
        return TextEmbedding(settings.embedding_model)
    except Exception as e:  # pragma: no cover - depends on network / platform
        log.warning("Embeddings disabled, falling back to BM25 only: %s", e)
        return None


def _embed(texts: list[str]) -> np.ndarray | None:
    model = _embedder()
    if model is None:
        return None
    vecs = np.array(list(model.embed(texts)), dtype=np.float32)
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


def _cached_embeddings(name: str, texts: list[str]) -> np.ndarray | None:
    digest = hashlib.sha1(("\n".join(texts) + settings.embedding_model).encode()).hexdigest()[:12]
    path: Path = settings.db_path.parent / f"emb-{name}-{digest}.npy"
    if path.exists():
        return np.load(path)
    vecs = _embed(texts)
    if vecs is not None:
        np.save(path, vecs)
    return vecs


def _rrf(*rankings: list[int]) -> dict[int, float]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            scores[idx] = scores.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)
    return scores


@dataclass
class Filters:
    category: str | None = None
    subcategory: str | None = None
    brand: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    size: str | None = None
    color: str | None = None
    min_rating: float | None = None
    in_stock_only: bool = True

    def accepts(self, p: dict) -> bool:
        norm = lambda s: s.lower().replace(" ", "")  # noqa: E731
        if self.category and norm(self.category) not in norm(p["category"]):
            return False
        if self.subcategory and norm(self.subcategory).rstrip("s") not in norm(p["subcategory"]):
            return False
        if self.brand and norm(self.brand) not in norm(p["brand"]):
            return False
        if self.min_price is not None and p["price"] < self.min_price:
            return False
        if self.max_price is not None and p["price"] > self.max_price:
            return False
        if self.min_rating is not None and p["rating"] < self.min_rating:
            return False
        if self.color and not any(norm(self.color) in norm(c) for c in p["colors"]):
            return False
        if self.size:
            match = next((s for s in p["sizes"] if norm(s) == norm(self.size)), None)
            if match is None or (self.in_stock_only and p["stock"].get(match, 0) == 0):
                return False
        elif self.in_stock_only and not store.in_stock(p):
            return False
        return True


class ProductIndex:
    def __init__(self) -> None:
        self.products = store.all_products()
        docs = [self._doc(p) for p in self.products]
        self.bm25 = BM25Okapi([tokenize(d) for d in docs])
        self.vectors = _cached_embeddings("products", docs)

    @staticmethod
    def _doc(p: dict) -> str:
        return (f"{p['name']}. {p['brand']}. {p['category']} / {p['subcategory']}. "
                f"{' '.join(p['tags'])}. {p['description']} Colours: {', '.join(p['colors'])}.")

    def search(self, query: str, filters: Filters, k: int = 6) -> list[dict]:
        allowed = [i for i, p in enumerate(self.products) if filters.accepts(p)]
        if not allowed:
            return []
        if not query.strip():
            allowed.sort(key=lambda i: (-self.products[i]["rating"], -self.products[i]["review_count"]))
            return [self.products[i] for i in allowed[:k]]
        allowed_set = set(allowed)
        bm = self.bm25.get_scores(tokenize(query))
        bm_rank = [i for i in np.argsort(-bm) if i in allowed_set and bm[i] > 0]
        rankings = [bm_rank]
        if self.vectors is not None:
            q = _embed([query])[0]
            sims = self.vectors @ q
            rankings.append([i for i in np.argsort(-sims) if i in allowed_set])
        fused = _rrf(*rankings)
        # Small prior for well-reviewed products so ties don't go to 3-star items.
        for i in fused:
            fused[i] += 0.002 * (self.products[i]["rating"] - 4.0)
        ranked = sorted(fused, key=fused.get, reverse=True)[:k]
        return [self.products[i] for i in ranked]

    def refresh(self) -> None:
        """Stock changes after orders; re-read products without re-embedding (docs are unchanged)."""
        fresh = {p["id"]: p for p in store.all_products()}
        self.products = [fresh.get(p["id"], p) for p in self.products]


class PolicyIndex:
    def __init__(self, directory: Path) -> None:
        self.chunks: list[dict] = []
        for path in sorted(directory.glob("*.md")):
            title, section, buf = path.stem, None, []
            for line in path.read_text().splitlines() + ["## __end__"]:
                if line.startswith("# "):
                    title = line[2:].strip()
                elif line.startswith("## "):
                    if section and buf:
                        self.chunks.append({"source": path.name, "title": title, "section": section,
                                            "text": " ".join(buf).strip()})
                    section, buf = line[3:].strip(), []
                elif line.strip():
                    buf.append(line.strip())
        docs = [f"{c['title']} — {c['section']}. {c['text']}" for c in self.chunks]
        self.bm25 = BM25Okapi([tokenize(d) for d in docs])
        self.vectors = _cached_embeddings("policies", docs)

    def search(self, query: str, k: int = 3) -> list[dict]:
        bm = self.bm25.get_scores(tokenize(query))
        rankings = [[i for i in np.argsort(-bm) if bm[i] > 0]]
        if self.vectors is not None:
            rankings.append(list(np.argsort(-(self.vectors @ _embed([query])[0]))))
        fused = _rrf(*rankings)
        return [self.chunks[i] for i in sorted(fused, key=fused.get, reverse=True)[:k]]


@lru_cache(maxsize=1)
def product_index() -> ProductIndex:
    return ProductIndex()


@lru_cache(maxsize=1)
def policy_index() -> PolicyIndex:
    return PolicyIndex(settings.policies_dir)
