"""ML-воркер «СтартСтада»: Sensor Fusion + детектор аномалий.

Читает stream:iot_telemetry и stream:cv_events, держит скользящие окна по коровам,
детектирует аномалии (правила + Z-score + IsolationForest) и публикует
подтверждённые аномалии в stream:anomalies.

Запуск: uv run python ml-pipeline/anomaly_worker.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from ml_pipeline.config import get_settings  # noqa: E402
from ml_pipeline.detector import HybridDetector  # noqa: E402
from ml_pipeline.event_bus import (  # noqa: E402
    STREAM_ANOMALIES,
    STREAM_CV_EVENTS,
    STREAM_IOT_TELEMETRY,
    StreamEvent,
    get_event_bus,
)

log = logging.getLogger("anomaly_worker")

GROUP = "anomaly-worker"
EVALUATE_EVERY_SEC = 2.0


def load_hr_baselines() -> dict[int, tuple[float, float]]:
    """Индивидуальные нормы пульса из истории БД (mean, std)."""
    from sqlalchemy import select

    from backend.app.database import SessionLocal, init_db
    from backend.app.models import Cow, TelemetryReading

    init_db()
    baselines: dict[int, tuple[float, float]] = defaultdict(lambda: (66.0, 6.0))
    db = SessionLocal()
    try:
        rows = db.execute(
            select(
                TelemetryReading.cow_id,
                TelemetryReading.value,
            ).where(
                TelemetryReading.metric_type == "heart_rate",
                TelemetryReading.quality_status == "ok",
                TelemetryReading.is_test.is_(False),
            )
        ).all()
        by_cow: dict[int, list[float]] = defaultdict(list)
        for cow_id, value in rows:
            if cow_id and value is not None:
                by_cow[cow_id].append(value)
        for cow_id, values in by_cow.items():
            if len(values) >= 5:
                mean = sum(values) / len(values)
                var = sum((v - mean) ** 2 for v in values) / len(values)
                baselines[cow_id] = (round(mean, 2), round(max(2.0, var**0.5), 2))
        cows = db.query(Cow.id).all()
        for (cid,) in cows:
            _ = baselines[cid]  # заполняем дефолтами всех известных коров
        log.info("Базовые нормы пульса: %s", dict(baselines))
        return dict(baselines)
    finally:
        db.close()


def load_normal_profiles() -> list[tuple[float, float, float]]:
    """Нормальные профили (hr_mean, temp, activity) из БД для обучения IsolationForest."""
    from sqlalchemy import select

    from backend.app.database import SessionLocal
    from backend.app.models import TelemetryReading

    db = SessionLocal()
    try:
        rows = db.execute(
            select(
                TelemetryReading.cow_id,
                TelemetryReading.timestamp,
                TelemetryReading.metric_type,
                TelemetryReading.value,
            ).where(
                TelemetryReading.quality_status == "ok",
                TelemetryReading.is_test.is_(False),
                TelemetryReading.value.is_not(None),
            )
        ).all()
        by_cow: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for cow_id, _ts, metric, value in rows:
            if cow_id:
                by_cow[cow_id][metric].append(value)
        profiles = []
        for cow_id, metrics in by_cow.items():
            hrs, temps, acts = metrics.get("heart_rate", []), metrics.get("temperature", []), metrics.get("activity", [])
            if not hrs:
                continue
            n = min(len(hrs), max(len(temps), 1))
            for i in range(min(n, 50)):  # до 50 точек на корову
                profiles.append((
                    hrs[i % len(hrs)],
                    temps[i % len(temps)] if temps else 38.6,
                    acts[i % len(acts)] if acts else 35.0,
                ))
        log.info("Нормальных профилей из БД: %d", len(profiles))
        return profiles
    finally:
        db.close()


async def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    settings = get_settings()
    log.info("ML-воркер запускается: DEMO_MODE=%s (окно %s с, cooldown %s с)",
             settings.demo_mode, settings.window_sec, settings.cooldown_sec)

    detector = HybridDetector(
        window_sec=settings.window_sec,
        cooldown_sec=settings.cooldown_sec,
        stale_after_sec=settings.stale_after_sec,
        hr_baselines=load_hr_baselines(),
    )
    detector.fit_or_load(db_rows=load_normal_profiles())

    bus = get_event_bus()
    log.info("Шина событий: режим %s", bus.mode)

    last_eval = 0.0
    processed = anomalies_published = 0

    while True:
        events = await asyncio.to_thread(
            bus.read, GROUP, "worker-1", [STREAM_IOT_TELEMETRY, STREAM_CV_EVENTS], 50, 1000
        )
        now = None
        for ev in events:
            now = now or ev.timestamp
            if ev.cow_id is None:
                # телеметрия/события без привязки к корове не участвуют в fusion
                bus.ack(GROUP, ev)
                continue
            if ev.stream == STREAM_IOT_TELEMETRY:
                detector.ingest_telemetry(
                    cow_id=ev.cow_id,
                    metric_type=ev.payload.get("metric_type", ""),
                    value=ev.payload.get("value"),
                    quality_status=ev.payload.get("quality_status", "ok"),
                    ts=ev.timestamp,
                )
            elif ev.stream == STREAM_CV_EVENTS:
                detector.ingest_cv_event(ev.cow_id, ev.payload, ev.timestamp)
            bus.ack(GROUP, ev)
            processed += 1

        # Периодическая оценка всех активных коров
        import time

        if time.time() - last_eval >= EVALUATE_EVERY_SEC:
            last_eval = time.time()
            for cow_id in list(detector.windows.keys()):
                for anomaly in detector.evaluate(cow_id):
                    event = StreamEvent(
                        stream=STREAM_ANOMALIES,
                        source="anomaly-worker",
                        cow_id=cow_id,
                        payload=anomaly,
                    )
                    await asyncio.to_thread(bus.publish, event)
                    anomalies_published += 1
                    log.warning("АНОМАЛИЯ: корова #%s — %s (%s): %s",
                                cow_id, anomaly["anomaly_type"], anomaly["severity"], anomaly["rule"])
        await asyncio.sleep(0.2)


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        log.info("Остановлено")
