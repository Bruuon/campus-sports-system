#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
PORT="${PORT:-8000}"
echo "Starting Campus Sports Tournament Management System on http://127.0.0.1:${PORT}"
exec python3 -m uvicorn backend.main:app --host 127.0.0.1 --port "${PORT}"
