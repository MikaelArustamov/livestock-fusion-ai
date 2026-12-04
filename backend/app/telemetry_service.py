"""Единый приёмник показаний телеметрии с защитой от дублей."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Device, DeviceAssignment, FarmEvent, TelemetryReading
from .schemas import TelemetryIn


def _active_cow_id(db: Session, device_id: int, ts: datetime) -> int | None:
    row = db.query(DeviceAssignment).filter(
        DeviceAssignment.device_id == device_id,
        DeviceAssignment.assigned_at <= ts,
        (DeviceAssignment.unassigned_at.is_(None)) | (DeviceAssignment.unassigned_at > ts),
    ).first()
    return row.cow_id if row else None


def accept_reading(db: Session, payload: TelemetryIn) -> tuple[str, TelemetryReading | None]:
    """Возвращает (status, reading): 'accepted' | 'duplicate_ignored'."""
    existing = db.scalar(
        select(TelemetryReading).where(TelemetryReading.idempotency_key == payload.idempotency_key)
    )
    if existing is not None:
        return "duplicate_ignored", existing

    device = db.scalar(select(Device).where(Device.device_code == payload.device_code))
    if device is None:
        device = Device(device_code=payload.device_code, model_name="unknown", is_simulated=False)
        db.add(device)
        db.flush()

    ts = payload.timestamp or datetime.now(timezone.utc).replace(tzinfo=None)
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)

    value = payload.value
    quality = payload.quality_status
    if payload.value == 0:
        quality = "zero" if payload.quality_status == "ok" else payload.quality_status
    if payload.value is None and payload.quality_status == "ok":
        quality = "missing"
        value = None

    reading = TelemetryReading(
        device_id=device.id,
        cow_id=_active_cow_id(db, device.id, ts),
        metric_type=payload.metric_type,
        value=value,
        unit=payload.unit,
        source=payload.source,
        timestamp=ts,
        interval_sec=payload.interval_sec,
        quality_status=quality,
        is_test=payload.is_test,
        idempotency_key=payload.idempotency_key,
    )
    db.add(reading)
    if payload.is_test:
        db.add(FarmEvent(
            timestamp=ts, event_type="sensor_alert",
            cow_id=reading.cow_id,
            description=f"Тестовое показание {payload.metric_type} от {payload.device_code}",
            is_test=True,
        ))
    db.commit()
    db.refresh(reading)
    return "accepted", reading
