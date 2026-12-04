#!/usr/bin/env bash
# СтартСтада — запуск backend (:8000) и frontend (:5173) одной командой.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "→ Создаю .venv..."
  python3 -m venv .venv
  .venv/bin/pip install --quiet -r requirements.txt
fi
if [ ! -d frontend/node_modules ]; then
  echo "→ npm install..."
  (cd frontend && npm install --no-audit --no-fund)
fi

cleanup() {
  echo ""
  echo "→ Останавливаю сервисы..."
  kill $BACK_PID $FRONT_PID 2>/dev/null || true
  wait $BACK_PID $FRONT_PID 2>/dev/null || true
  exit 0
}
trap cleanup INT TERM

echo "→ Backend:  http://localhost:8000"
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 &
BACK_PID=$!

sleep 1
echo "→ Frontend: http://localhost:5173"
(cd frontend && npm run dev) &
FRONT_PID=$!

echo ""
echo "✓ Платформа запущена. Открой http://localhost:5173 (Ctrl+C — остановить)"
wait
