#!/usr/bin/env bash
# СтартСтада — публичная ссылка для команды через Cloudflare Tunnel.
set -euo pipefail

if ! command -v cloudflared >/dev/null 2>&1; then
  echo "✗ cloudflared не установлен."
  echo "  macOS:   brew install cloudflared"
  echo "  Linux:   см. https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
  exit 1
fi

# Не даём ноутбуку заснуть во время демонстрации
if command -v caffeinate >/dev/null 2>&1; then
  exec caffeinate -i cloudflared tunnel --url http://localhost:5173
else
  exec cloudflared tunnel --url http://localhost:5173
fi
