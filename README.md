# СтартСтада — веб-платформа компьютерного зрения для фермы

MVP кейс-чемпионата: загрузка видео с коровами → анализ YOLOv8n + ByteTrack → рамки и события в плеере, обзор фермы, карточки животных с показаниями датчиков.

## Быстрый старт (macOS / Linux)

```bash
./start-platform.sh
```

Скрипт сам создаст `.venv`, поставит зависимости, поднимет:
- **Frontend + API через прокси:** http://localhost:5173
- Backend API: http://localhost:8000 (Swagger: `/docs`)

Ручной запуск:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn backend.app.main:app --port 8000   # терминал 1
cd frontend && npm install && npm run dev            # терминал 2
```

Поделиться ссылкой команде:

```bash
./share-demo.sh   # требует brew install cloudflared; выдаёт публичный URL на :5173
```

## Что умеет MVP

- **Анализ видео**: загрузка MP4 → этапы «Загрузка → Анализ → Готово» → рамки «Корова 01…» следуют за животными, клик по событию перематывает плеер, тумблер рамок, пустое состояние («Коровы не обнаружены»), результат сохраняется после F5.
- **Обзор**: KPI фермы, лента событий (включая проходы без подтверждённой метки), статусы датчиков.
- **Животные**: поиск по номеру, карточка коровы — подтверждённые проходы, график показаний, статусы качества («Норма / Ноль / Пропуск / Устаревшие / Потеря связи»), бейдж `ТЕСТ`.
- **Камера**: две виртуальные зоны (Zone A/B), симуляция потери/восстановления потока.
- **Устройства**: привязка/перепривязка датчика по номеру (история измерений остаётся у прежней коровы), генерация фейковых показаний, тестовое показание с защитой от дублей (`idempotency_key`).

## Обучение модели

```bash
# 1. Датасет YOLO (10–15 роликов фермы, класс 0 = cow, пустые кадры — пустые .txt)
#    dataset/images/{train,val}, dataset/labels/{train,val}, dataset/data.yaml
python cv-worker/train.py --data dataset/data.yaml --epochs 50

# 2. Сравнение до/после на контрольной записи смены
python cv-worker/evaluate.py --data dataset/data.yaml \
    --tuned runs/detect/startstada-finetune/weights/best.pt \
    --control-video demo-videos/ferma_test.mp4 --expected-cows 4
```

Базовый инференс: `python cv-worker/inference.py --video demo-videos/korovnik_demo.mp4 --db startstada.db --video-id 1` (устройство выбирается автоматически: `mps` → `cuda` → `cpu`).

## Тесты

```bash
.venv/bin/pytest backend/tests -q          # backend: seed, перепривязка, дубли, видео
cd frontend && npm run build               # типы + сборка фронтенда
```

## Docker

```bash
docker compose up --build   # платформа на http://localhost:8000 (фронт из dist отдаёт FastAPI)
```

## Структура

```
backend/    FastAPI + SQLAlchemy + SQLite (startstada.db), seed демо-данных
cv-worker/  YOLOv8n + ByteTrack: inference.py, train.py, evaluate.py
frontend/   React + TypeScript + Vite + Tailwind, Recharts, Lucide
demo-videos/ korovnik_demo.mp4, ferma_test.mp4, empty_no_cows.mp4 (H.264)
uploads/    загруженные ролики · screenshots/ приёмка 1440x900 и 1280x800
```

Демо-видео: Wikimedia Commons (© EU 2023 / Lukasz Kobus, CC BY 4.0; USDA FPAC — public domain).
