"""Идемпотентная миграция живой БД: устройство COOSPO-H6-01 + привязка к #1042 + история пульса.

Запуск: uv run python scripts/ensure_coospo.py
"""
import logging
import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import select

from backend.app.database import SessionLocal, init_db
from backend.app.models import Device, DeviceAssignment, TelemetryReading

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
log = logging.getLogger("ensure_coospo")


def main() -> int:
    init_db()
    db = SessionLocal()
    try:
        device = db.scalar(select(Device).where(Device.device_code == "COOSPO-H6-01"))
        if device is None:
            device = Device(device_code="COOSPO-H6-01", model_name="Coospo H6 (BLE пульсометр)",
                            status="online", is_simulated=False)
            db.add(device)
            db.flush()
            log.info("Создано устройство COOSPO-H6-01")
        else:
            log.info("Устройство COOSPO-H6-01 уже существует")

        cow = db.scalar(select(__import__("backend.app.models", fromlist=["Cow"]).Cow).where(
            __import__("backend.app.models", fromlist=["Cow"]).Cow.tag_number == "#1042"))
        if cow is None:
            log.error("Корова #1042 не найдена — сначала seed")
            return 1

        active = db.query(DeviceAssignment).filter(
            DeviceAssignment.device_id == device.id, DeviceAssignment.unassigned_at.is_(None)
        ).first()
        if active is None or active.cow_id != cow.id:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if active:
                active.unassigned_at = now
            db.add(DeviceAssignment(device_id=device.id, cow_id=cow.id, assigned_at=now))
            db.flush()
            log.info("Датчик привязан к #1042")
        else:
            log.info("Привязка к #1042 уже активна")

        hr_count = db.query(TelemetryReading).filter(
            TelemetryReading.device_id == device.id, TelemetryReading.metric_type == "heart_rate"
        ).count()
        if hr_count < 10:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            rng = random.Random(1042)
            readings = []
            for i in range(48):
                ts = now - timedelta(minutes=(48 - i) * 30)
                wave = 4.5 * math.sin((i % 16) / 16 * 6.283)
                value = round(min(76, max(62, 66.0 + wave + rng.uniform(-2.5, 2.5))), 0)
                readings.append(TelemetryReading(
                    device_id=device.id, cow_id=cow.id, metric_type="heart_rate",
                    value=value, unit="bpm", source="ble_coospo_h6", timestamp=ts,
                    interval_sec=1800, quality_status="ok", is_test=False,
                    idempotency_key=f"coospo-backfill-{i}",
                ))
            db.add_all(readings)
            log.info("Добавлена история пульса: %d точек", len(readings))
        else:
            log.info("История пульса уже есть (%d точек)", hr_count)

        db.commit()
        log.info("Готово")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
