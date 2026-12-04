from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Cow, Device, DeviceAssignment, FarmEvent, TelemetryReading, Video, VideoDetectionTrack
from ..schemas import (
    CowDetailOut,
    CowOut,
    DashboardEventOut,
    DashboardOut,
    DeviceBriefOut,
    DeviceOut,
    PassageEventOut,
    TimelinePointOut,
)

router = APIRouter(prefix="/api", tags=["farm"])


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: Session = Depends(get_db)):
    cows = db.scalars(select(Cow).order_by(Cow.tag_number)).all()
    devices = db.scalars(select(Device).order_by(Device.device_code)).all()
    events = db.scalars(select(FarmEvent).order_by(FarmEvent.timestamp.desc()).limit(30)).all()
    videos_analyzed = db.query(Video).filter(Video.status == "done").count()
    device_out = []
    for d in devices:
        item = DeviceOut.model_validate(d)
        a = db.query(DeviceAssignment).filter(
            DeviceAssignment.device_id == d.id, DeviceAssignment.unassigned_at.is_(None)
        ).first()
        item.current_cow = CowOut.model_validate(a.cow) if a else None
        device_out.append(item)

    event_out = []
    for e in events:
        item = DashboardEventOut.model_validate(e)
        item.cow = CowOut.model_validate(next(c for c in cows if c.id == e.cow_id)) if e.cow_id else None
        event_out.append(item)

    return DashboardOut(
        cows_total=len(cows),
        devices_online=sum(1 for d in devices if d.status == "online"),
        devices_total=len(devices),
        videos_analyzed=videos_analyzed,
        events=event_out,
        devices=device_out,
    )


@router.get("/cows", response_model=list[CowOut])
def list_cows(search: str = Query("", description="Поиск по номеру или имени"), db: Session = Depends(get_db)):
    q = select(Cow).order_by(Cow.tag_number)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(Cow.tag_number.ilike(like), Cow.name.ilike(like)))
    return db.scalars(q).all()


@router.get("/cows/{cow_id}", response_model=CowDetailOut)
def cow_detail(cow_id: int, db: Session = Depends(get_db)):
    cow = db.get(Cow, cow_id)
    if cow is None:
        raise HTTPException(status_code=404, detail="Животное не найдено")

    out = CowDetailOut.model_validate(cow)

    # Текущий датчик
    a = db.query(DeviceAssignment).filter(
        DeviceAssignment.cow_id == cow.id, DeviceAssignment.unassigned_at.is_(None)
    ).first()
    if a:
        device = db.get(Device, a.device_id)
        out.current_device = DeviceBriefOut.model_validate(device)

    # Проходы только с подтверждённой визуальной меткой
    confirmed_tracks = db.scalars(select(VideoDetectionTrack).where(
        VideoDetectionTrack.cow_id == cow.id, VideoDetectionTrack.visual_tag_confirmed.is_(True)
    )).all()
    passages = []
    for t in confirmed_tracks:
        # video-время (секунды от начала ролика) → реальный момент = created_at ролика + смещение
        video = db.get(Video, t.video_id)
        ts = datetime.fromtimestamp(video.created_at.timestamp() + t.last_seen_sec) if video else datetime.now()
        passages.append(PassageEventOut(
            timestamp=ts, source="camera",
            description=f"{t.local_label}: проход {'в зону' if t.zone_crossing == 'in' else 'из зоны' if t.zone_crossing == 'out' else 'зафиксирован'} («{video.original_name}»)" if video else f"{t.local_label}: проход зафиксирован",
            local_label=t.local_label,
        ))
    confirmed_events = db.scalars(select(FarmEvent).where(
        FarmEvent.cow_id == cow.id, FarmEvent.event_type == "passage_confirmed"
    )).all()
    for e in confirmed_events:
        passages.append(PassageEventOut(timestamp=e.timestamp, source="camera", description=e.description))
    out.confirmed_passages = sorted(passages, key=lambda p: p.timestamp)

    # Единый временной ряд: показания датчиков + события камеры (подтверждённые проходы)
    readings = db.scalars(select(TelemetryReading).where(
        TelemetryReading.cow_id == cow.id
    ).order_by(TelemetryReading.timestamp)).all()
    timeline = [
        TimelinePointOut(
            timestamp=r.timestamp, metric_type=r.metric_type, value=r.value, unit=r.unit,
            quality_status=r.quality_status, is_test=r.is_test, source=r.source,
        )
        for r in readings
    ]
    for e in confirmed_events:
        timeline.append(TimelinePointOut(
            timestamp=e.timestamp, metric_type="camera", value=None, unit="",
            quality_status="ok", is_test=e.is_test, source="camera",
            camera_event=e.description or "Проход подтверждён",
        ))
    out.timeline = sorted(timeline, key=lambda p: p.timestamp)
    return out


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(db: Session = Depends(get_db)):
    devices = db.scalars(select(Device).order_by(Device.device_code)).all()
    result = []
    for d in devices:
        item = DeviceOut.model_validate(d)
        a = db.query(DeviceAssignment).filter(
            DeviceAssignment.device_id == d.id, DeviceAssignment.unassigned_at.is_(None)
        ).first()
        item.current_cow = CowOut.model_validate(a.cow) if a else None
        result.append(item)
    return result
