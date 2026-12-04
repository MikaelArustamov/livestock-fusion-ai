"""Автозаполнение пустой БД демо-данными по ТЗ:
5 коров (#1042, #1087, #1103, #1156, #1204), 5 устройств (4 виртуальных датчика
+ BLE-пульсометр COOSPO-H6-01 на #1042),
48 часов реалистичных показаний со всеми состояниями качества:
ok, zero, missing, stale, offline.
"""
import math
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Cow, Device, DeviceAssignment, FarmEvent, TelemetryReading

COWS = [
    ("#1042", "Зорька", "Дойная группа"),
    ("#1087", "Марта", "Дойная группа"),
    ("#1103", "Пеструшка", "Дойная группа"),
    ("#1156", "Вьюга", "Молодое стадо"),
    ("#1204", "Буран", "Молодое стадо"),
]

DEVICES = [
    ("SIM-0001", "AgriSense T1 (virtual)"),
    ("SIM-0002", "AgriSense T1 (virtual)"),
    ("SIM-0003", "AgriSense T1 (virtual)"),
    ("SIM-0004", "AgriSense T1 (virtual)"),
    ("COOSPO-H6-01", "Coospo H6 (BLE пульсометр)"),
]

INTERVAL_SEC = 1800  # 30 минут
HOURS = 48


def seed_if_empty(db: Session) -> bool:
    if db.scalar(select(Cow).limit(1)) is not None:
        return False

    random.seed(42)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    start = now - timedelta(hours=HOURS)

    cows = [Cow(tag_number=tag, name=name, group_name=group) for tag, name, group in COWS]
    db.add_all(cows)
    devices = [Device(device_code=code, model_name=model, status="online",
                      is_simulated=not code.startswith("COOSPO"))
               for code, model in DEVICES]
    db.add_all(devices)
    db.flush()

    # Привязки: 4 датчика к первым 4 коровам; пятая корова без датчика.
    # SIM-0004 изначально на корове A (#1087), затем перепривязан на #1156 —
    # старые показания остаются у #1087 (демо истории перепривязки).
    assignments = []
    for i in range(3):
        assignments.append(DeviceAssignment(device_id=devices[i].id, cow_id=cows[i].id, assigned_at=start))
    a4_old = DeviceAssignment(device_id=devices[3].id, cow_id=cows[1].id, assigned_at=start)
    db.add_all(assignments)
    db.add(a4_old)
    db.flush()

    reassign_at = now - timedelta(hours=6)
    a4_old.unassigned_at = reassign_at
    a4_new = DeviceAssignment(device_id=devices[3].id, cow_id=cows[3].id, assigned_at=reassign_at)
    db.add(a4_new)
    db.flush()

    def active_cow(device_id: int, ts: datetime) -> int:
        row = db.query(DeviceAssignment).filter(
            DeviceAssignment.device_id == device_id,
            DeviceAssignment.assigned_at <= ts,
            (DeviceAssignment.unassigned_at.is_(None)) | (DeviceAssignment.unassigned_at > ts),
        ).first()
        return row.cow_id if row else None

    # Coospo H6: BLE-пульсометр, привязан к #1042 на всё окно
    hr_device = devices[4]
    db.add(DeviceAssignment(device_id=hr_device.id, cow_id=cows[0].id, assigned_at=start))
    db.flush()

    readings = []
    n_points = HOURS * 3600 // INTERVAL_SEC  # 96 точек

    # Базовая история пульса 62–76 bpm (суточный ритм + шум)
    hr_base = 66.0
    for i in range(n_points):
        ts = start + timedelta(seconds=i * INTERVAL_SEC)
        wave = 4.5 * math.sin((i % 16) / 16 * 6.283)
        value = round(min(76, max(62, hr_base + wave + random.uniform(-2.5, 2.5))), 0)
        readings.append(TelemetryReading(
            device_id=hr_device.id, cow_id=cows[0].id, metric_type="heart_rate",
            value=value, unit="bpm", source="ble_coospo_h6", timestamp=ts,
            interval_sec=INTERVAL_SEC, quality_status="ok",
            is_test=False, idempotency_key=f"seed-hr-{i}",
        ))

    for i in range(n_points):
        ts = start + timedelta(seconds=i * INTERVAL_SEC)
        stale = ts < start + timedelta(minutes=90)  # первые точки имитируют устаревшие данные
        for d_idx, device in enumerate(devices[:4]):  # Coospo — только пульс, обработан выше
            cow_id = active_cow(device.id, ts)
            for metric in ("temperature", "activity", "rumination"):
                key = f"seed-{d_idx}-{metric}-{i}"
                if metric == "temperature":
                    value = round(random.uniform(38.2, 39.4), 1)
                    unit = "°C"
                elif metric == "activity":
                    value = random.randint(20, 90)
                    unit = "ед"
                else:
                    value = random.randint(40, 75)
                    unit = "мин/ч"

                quality = "ok"
                # Реальный ноль: датчик 2, активность, каждые ~12 часов одна точка
                if device is devices[1] and metric == "activity" and i % 24 == 10:
                    value, quality = 0, "zero"
                # Пропуск: датчик 3, каждые ~9 часов
                if device is devices[2] and i % 18 == 7:
                    value, quality = None, "missing"
                # Устаревшие данные: у датчика 4 до перепривязки часть точек stale
                if stale and device is devices[3]:
                    quality = "stale"
                # Потеря связи: датчик 2 в последние 2 часа offline
                if device is devices[1] and ts >= now - timedelta(hours=2):
                    quality = "offline"
                    device.status = "offline"

                readings.append(TelemetryReading(
                    device_id=device.id, cow_id=cow_id, metric_type=metric,
                    value=value if quality != "missing" else None,
                    unit=unit, source="simulator", timestamp=ts,
                    interval_sec=INTERVAL_SEC, quality_status=quality,
                    is_test=False, idempotency_key=key,
                ))
    db.add_all(readings)

    events = [
        FarmEvent(timestamp=now - timedelta(hours=5), event_type="passage_unconfirmed",
                  description="Проход Zone A → Zone B, метка не подтверждена"),
        FarmEvent(timestamp=now - timedelta(hours=4, minutes=30), event_type="passage_unconfirmed",
                  description="Проход Zone B → Zone A, метка не подтверждена"),
        FarmEvent(timestamp=now - timedelta(hours=3), event_type="sensor_alert",
                  cow_id=cows[1].id,
                  description="#1087: активность 0 — проверьте датчик SIM-0002"),
        FarmEvent(timestamp=now - timedelta(hours=2), event_type="stream_status",
                  description="Камера коровника: потеря видеопотока, восстановление через 40 сек"),
        FarmEvent(timestamp=now - timedelta(hours=1), event_type="sensor_alert",
                  cow_id=cows[3].id,
                  description="#1156: данные датчика SIM-0004 устарели"),
    ]
    db.add_all(events)
    db.commit()
    return True
