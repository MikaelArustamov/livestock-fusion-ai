from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(String(1024))
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="uploading")  # uploading|analyzing|done|error
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    found_any: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    tracks: Mapped[list["VideoDetectionTrack"]] = relationship(
        back_populates="video", cascade="all, delete-orphan"
    )


class VideoDetectionTrack(Base):
    __tablename__ = "video_detection_tracks"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    local_label: Mapped[str] = mapped_column(String(50))  # «Корова 01»...
    first_seen_sec: Mapped[float] = mapped_column(Float, default=0.0)
    last_seen_sec: Mapped[float] = mapped_column(Float, default=0.0)
    frames_json: Mapped[str] = mapped_column(Text, default="[]")  # [{t, boxes: [[x1,y1,x2,y2],...]}] в %
    zone_crossing: Mapped[str] = mapped_column(String(20), default="none")  # none|in|out
    visual_tag_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    cow_id: Mapped[int | None] = mapped_column(ForeignKey("cows.id"), nullable=True)

    video: Mapped["Video"] = relationship(back_populates="tracks")


class Cow(Base):
    __tablename__ = "cows"

    id: Mapped[int] = mapped_column(primary_key=True)
    tag_number: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    group_name: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(30), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    assignments: Mapped[list["DeviceAssignment"]] = relationship(back_populates="cow")


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    model_name: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(20), default="online")  # online|offline
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)

    assignments: Mapped[list["DeviceAssignment"]] = relationship(back_populates="device")


class DeviceAssignment(Base):
    __tablename__ = "device_assignments"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    cow_id: Mapped[int] = mapped_column(ForeignKey("cows.id"), index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    unassigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    device: Mapped["Device"] = relationship(back_populates="assignments")
    cow: Mapped["Cow"] = relationship(back_populates="assignments")


class TelemetryReading(Base):
    __tablename__ = "telemetry_readings"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_telemetry_idempotency_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    cow_id: Mapped[int | None] = mapped_column(ForeignKey("cows.id"), nullable=True, index=True)
    metric_type: Mapped[str] = mapped_column(String(30))  # temperature|activity|rumination
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(20), default="")
    source: Mapped[str] = mapped_column(String(100), default="external")
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    interval_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_status: Mapped[str] = mapped_column(String(20), default="ok")  # ok|zero|missing|stale|offline
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    idempotency_key: Mapped[str] = mapped_column(String(128))


class FarmEvent(Base):
    __tablename__ = "farm_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    event_type: Mapped[str] = mapped_column(String(40))  # passage_confirmed|passage_unconfirmed|video_analyzed|sensor_alert|stream_status
    cow_id: Mapped[int | None] = mapped_column(ForeignKey("cows.id"), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
