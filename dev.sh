#!/usr/bin/env bash
# Start backend (:8000) and frontend (:3000) together. Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")"

[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example; add your ANTHROPIC_API_KEY."; }
(cd backend && uv sync -q)
[ -f backend/data/store.sqlite ] || (cd backend && uv run python -m scripts.seed)
[ -d frontend/node_modules ] || (cd frontend && npm install --silent)

trap 'kill 0' EXIT
(cd backend && uv run uvicorn app.api:app --port 8000 --reload) &
(cd frontend && npm run dev -- --port 3000) &
wait
