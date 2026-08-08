#!/usr/bin/env bash
# Start all backend services locally (requires Mongo + Redis already running).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example"
fi

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
# shellcheck disable=SC1091
set -a; source .env; set +a

mkdir -p "$ROOT/.run"

start_one() {
  local name="$1"
  local dir="$2"
  local port="$3"
  echo "Starting $name on :$port"
  (
    cd "$ROOT/$dir"
    PORT="$port" python app.py >"$ROOT/.run/$name.log" 2>&1 &
    echo $! >"$ROOT/.run/$name.pid"
  )
}

start_one ingest-gateway services/ingest-gateway 8001
start_one asr services/asr-service 8002
start_one deck-ingest services/deck-ingest-service 8003
start_one analysis services/analysis-service 8004
start_one report services/report-service 8005

echo "Services started. Logs in .run/*.log  PIDs in .run/*.pid"
echo "Health: curl http://localhost:8001/health"
