#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -d "$ROOT/.run" ]]; then
  for f in "$ROOT/.run"/*.pid; do
    [[ -f "$f" ]] || continue
    pid=$(cat "$f")
    if kill -0 "$pid" 2>/dev/null; then
      echo "Stopping $(basename "$f" .pid) ($pid)"
      kill "$pid" || true
    fi
    rm -f "$f"
  done
fi
echo "Done."
