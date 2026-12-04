from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..routers.devices import generate_simulated
from ..schemas import SimulateResultOut, TelemetryIn, TelemetryOut
from ..telemetry_service import accept_reading

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


@router.post("", response_model=TelemetryOut)
def receive_telemetry(payload: TelemetryIn, db: Session = Depends(get_db)):
    status, reading = accept_reading(db, payload)
    return TelemetryOut(status=status, reading_id=reading.id if reading else None)


@router.post("/test", response_model=TelemetryOut)
def receive_test_telemetry(payload: TelemetryIn, db: Session = Depends(get_db)):
    """Тестовое показание от внешнего тестового источника через тот же приёмник."""
    payload.is_test = True
    if payload.source == "external":
        payload.source = "external-test"
    status, reading = accept_reading(db, payload)
    return TelemetryOut(status=status, reading_id=reading.id if reading else None)


@router.post("/simulate", response_model=SimulateResultOut)
def simulate_telemetry(db: Session = Depends(get_db)):
    created = generate_simulated(db, count=12)
    return SimulateResultOut(created=created, devices=4)
