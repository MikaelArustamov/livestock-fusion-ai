#!/usr/bin/env bash
# СтартСтада — запуск всей платформы одной командой:
#   Redis (если установлен) → FastAPI (:8000) → ML-воркеры (anomaly, rag, dispatcher) → Vite (:5173)
set -euo pipefail
cd "$(dirname "$0")"

# --- зависимости ---
if [ -d .venv/bin/uv ] || command -v uv >/dev/null 2>&1; then
  UV="uv"
  command -v uv >/dev/null 2>&1 || UV=".venv/bin/uv"
  $UV sync --inexact --group ml >/dev/null 2>&1 || true
elif [ ! -d .venv ]; then
  echo "→ uv не найден, создаю .venv через pip..."
  python3 -m venv .venv
  .venv/bin/pip install --quiet -e .
fi
if [ ! -d frontend/node_modules ]; then
  echo "→ npm install..."
  (cd frontend && npm install --no-audit --no-fund)
fi

# --- Redis (если установлен; без него шина уйдёт в SQLite fallback) ---
# --- Ollama: локальная LLM для ИИ-ветеринара (онлайн-режим без внешних API) ---
if command -v ollama >/dev/null 2>&1; then
  if ! curl -s --max-time 2 http://localhost:11434/api/tags >/dev/null 2>&1; then
    echo "→ Запускаю Ollama (локальная LLM)..."
    nohup ollama serve >/tmp/ollama-serve.log 2>&1 &
    sleep 3
  fi
  # прогрев модели, чтобы первый ответ агента был быстрым
  MODEL=$(grep '^LLM_MODEL=' .env 2>/dev/null | cut -d= -f2 || true)
  if [ -n "$MODEL" ]; then
    curl -s --max-time 60 http://localhost:11434/api/generate \
      -d "{\"model\":\"$MODEL\",\"prompt\":\"ok\",\"stream\":false,\"options\":{\"num_predict\":1}}" >/dev/null 2>&1 || true
  fi
fi

if [ -x /opt/homebrew/opt/redis/bin/redis-cli ]; then
  REDIS_CLI=/opt/homebrew/opt/redis/bin/redis-cli
elif command -v redis-cli >/dev/null 2>&1; then
  REDIS_CLI=redis-cli
else
  REDIS_CLI=""
fi
if [ -n "$REDIS_CLI" ]; then
  if ! $REDIS_CLI ping >/dev/null 2>&1; then
    echo "→ Запускаю Redis..."
    if [ -x /opt/homebrew/opt/redis/bin/redis-server ]; then
      /opt/homebrew/opt/redis/bin/redis-server --daemonize yes --port 6379
    else
      redis-server --daemonize yes --port 6379
    fi
    sleep 1
  fi
  echo "→ Redis: $($REDIS_CLI ping)"
else
  echo "⚠ Redis не установлен — шина событий в режиме SQLite (установите: brew install redis)"
fi

PIDS=()
cleanup() {
  echo ""
  echo "→ Останавливаю сервисы..."
  for pid in "${PIDS[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  exit 0
}
trap cleanup INT TERM

echo "→ Backend:  http://localhost:8000"
.venv/bin/uvicorn --app-dir src backend.app.main:app --host 127.0.0.1 --port 8000 &
PIDS+=($!)
sleep 2

echo "→ ML-воркеры (anomaly / rag / dispatcher)"
export PYTHONPATH="$PWD/src"
.venv/bin/python src/ml_pipeline/anomaly_worker.py &
PIDS+=($!)
sleep 1
.venv/bin/python src/ml_pipeline/rag_worker.py &
PIDS+=($!)
sleep 1
.venv/bin/python src/ml_pipeline/alert_dispatcher.py &
PIDS+=($!)

sleep 1
echo "→ Frontend: http://localhost:5173"
(cd frontend && npm run dev) &
PIDS+=($!)

echo ""
echo "✓ Платформа запущена: http://localhost:5173 (Ctrl+C — остановить всё)"
wait
