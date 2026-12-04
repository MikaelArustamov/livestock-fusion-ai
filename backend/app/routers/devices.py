import random
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Cow, Device, DeviceAssignment
from ..schemas import AssignRequest, AssignResultOut, CowOut, DeviceOut
from ..telemetry_service import accept_reading
from ..schemas import TelemetryIn

router = APIRouter(prefix="/api/devices", tags=["devices"])


@router.post("/{device_code}/assign", response_model=AssignResultOut)
def assign_device(device_code: str, payload: AssignRequest, db: Session = Depends(get_db)):
    device = db.scalar(select(Device).where(Device.device_code == device_code))
    if device is None:
        raise HTTPException(status_code=404, detail="Устройство не найдено")
    cow = db.scalar(select(Cow).where(Cow.tag_number == payload.cow_tag))
    if cow is None:
        raise HTTPException(status_code=404, detail=f"Животное {payload.cow_tag} не найдено")

    current = db.query(DeviceAssignment).filter(
        DeviceAssignment.device_id == device.id, DeviceAssignment.unassigned_at.is_(None)
    ).first()
    if current and current.cow_id == cow.id:
        raise HTTPException(status_code=409, detail="Датчик уже привязан к этому животному")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    unassigned_from = None
    if current:
        current.unassigned_at = now
        unassigned_from = db.get(Cow, current.cow_id)
        # ВАЖНО: старые TelemetryReading остаются у прежней коровы (cow_id зафиксирован при измерении)

    db.add(DeviceAssignment(device_id=device.id, cow_id=cow.id, assigned_at=now))
    db.commit()

    item = DeviceOut.model_validate(device)
    item.current_cow = CowOut.model_validate(cow)
    return AssignResultOut(
        device=item,
        unassigned_from=CowOut.model_validate(unassigned_from) if unassigned_from else None,
        assigned_to=CowOut.model_validate(cow),
    )


SIM_METRICS = {
    "temperature": (38.2, 39.4, "°C"),
    "activity": (20, 90, "ед"),
    "rumination": (40, 75, "мин/ч"),
}


def generate_simulated(db: Session, count: int = 12) -> int:
    devices = db.scalars(select(Device)).all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    created = 0
    for i in range(count):
        device = random.choice(devices)
        metric = random.choice(list(SIM_METRICS))
        lo, hi, unit = SIM_METRICS[metric]
        payload = TelemetryIn(
            device_code=device.device_code,
            metric_type=metric,
            value=round(random.uniform(lo, hi), 1),
            unit=unit,
            source="simulator",
            timestamp=now + timedelta(seconds=i),
            quality_status="ok",
            is_test=False,
            idempotency_key=f"sim-{now.isoformat(timespec='seconds')}-{i}-{random.randint(1000, 9999)}",
        )
        status, _ = accept_reading(db, payload)
        if status == "accepted":
            created += 1
    return created
