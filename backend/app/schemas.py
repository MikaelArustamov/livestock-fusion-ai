from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Videos ----------

class TrackFrame(BaseModel):
    t: float
    boxes: list[list[float]] = Field(default_factory=list)  # [x1,y1,x2,y2] в процентах 0..100


class DetectionTrackOut(ORMModel):
    id: int
    local_label: str
    first_seen_sec: float
    last_seen_sec: float
    zone_crossing: str
    visual_tag_confirmed: bool
    cow_id: int | None
    frames: list[TrackFrame] = Field(default_factory=list)


class VideoOut(ORMModel):
    id: int
    filename: str
    original_name: str
    duration_sec: float
    width: int
    height: int
    status: str
    error_message: str | None
    found_any: bool
    created_at: datetime


class VideoDetailOut(VideoOut):
    events: list[DetectionTrackOut] = Field(default_factory=list)


class VideoUploadedOut(ORMModel):
    id: int
    filename: str
    original_name: str
    status: str
    duration_sec: float
    width: int
    height: int


# ---------- Cows ----------

class CowOut(ORMModel):
    id: int
    tag_number: str
    name: str
    group_name: str
    status: str


class DeviceBriefOut(ORMModel):
    id: int
    device_code: str
    model_name: str
    status: str
    is_simulated: bool


class PassageEventOut(ORMModel):
    timestamp: datetime
    source: str
    description: str
    local_label: str | None = None
    video_id: int | None = None


class TimelinePointOut(BaseModel):
    timestamp: datetime
    metric_type: str
    value: float | None
    unit: str
    quality_status: str
    is_test: bool
    source: str
    camera_event: str | None = None


class CowDetailOut(ORMModel):
    id: int
    tag_number: str
    name: str
    group_name: str
    status: str
    current_device: DeviceBriefOut | None = None
    confirmed_passages: list[PassageEventOut] = Field(default_factory=list)
    timeline: list[TimelinePointOut] = Field(default_factory=list)


# ---------- Devices / Telemetry ----------

class DeviceOut(DeviceBriefOut):
    current_cow: CowOut | None = None


class AssignRequest(BaseModel):
    cow_tag: str = Field(..., description="Номер животного (tag_number)")


class AssignResultOut(BaseModel):
    device: DeviceOut
    unassigned_from: CowOut | None = None
    assigned_to: CowOut


class TelemetryIn(BaseModel):
    device_code: str
    metric_type: str = Field(..., pattern="^(temperature|activity|rumination|heart_rate)$")
    value: float | None = None
    unit: str = ""
    source: str = "external"
    timestamp: datetime | None = None
    interval_sec: int | None = None
    quality_status: str = Field("ok", pattern="^(ok|zero|missing|stale|offline)$")
    is_test: bool = False
    idempotency_key: str = Field(..., min_length=4, max_length=128)


class TelemetryOut(BaseModel):
    status: str  # accepted | duplicate_ignored
    reading_id: int | None = None


class SimulateResultOut(BaseModel):
    created: int
    devices: int


class TelemetryReadingOut(ORMModel):
    id: int
    device_id: int
    cow_id: int | None
    metric_type: str
    value: float | None
    unit: str
    source: str
    timestamp: datetime
    quality_status: str
    is_test: bool


# ---------- Dashboard ----------

class DashboardEventOut(ORMModel):
    id: int
    timestamp: datetime
    event_type: str
    cow: CowOut | None = None
    description: str
    is_test: bool


class DashboardOut(BaseModel):
    cows_total: int
    devices_online: int
    devices_total: int
    videos_analyzed: int
    events: list[DashboardEventOut] = Field(default_factory=list)
    devices: list[DeviceOut] = Field(default_factory=list)
