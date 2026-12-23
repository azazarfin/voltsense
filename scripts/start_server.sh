#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-8085}"

if [ ! -d "$ROOT_DIR/frontend/dist" ]; then
  echo "Building React + Vite PWA..."
  (cd "$ROOT_DIR/frontend" && npm run build)
fi

LOCAL_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo "============================================================"
echo " VoltSense Server (FastAPI ML Worker + Auth Gate + PWA)"
echo " Desktop: http://localhost:${PORT}"
if [ -n "$LOCAL_IP" ]; then
  echo " Android (same Wi-Fi/Hotspot): http://${LOCAL_IP}:${PORT}"
fi
echo "============================================================"

cd "$ROOT_DIR/backend"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
exec uv run uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
