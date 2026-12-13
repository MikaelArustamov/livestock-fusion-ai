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
    analysis_json: Mapped[str | None] = mapped_column(String(500), nullable=True)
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
    group_id: Mapped[int | None] = mapped_column(ForeignKey("cow_groups.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    assignments: Mapped[list["DeviceAssignment"]] = relationship(back_populates="cow")
    weekly_metrics: Mapped["CowWeeklyMetrics | None"] = relationship(back_populates="cow")


class CowGroup(Base):
    __tablename__ = "cow_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    cow_count: Mapped[int] = mapped_column(Integer, default=30)
    weekly_plan_liters: Mapped[float] = mapped_column(Float, default=0.0)
    weekly_actual_liters: Mapped[float] = mapped_column(Float, default=0.0)
    week_label: Mapped[str] = mapped_column(String(50), default="Текущая неделя")


class CowWeeklyMetrics(Base):
    """7-дневная сводка CV + биометрии по корове (для атрибуции недобора молока)."""

    __tablename__ = "cow_weekly_metrics"

    id: Mapped[int] = mapped_column(primary_key=True)
    cow_id: Mapped[int] = mapped_column(ForeignKey("cows.id"), unique=True, index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("cow_groups.id"), nullable=True, index=True)
    # CV
    avg_lying_hours: Mapped[float] = mapped_column(Float, default=11.0)
    lameness_score: Mapped[float] = mapped_column(Float, default=0.05)
    lameness_days: Mapped[int] = mapped_column(Integer, default=0)
    feed_visits_delta_pct: Mapped[float] = mapped_column(Float, default=0.0)
    # Биометрия
    avg_temp_c: Mapped[float] = mapped_column(Float, default=38.6)
    max_temp_c: Mapped[float] = mapped_column(Float, default=38.9)
    avg_hr_bpm: Mapped[float] = mapped_column(Float, default=68.0)
    tachycardia_episodes: Mapped[int] = mapped_column(Integer, default=0)
    activity_delta_pct: Mapped[float] = mapped_column(Float, default=0.0)

    cow: Mapped["Cow"] = relationship(back_populates="weekly_metrics")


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


class EventQueue(Base):
    """SQLite-fallback шины событий, если Redis недоступен."""

    __tablename__ = "event_queue"

    id: Mapped[int] = mapped_column(primary_key=True)
    stream: Mapped[str] = mapped_column(String(64), index=True)
    event_id: Mapped[str] = mapped_column(String(64))
    cow_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(100), default="")
    idempotency_hash: Mapped[str] = mapped_column(String(64), default="")
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    consumed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentMessage(Base):
    """История диалога с ИИ-агентом-ветеринаром (по корове/группе)."""

    __tablename__ = "agent_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_key: Mapped[str] = mapped_column(String(64), index=True)  # cow:1042 / group:3
    role: Mapped[str] = mapped_column(String(12))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    meta_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    cow_id: Mapped[int | None] = mapped_column(ForeignKey("cows.id"), nullable=True, index=True)
    anomaly_type: Mapped[str] = mapped_column(String(60), index=True)
    severity: Mapped[str] = mapped_column(String(12))  # low|medium|high|critical
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    probable_cause: Mapped[str] = mapped_column(Text, default="")
    recommended_actions_json: Mapped[str] = mapped_column(Text, default="[]")
    protocol_source: Mapped[str] = mapped_column(String(200), default="")
    raw_metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    llm_mode: Mapped[str] = mapped_column(String(20), default="offline_qdrant")  # groq_rag|offline_qdrant
    is_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
