# AGENTS.md — StartStada (Prototype_CV)

## Правило начала сессии (ОБЯЗАТЕЛЬНО)

В начале каждой новой сессии:

1. Прочитать `~/Documents/Obsidian-Projects/StartStada/00-ARCHITECTURE.md` и `01-KANBAN.md`.
2. Взять первую незавершённую фазу из `01-KANBAN.md`.
3. После завершения фазы обновить статусы в `01-KANBAN.md`, добавить запись в `02-DEVLOG.md`, при необходимости — решения в `03-DECISIONS.md`.

## Ключевые пути

- ТЗ: `StartStada_TZ.pdf` (рендер страниц: `.docs/tz-pages/`)
- Obsidian vault: `~/Documents/Obsidian-Projects/StartStada/`
- Python: только `.venv` в корне проекта (никогда не системный Python)
- Запуск: `./start-platform.sh` (backend :8000, frontend :5173)
- Структура кода: `src/backend` (FastAPI), `src/ml_pipeline` (воркеры), `src/cv_worker` (train/eval),
  `frontend/` (React), `infra/` (Docker). Бэкенд запускается как `uvicorn --app-dir src backend.app.main:app`.

## Ограничения

- MP4 только H.264 (`libx264`, `yuv420p`) — для Chrome.
- Анализ видео — в отдельном фоновом подпроцессе, не блокировать event loop.
- Не коммитить без явной просьбы пользователя.
