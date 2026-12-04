# СтартСтада — веб-платформа компьютерного зрения и ИИ-ветеринарии для фермы

MVP кейс-чемпионата: загрузка видео с коровами → анализ YOLOv8n + ByteTrack → рамки и события в плеере,
обзор фермы, карточки животных с показаниями датчиков. Поверх — **распределённый ML-пайплайн**:
Redis Streams, Sensor Fusion (видео + BLE-пульсометр Coospo H6), гибридный детектор аномалий
(Z-score + IsolationForest), векторная база знаний на Qdrant, RAG ИИ-ветеринар на Groq (офлайн-fallback),
алерты в браузер по SSE в реальном времени.

## Быстрый старт (macOS / Linux)

```bash
./start-platform.sh
```

Скрипт одной командой поднимает: Redis (если установлен), FastAPI (:8000),
3 ML-воркера (anomaly / rag / dispatcher), Vite (:5173). Остановка — Ctrl+C.

- **Платформа:** http://localhost:5173
- Swagger API: http://localhost:8000/docs

## ИИ-ветеринар (Groq + Qdrant, работает и без ключа)

1. Скопируйте `.env.example` → `.env` и вставьте ключ Groq (`gsk_...`, консоль: console.groq.com):

   ```
   LLM_API_KEY=gsk_...
   LLM_MODEL=qwen/qwen3.8-27b
   ```

2. Без ключа всё работает: ассистент и алерты формируются офлайн из Qdrant-протоколов
   (`llm_mode=offline_qdrant`), с ключом — полноценный RAG (`groq_rag`).
3. Векторная база создаётся автоматически в `qdrant_storage/` при старте rag-воркера.

## Пульсометр Coospo H6 (опционально, в отдельной вкладке)

```bash
uv run python iot-bridge/coospo_ble_bridge.py --scan    # найти ремень (надеть, смочить электроды)
uv run python iot-bridge/coospo_ble_bridge.py           # подключиться и слать пульс в платформу
```

Без ремня вся цепочка проверяется кнопками «Симуляция сценариев» на экране «Устройства»
(тахикардия 122 bpm → алерт в браузере за 3–8 сек).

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
uv run pytest -q                          # 60 тестов: backend, детектор, шина, Qdrant RAG
cd frontend && npm run build              # типы + сборка фронтенда
uv run python backend/tests/e2e_acceptance.py   # E2E в браузере (платформа должна работать)
```

## Docker

```bash
docker compose up --build   # платформа на http://localhost:8000 (фронт из dist отдаёт FastAPI)
```

## Архитектура ML-пайплайна

```
[Coospo H6 (BLE)] ──► iot-bridge/coospo_ble_bridge.py ──► FastAPI (/api/telemetry) ──┐
                                                                                     ▼
[MP4 / Камера] ──► cv-worker (YOLOv8n + ByteTrack) ─────────────────────► [Redis Streams]
                                                                                     │
                       ┌─────────────────────────────────────────────────────────────┘
                       ▼
        [ml-pipeline/anomaly_worker.py]
        (Sensor Fusion + Z-score + IsolationForest + Cooldown)
                       │  stream:anomalies (только при отклонении!)
                       ▼
        [ml-pipeline/rag_worker.py]
        (Qdrant: vet_protocols + cow_memory ──► Groq/qwen JSON, офлайн-fallback)
                       │  stream:alerts
                       ▼
        [ml-pipeline/alert_dispatcher.py]
        ├──► SQLite (таблица Alert)
        └──► FastAPI SSE (/api/alerts/stream) ──► UI-тост + карточка коровы
```

## Структура

```
backend/    FastAPI + SQLAlchemy + SQLite (startstada.db), SSE, алерты, симуляция сценариев
cv-worker/  YOLOv8n + ByteTrack: inference.py, train.py, evaluate.py
ml-pipeline/  event_bus (Redis Streams + SQLite fallback), detector (Z-score + IsolationForest),
              vector_store (Qdrant + fastembed), rag_worker, alert_dispatcher, knowledge_base/
iot-bridge/ coospo_ble_bridge.py — BLE-мост пульсометра
frontend/   React + TypeScript + Vite + Tailwind, Recharts, Lucide, SSE-тосты
demo-videos/ korovnik_demo.mp4, ferma_test.mp4, empty_no_cows.mp4 (H.264)
```

Демо-видео: Wikimedia Commons (© EU 2023 / Lukasz Kobus, CC BY 4.0; USDA FPAC — public domain).
