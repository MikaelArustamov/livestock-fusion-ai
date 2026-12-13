# СтартСтада — платформа компьютерного зрения и ИИ-ветеринарии для молочной фермы

[![CI/CD](https://github.com/MikaelArustamov/livestock-fusion-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/MikaelArustamov/livestock-fusion-ai/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![React](https://img.shields.io/badge/react-18-61DAFB?logo=react&logoColor=white)](https://react.dev)
[![YOLO](https://img.shields.io/badge/CV-YOLO11s--seg%20%2B%20BoT--SORT-00FFFF?logo=yolo)](https://docs.ultralytics.com)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**СтартСтада** — комплексная система мониторинга молочного стада: видеоаналитика поведения коров в загоне,
раннее выявление хромоты, дистанционная оценка упитанности, распределённый ML-пайплайн аномалий
и сквозной ИИ-ветеринар с базой знаний. Интерфейс — в двух режимах: понятный «фермерский»
и «Тех. CV» с полной телеметрией пайплайна для демонстрации.

Демо-стадо: **252 коровы**, 6 групп по 42 головы, видео с камер в загоне.

## Как это выглядит

Видеоаналитика в режиме «Тех. CV» (живая запись интерфейса):

![Демо видеоаналитики](docs/assets/ui-demo.gif)

| Обзор фермы | Видеоаналитика, режим «Фермер» |
|---|---|
| ![Обзор фермы](docs/assets/ui-overview.png) | ![Видеоаналитика, фермер](docs/assets/ui-video-farmer.png) |

| Видеоаналитика, режим «Тех. CV» | ИИ-ветеринар (локальная LLM, онлайн) |
|---|---|
| ![Видеоаналитика, тех. режим](docs/assets/ui-video-tech.png) | ![ИИ-ветеринар](docs/assets/ui-agent.png) |

Скриншоты и гифка генерируются скриптом `scripts/make_readme_assets.py` (Playwright).

---

## Возможности

- **Видеоаналитика (frontier CV).** Сегментация экземпляров **YOLO11s-seg**, трекинг **BoT-SORT** с
  фермерским конфигом (`botsort_farm.yaml`), каскадная стабилизация ID: наследование трека, coast 0.5 c,
  внешний вид Re-ID (Qdrant) с 6-го кадра трека. Интерполяция bbox между кадрами, Canvas HUD в двух режимах.
- **Скоринг хромоты.** Локомоционный анализ только по эпизодам ходьбы (≥ 1.2 c): вертикальный боб головы
  с детрендом + прогиб линии хребта, относительный z-score внутри ролика. События поведения с гистерезисом
  0.7 c и дебаунсом сегментов ≥ 2 c — без «мусорных» переключений.
- **Мониторинг здоровья.** Гибридный детектор аномалий (Z-score + IsolationForest) по телеметрии
  (пульс, активность, жвачка, температура) с cooldown и эскалацией.
- **ИИ-ветеринар (RAG).** Qdrant: векторизация протоколов ветеринарии + память инцидентов животных.
  LLM по умолчанию — **локальная Ollama** (llama3.1:8b, tool calling), без внешних API и VPN;
  легко переключается на любой OpenAI-совместимый провайдер. Офлайн-fallback на Qdrant-протоколы.
- **Отчёт ветеринару по SMS.** Агент собирает сводку по проблемной корове и отправляет SMS
  (SMS Aero / SMSC); без ключей — готовый текст со ссылкой `sms:`.
- **Алерты в реальном времени.** Redis Streams (fallback — SQLite) → SSE-тосты в браузере.
- **Телеметрия.** Виртуальные датчики с демо-сценариями (тахикардия, потеря связи, устаревшие данные)
  для проверки всей цепочки без железа.

## Технологический стек

| Слой | Технологии |
|---|---|
| Бэкенд | Python 3.11+, FastAPI, SQLAlchemy 2, SQLite, SSE |
| Компьютерное зрение | YOLO11s-seg (Ultralytics), BoT-SORT, OpenCV, Re-ID эмбеддинги + Qdrant |
| ML-пайплайн | scikit-learn (IsolationForest), Qdrant + fastembed, Redis Streams |
| LLM | Ollama (локально) / любой OpenAI-совместимый API; RAG с tool calling |
| Фронтенд | React 18, TypeScript, Vite, Tailwind CSS, Recharts, Canvas HUD |
| Инфра | Docker, GitHub Actions (CI → образ в GHCR → деплой на VPS), uv |

## Архитектура

```
[Камеры в загоне / загруженное MP4]
        │
        ▼
┌─ src/backend (FastAPI :8000) ────────────────────────────────────────────┐
│  src/backend/app/cv_pipeline.py                                          │
│    YOLO11s-seg → BoT-SORT (botsort_farm.yaml) → Re-ID (Qdrant)           │
│    → скоринг хромоты/упитанности → события поведения → SQLite            │
│  роутеры: videos · farm · groups · devices · telemetry · alerts · agent  │
└───┬──────────────────────────────────────────────────────────▲───────────┘
    │ stream:iot_telemetry / video events              SSE /api/alerts/stream
    ▼                                                            │
┌─ src/ml_pipeline (воркеры) ────────────────────────────────────┤
│  anomaly_worker.py   Sensor aggregation + Z-score + IsolationForest      │
│  rag_worker.py       Qdrant (протоколы + память коров) → LLM → алерты    │
│  alert_dispatcher.py SQLite (Alert) + SSE broadcast ─────────┘
└───────────────────────────────────────────────────────────────────────────
[ИИ-ветеринар: чат + отчёт по корове → SMS-шлюз (SMS Aero / SMSC)]
```

Шина событий — **Redis Streams**, при недоступности Redis — автоматический fallback на SQLite.

## Метрики модели

### Профиль моделей (семейство YOLO11-seg, COCO)

| Модель | Роль | Параметры | Размер весов | Box mAP50-95 (COCO) | Mask mAP50-95 (COCO) |
|---|---|---|---|---|---|
| YOLO11x-seg | teacher (эталон при оценке) | 62.1 M | 125 MB | 53.4 | 42.4 |
| **YOLO11s-seg** | **рабочая (прод-инференс)** | **10.1 M** | **21 MB** | **42.4** | **34.9** |

Выбор s-варианта — осознанный компромисс: −84% параметров и −83% веса относительно
x-варианта при умеренной потере точности; на Apple Silicon (MPS) даёт 63–66 FPS
(ниже), что покрывает типичные 25–30 FPS камер наблюдения в загоне с запасом ×2.

### Качество детекции на демо-роликах (оценка teacher–student)

Размеченного датасета фермы пока нет, поэтому качество измерено методом **pseudo-GT**:
YOLO11x-seg размечает кадры как эталон, против него матчится рабочая YOLO11s-seg
(жадный матчинг по IoU ≥ 0.5). AP50 — 101-точечная интерполяция по кривой PR
(COCO-style). Полная методология и воспроизведение — `scripts/eval_pr.py`.

| Видео (150 кадров) | Precision @0.25 | Recall @0.25 | F1 @0.25 | Лучший F1 (порог) | **AP50** |
|---|---|---|---|---|---|
| `01_barn_feeding.mp4` (кормораздатчик) | 0.610 | 0.883 | 0.722 | 0.774 (conf 0.38) | **0.839** |
| `05_rotary_parlor.mp4` (доильная карусель) | 0.748 | 0.938 | 0.832 | 0.877 (conf 0.34) | **0.929** |

![PR-кривая детекции коров](docs/assets/pr-curve.png)

Интерпретация: recall 0.88–0.94 — модель редко теряет коров; precision ниже из-за
дублирующих детекций в плотных сценах (кормораздатчик), что частично компенсируется
трекером (NMS по трекам). Дообучение на собственном размеченном датасете
(см. `src/cv_worker/train.py`, `evaluate.py`) снимет ограничение pseudo-GT оценки.

### Производительность инференса (измерено, Apple Silicon MPS)

| Видео | Детекция + BoT-SORT, FPS | Коров в кадре (медиана) | Уникальных ID | Средняя длина трека |
|---|---|---|---|---|
| `01_barn_feeding.mp4` | 66.1 | 11 | 14 | 224 / 300 кадров (75%) |
| `05_rotary_parlor.mp4` | 63.6 | 8 | 9 | 261 / 300 кадров (87%) |

Заметка: единичные смены ID на входе/выходе коров из кадра — ожидаемое поведение;
внутри непрерывного присутствия трек стабилен за счёт coast + Re-ID.
Воспроизведение: `make bench`.

## Быстрый старт (macOS / Linux)

Требования: `uv`, Node.js 20+, (опционально) `ollama` и `redis` — без них платформа
работает на SQLite-fallback и офлайн-режиме LLM.

```bash
./start-platform.sh
```

Скрипт поднимает всё одной командой: Ollama (если установлена) → Redis (если установлен) →
FastAPI (:8000) → ML-воркеры (anomaly / rag / dispatcher) → Vite (:5173). Остановка — Ctrl+C.

| Сервис | Адрес |
|---|---|
| Веб-платформа | http://localhost:5173 |
| Swagger API | http://localhost:8000/docs |
| Ollama (локальная LLM) | http://localhost:11434 |

### Конфигурация

Скопируйте `.env.example` → `.env`. Ключевые переменные:

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DEMO_MODE` | `true` | `true` — короткие окна 10–15 c для демо; `false` — промышленные 30–60 мин |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | Ollama local | Любой OpenAI-совместимый провайдер (Groq, DeepSeek, SambaNova, Yandex GPT) |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Шина событий; без Redis — SQLite fallback |
| `SMS_PROVIDER` | пусто | `smsaero` или `smsc` для SMS-отчётов ветеринару |
| `VET_PHONE` | пусто | Телефон ветеринара |

## API (основное)

| Метод | Эндпоинт | Описание |
|---|---|---|
| GET | `/api/dashboard` | Сводка фермы: здоровье стада, осмотры, надой |
| GET | `/api/cows`, `/api/cows/{id}` | Список / карточка коровы (таймлайн телеметрии) |
| GET | `/api/groups`, `/api/groups/{id}` | Группы стада, атрибуция надоя |
| POST | `/api/videos/upload`, `/api/videos/{id}/analyze` | Загрузка видео и запуск CV-анализа (фоновый подпроцесс) |
| GET | `/api/videos/{id}`, `/api/videos/{id}/telemetry` | Результаты CV: треки, события, скоринг |
| GET | `/api/videos/{id}/history` | Таймлайн поведения по ролику |
| GET | `/api/alerts/stream` | SSE-поток алертов в реальном времени |
| POST | `/api/agent/chat`, `/api/agent/assistant/ask` | Диалог с ИИ-ветеринаром (RAG + tool calling) |
| POST | `/api/agent/vet-sms` | Собрать отчёт по корове и отправить ветеринару по SMS |
| POST | `/api/telemetry/simulate/{scenario}` | Демо-сценарии телеметрии |

Полная схема — в Swagger: http://localhost:8000/docs

## Тесты и качество

```bash
make test            # 60 тестов: backend, детектор, шина, Qdrant RAG
make build-frontend  # типы TypeScript + production-сборка
make bench           # бенчмарк CV: FPS + стабильность треков
make eval            # P/R/F1/AP50 против pseudo-GT + PR-кривая
```

## Docker

```bash
docker compose -f infra/docker-compose.yml up --build   # http://localhost:8500
```

Образ собирается из `infra/Dockerfile` (backend + фронт из `dist` отдаёт FastAPI).

## Структура репозитория

```
src/
├── backend/            FastAPI + SQLAlchemy + SQLite: CV-пайплайн, роутеры, SSE, SMS, тесты
│   └── app/
│       ├── cv_pipeline.py      YOLO11s-seg + BoT-SORT + Re-ID + скоринг хромоты
│       ├── vet_agent.py        ИИ-ветеринар: RAG + tool calling + сборка отчётов
│       ├── sms_service.py      SMS Aero / SMSC
│       ├── botsort_farm.yaml   конфиг трекера под загон
│       └── routers/            videos · farm · groups · devices · telemetry · alerts · agent
├── ml_pipeline/        anomaly_worker (Z-score + IsolationForest), rag_worker (Qdrant + LLM),
│                       alert_dispatcher, event_bus (Redis Streams + SQLite fallback), knowledge_base/
├── cv_worker/          inference.py · train.py · evaluate.py (mAP50 / Precision / Recall, JSON-отчёт)
frontend/               React + TS + Vite + Tailwind, Canvas HUD, режимы «Фермер / Тех. CV»
infra/                  Dockerfile + docker-compose.yml
scripts/                bench_cv.py · make_screencasts.py
demo-videos/            4 загонных ролика (H.264) — Mixkit (free license)
.github/workflows/      CI: pytest → сборка фронта → образ в GHCR → деплой на VPS
```

## Демо-данные

Демо-видео: Mixkit (free license). Сид базы: 252 коровы (теги #1–#252), 6 групп × 42 головы,
именованные животные, история телеметрии с реалистичными пропусками и потерями связи —
для проверки детектора аномалий на «грязных» данных.

## Ограничения прототипа

- CV-модель — COCO-pretrained (класс `cow`), дообучение на фермерском датасете — через `src/cv_worker/train.py`.
- Телеметрия — виртуальные датчики (демо-режим), без подключения реального железа.
- LLM по умолчанию локальная (8B); для боевых ответов рекомендуется qwen2.5:14b или внешний API.
