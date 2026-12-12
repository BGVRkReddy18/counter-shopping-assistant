# Counter

A shopping assistant for a fictional Indian store, **Common Goods**, built as a multi-agent graph with LangGraph.
Customers talk to it the way they'd talk to someone behind a shop counter. It searches the catalogue, fills the
bag, checks out, tracks orders, books returns, and answers policy questions. Anything that moves money waits
for the customer to sign off.

**Live demo: [counter-shopping-assistant.vercel.app](https://counter-shopping-assistant.vercel.app)**
Pick a customer from the header and start talking. It runs on free tiers, so if nobody has used it for a while
the first reply can take up to a minute while the backend wakes up.

```
 you   Running shoes for flat feet, under ₹5,000

       → Searching the catalogue…
       [product cards, filtered to stability shoes in the customer's saved size]

       A short recommendation naming one or two picks and why they fit.
       shop floor / search_products / 3.4s                    (illustrative)
```

## What's interesting about it

| | |
|---|---|
| **Supervisor + specialists** | A router sends each turn to one of four specialists (shop floor, orders desk, help desk, front counter). Each sees only its own 1–8 tools, which keeps tool choice accurate and prompts small. |
| **Fast-path routing** | Unambiguous messages ("where is my order", "CG-41072", "return policy") are routed by rules and skip the router LLM call entirely. Anything that might refer back ("add the second one") still goes to the model. |
| **Human-in-the-loop, two-phase** | Checkout, cancellation and returns are *staged* by a tool and executed by a deterministic node after `interrupt()`. The model can't place an order; it can only ask for one. Pending approvals survive a page reload because they live in the checkpoint. |
| **Hybrid retrieval** | BM25 + dense embeddings (bge-small, local ONNX) fused with reciprocal rank fusion. Hard constraints (price, size *in stock*, colour, rating) are filtered **before** ranking, so the model never sees items it would have to exclude. |
| **Long-term memory** | Durable facts ("shoe size UK 9", "training for a half marathon") are saved by a tool, shown in the sidebar, used in later conversations, and can be forgotten by the customer. |
| **Context management** | Earlier turns are compacted to plain text; tool calls and results are only kept for the current turn. Long conversations stay cheap and the tool loop is append-only. |
| **Guardrails before the model** | Card numbers (Luhn-checked), CVVs and OTPs are redacted *before* the message is checkpointed. Common prompt-injection phrasing is refused without an LLM call. |
| **Streaming UI events** | Tools push structured events (product cards, cart, order timeline) over SSE next to the token stream, so the UI renders real components rather than parsing model text. |
| **Business rules in one place** | Stock, return windows, cancellability and order ownership live in `store.py`, used by both the REST API and the agent. Tests cover them without any LLM. |

## Architecture

```mermaid
graph TD
    START([start]) --> guard
    guard -->|blocked| END([end])
    guard --> router
    router --> shopping & orders & policy & general
    shopping & orders & policy --> tools
    tools --> shopping & orders & policy
    shopping & orders --> approval
    approval -->|"interrupt(): customer confirms"| END
    shopping & orders & policy & general --> END
```

```
backend/
  app/
    agent/
      graph.py        the state machine: nodes, routing, approval interrupt, context compaction
      tools.py        13 tools; return values go to the model, emit() goes to the UI
      prompts.py      all prompts in one file
      guardrails.py   redaction + injection checks
    retrieval.py      hybrid BM25 + embedding search with pre-filtering
    store.py          domain rules (cart, stock, orders, returns, memory)
    api.py            FastAPI: REST + SSE streaming, checkpointed threads
  scripts/seed.py     deterministic catalogue: 234 products, 3 customers, 9 orders
  data/policies/      the store's help pages (RAG source)
  tests/              store rules, guardrails, routing, and graph tests with a scripted model
frontend/             Next.js 16, hand-written CSS, no UI kit
```

## Running it

You need Python ≥3.11 (via [uv](https://docs.astral.sh/uv/)), Node ≥20, and either an Anthropic API key or
[Ollama](https://ollama.com).

```bash
cp .env.example .env          # add ANTHROPIC_API_KEY, or set LLM_PROVIDER=ollama
./dev.sh                      # seeds the store on first run, then starts both servers
```

Open http://localhost:3000. Switch customers from the header: each has a different order history to test
returns, cancellations and tracking against.

| Customer | Good for trying |
|---|---|
| Priya (Bengaluru) | a shipped order (can't cancel), a recent delivery (returnable), one outside the 15-day window |
| Arjun (Pune) | an order out for delivery, a cancellable order, saved budget and running habits |
| Sana (Hyderabad) | cash on delivery, a packed order you can still cancel |

```bash
cd backend && uv run pytest        # 24 tests, no API calls
uv run python -m scripts.seed      # reset the store to its initial state
```

### Deploying (free)

- **Backend → Render.** New → Blueprint → pick this repo; `render.yaml` sets up a free Docker service. Fill in
  `GROQ_API_KEY` (free key from console.groq.com) and `CORS_ORIGINS` (your Vercel URL, e.g. `https://<your-app>.vercel.app`; comma-separate several).
  The demo store seeds itself on first start. Free instances sleep when idle, so the first request takes ~1 min.
- **Frontend → Vercel.** Import the repo, set Root Directory to `frontend`, and set `NEXT_PUBLIC_API_URL` to the
  Render URL.

### Models

The default is `claude-opus-5-5`: the router runs at `low` effort, the specialists at `medium`. Server-side
refusal fallbacks are on, so a classifier false positive retries on another model instead of erroring.
Set `LLM_PROVIDER=groq` for a free hosted model (`openai/gpt-oss-120b` via Groq), which is what the free deploy uses.
Set `LLM_PROVIDER=ollama` to run free and locally on `llama3.2`. It works end to end, but small local models
route and ground noticeably worse, which is a useful thing to see.

## Design notes for the frontend

The UI deliberately avoids the default "AI chat" look. It's styled as a shop counter: a transcript rather
than chat bubbles, a till receipt for the bag (dotted leaders, torn edge), and the approval step as a slip that
appears inline in the conversation. Type is Newsreader for voice, IBM Plex Sans for reading and Plex Mono for
anything you'd find printed on a receipt. One accent colour. Product "photos" are colour swatches in the
product's first colourway, set like a label on a box.

## Roadmap

- [x] Store, catalogue and policies
- [x] LangGraph supervisor, specialists, approval interrupt, memory
- [x] Hybrid retrieval
- [x] Streaming API and frontend
- [ ] Evaluation suite: routing accuracy, retrieval recall@k, task success, latency and cost per turn
- [ ] LangSmith tracing
- [x] Hosted demo (Vercel + Render + Groq, all free tiers)
- [ ] Docker Compose + Postgres checkpointer, CI
