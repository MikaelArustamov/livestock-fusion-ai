"""Распределённая событийная шина «СтартСтада».

Основной транспорт — Redis Streams (XADD/XREADGROUP/XACK, consumer groups).
Graceful fallback — таблица EventQueue в SQLite (если Redis недоступен).
Единый интерфейс EventBus: publish / read / ack, режим определяется автоматически.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, Field

log = logging.getLogger("event_bus")

STREAM_IOT_TELEMETRY = "stream:iot_telemetry"
STREAM_CV_EVENTS = "stream:cv_events"
STREAM_ANOMALIES = "stream:anomalies"
STREAM_ALERTS = "stream:alerts"
ALL_STREAMS = (STREAM_IOT_TELEMETRY, STREAM_CV_EVENTS, STREAM_ANOMALIES, STREAM_ALERTS)

REDIS_MAXLEN = 50_000


class StreamEvent(BaseModel):
    """Строгий конверт события шины."""

    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    stream: str
    cow_id: int | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str
    idempotency_hash: str = ""
    payload: dict = Field(default_factory=dict)

    def model_post_init(self, __context) -> None:
        if not self.idempotency_hash:
            self.idempotency_hash = compute_idempotency_hash(self.stream, self.source, self.payload)


def compute_idempotency_hash(stream: str, source: str, payload: dict) -> str:
    canonical = json.dumps(
        {"stream": stream, "source": source, "payload": payload},
        sort_keys=True, ensure_ascii=False, default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _to_row(event: StreamEvent) -> dict:
    return {
        "event_id": event.event_id,
        "stream": event.stream,
        "cow_id": event.cow_id if event.cow_id is not None else "",
        "timestamp": event.timestamp.isoformat(),
        "source": event.source,
        "idempotency_hash": event.idempotency_hash,
        "payload": json.dumps(event.payload, ensure_ascii=False, default=str),
    }


def _from_row(stream_name: str, row: dict) -> StreamEvent:
    return StreamEvent(
        event_id=row.get("event_id") or uuid.uuid4().hex,
        stream=row.get("stream") or stream_name,
        cow_id=int(row["cow_id"]) if str(row.get("cow_id") or "").strip().isdigit() else None,
        timestamp=datetime.fromisoformat(row["timestamp"]),
        source=row.get("source", "unknown"),
        idempotency_hash=row.get("idempotency_hash", ""),
        payload=json.loads(row.get("payload") or "{}"),
    )


class EventBus:
    """Redis Streams с автоматическим fallback на SQLite EventQueue."""

    def __init__(self, redis_url: str, db_factory):
        self._db_factory = db_factory  # callable -> sqlalchemy Session
        self._redis = None
        self._mode = "sqlite"
        self._groups_ready: set[tuple[str, str]] = set()
        self._lock = threading.Lock()
        try:
            import redis as redis_lib

            client = redis_lib.Redis.from_url(redis_url, socket_connect_timeout=1.5, socket_timeout=2.0)
            client.ping()
            self._redis = client
            self._mode = "redis"
            log.info("EventBus: Redis Streams (%s)", redis_url)
        except Exception as exc:  # noqa: BLE001
            log.warning("EventBus: Redis недоступен (%s) — fallback на SQLite EventQueue", exc)

    @property
    def mode(self) -> str:
        return self._mode

    # ---------- publish ----------

    def publish(self, event: StreamEvent) -> str:
        if self._mode == "redis":
            try:
                return str(self._redis.xadd(event.stream, _to_row(event), maxlen=REDIS_MAXLEN, approximate=True))
            except Exception as exc:  # noqa: BLE001
                log.warning("Redis XADD упал (%s) — публикую в SQLite", exc)
                self._mode = "sqlite"
        return self._publish_sqlite(event)

    def _publish_sqlite(self, event: StreamEvent) -> str:
        from backend.app.models import EventQueue

        db = self._db_factory()
        try:
            row = EventQueue(
                stream=event.stream,
                event_id=event.event_id,
                cow_id=event.cow_id,
                source=event.source,
                idempotency_hash=event.idempotency_hash,
                payload_json=json.dumps(event.payload, ensure_ascii=False, default=str),
                consumed=False,
            )
            db.add(row)
            db.commit()
            return str(row.id)
        finally:
            db.close()

    # ---------- consume ----------

    def _ensure_groups(self, group: str):
        for stream in ALL_STREAMS:
            key = (stream, group)
            if key in self._groups_ready:
                continue
            try:
                self._redis.xgroup_create(stream, group, id="0", mkstream=True)
            except Exception as exc:  # noqa: BLE001
                if "BUSYGROUP" not in str(exc):
                    raise
            self._groups_ready.add(key)

    def read(self, group: str, consumer: str, streams: list[str] | None = None,
             count: int = 20, block_ms: int = 1500) -> list[StreamEvent]:
        """Читает новые события (consumer group). Блокируется до block_ms."""
        wanted = set(streams or ALL_STREAMS)
        if self._mode == "redis":
            self._ensure_groups(group)
            try:
                resp = self._redis.xreadgroup(
                    group, consumer,
                    {s: ">" for s in ALL_STREAMS if s in wanted},
                    count=count, block=block_ms,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("Redis XREADGROUP упал (%s) — читаю SQLite", exc)
                self._mode = "sqlite"
            else:
                events = []
                for stream_name, entries in resp or []:
                    for entry_id, row in entries:
                        ev = _from_row(stream_name.decode() if isinstance(stream_name, bytes) else stream_name,
                                       {k.decode() if isinstance(k, bytes) else k: v.decode() if isinstance(v, bytes) else v
                                        for k, v in row.items()})
                        ev.payload["_entry_id"] = entry_id.decode() if isinstance(entry_id, bytes) else str(entry_id)
                        events.append(ev)
                return events

        return self._read_sqlite(wanted, count, block_ms)

    def _read_sqlite(self, wanted: set[str], count: int, block_ms: int) -> list[StreamEvent]:
        import time

        from backend.app.models import EventQueue

        deadline = time.time() + block_ms / 1000
        while True:
            db = self._db_factory()
            try:
                rows = (
                    db.query(EventQueue)
                    .filter(EventQueue.consumed.is_(False), EventQueue.stream.in_(wanted))
                    .order_by(EventQueue.id)
                    .limit(count)
                    .all()
                )
                events = []
                for r in rows:
                    ev = StreamEvent(
                        event_id=r.event_id, stream=r.stream, cow_id=r.cow_id,
                        timestamp=r.created_at, source=r.source,
                        idempotency_hash=r.idempotency_hash or "",
                        payload=json.loads(r.payload_json or "{}"),
                    )
                    ev.payload["_entry_id"] = str(r.id)
                    events.append(ev)
                if events:
                    return events
            finally:
                db.close()
            if time.time() >= deadline:
                return []
            time.sleep(min(0.3, max(0.05, deadline - time.time())))

    def ack(self, group: str, event: StreamEvent) -> None:
        if self._mode == "redis" and "_entry_id" in event.payload:
            try:
                self._redis.xack(event.stream, group, event.payload["_entry_id"])
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("Redis XACK упал (%s)", exc)
        entry_id = event.payload.get("_entry_id")
        if entry_id and str(entry_id).isdigit():
            from backend.app.models import EventQueue

            db = self._db_factory()
            try:
                db.query(EventQueue).filter(EventQueue.id == int(entry_id)).update({"consumed": True})
                db.commit()
            finally:
                db.close()


_bus: EventBus | None = None
_bus_lock = threading.Lock()


def get_event_bus() -> EventBus:
    global _bus
    with _bus_lock:
        if _bus is None:
            from backend.app.database import SessionLocal, init_db

            init_db()
            from .config import get_settings

            _bus = EventBus(get_settings().redis_url, db_factory=SessionLocal)
        return _bus
