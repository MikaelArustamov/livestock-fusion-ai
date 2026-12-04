"""Тесты Фазы 6: шина событий (Redis + SQLite fallback), heart_rate, seed COOSPO-H6."""
import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ["STARTSTADA_DB"] = str(PROJECT_ROOT / "test_phase6.db")
os.environ["STARTSTADA_UPLOADS"] = str(PROJECT_ROOT / "test_uploads_p6")

from ml_pipeline.config import get_settings  # noqa: E402
from ml_pipeline.event_bus import (  # noqa: E402
    STREAM_ALERTS,
    STREAM_IOT_TELEMETRY,
    EventBus,
    StreamEvent,
    compute_idempotency_hash,
)


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    from backend.app.database import Base, engine
    from backend.app import models  # noqa: F401

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    up = Path(os.environ["STARTSTADA_UPLOADS"])
    up.mkdir(exist_ok=True)
    for f in up.glob("*"):
        f.unlink()
    yield


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from backend.app.main import app

    with TestClient(app) as c:
        yield c


# ---------- StreamEvent ----------

def test_stream_event_idempotency_hash_deterministic():
    payload = {"metric_type": "heart_rate", "value": 72}
    e1 = StreamEvent(stream=STREAM_IOT_TELEMETRY, source="test", cow_id=1, payload=payload)
    e2 = StreamEvent(stream=STREAM_IOT_TELEMETRY, source="test", cow_id=1, payload=payload)
    assert e1.idempotency_hash == e2.idempotency_hash
    assert len(e1.idempotency_hash) == 64  # sha256 hex
    assert e1.idempotency_hash == compute_idempotency_hash(STREAM_IOT_TELEMETRY, "test", payload)
    # другой payload — другой хеш
    e3 = StreamEvent(stream=STREAM_IOT_TELEMETRY, source="test", cow_id=1, payload={"value": 80})
    assert e3.idempotency_hash != e1.idempotency_hash


def test_stream_event_valid_fields():
    ev = StreamEvent(stream=STREAM_ALERTS, source="rag", payload={"a": 1})
    assert ev.stream == STREAM_ALERTS
    assert ev.timestamp.tzinfo is not None
    assert isinstance(ev.payload, dict)


# ---------- EventBus: SQLite fallback ----------

def test_bus_sqlite_roundtrip():
    bus = EventBus("redis://127.0.0.1:6379/99", db_factory=_db_factory)  # порт 99 — Redis точно нет
    assert bus.mode == "sqlite"

    for i in range(3):
        bus.publish(StreamEvent(stream=STREAM_IOT_TELEMETRY, source="t", cow_id=7, payload={"n": i}))

    events = bus.read(group="g1", consumer="c1", streams=[STREAM_IOT_TELEMETRY], count=10, block_ms=200)
    assert len(events) == 3
    assert all(e.cow_id == 7 for e in events)

    # ack: после подтверждения события больше не читаются
    for ev in events:
        bus.ack("g1", ev)
    again = bus.read(group="g1", consumer="c1", streams=[STREAM_IOT_TELEMETRY], count=10, block_ms=100)
    assert again == []


def test_bus_sqlite_stream_isolation():
    bus = EventBus("redis://127.0.0.1:6379/99", db_factory=_db_factory)
    bus.publish(StreamEvent(stream=STREAM_IOT_TELEMETRY, source="t", payload={"k": 1}))
    bus.publish(StreamEvent(stream=STREAM_ALERTS, source="t", payload={"k": 2}))

    only_telemetry = bus.read(group="g2", consumer="c", streams=[STREAM_IOT_TELEMETRY], count=10, block_ms=100)
    assert all(e.stream == STREAM_IOT_TELEMETRY for e in only_telemetry)
    assert len(only_telemetry) >= 1


# ---------- EventBus: Redis (если доступен) ----------

def _redis_available() -> bool:
    try:
        import redis as redis_lib

        r = redis_lib.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        r.ping()
        return True
    except Exception:  # noqa: BLE001
        return False


def test_bus_redis_roundtrip():
    if not _redis_available():
        pytest.skip("Redis не запущен")
    bus = EventBus(get_settings().redis_url, db_factory=_db_factory)
    assert bus.mode == "redis"

    group = f"g-{int(time.time())}"  # уникальная группа: без хвостов прошлых прогонов
    bus.publish(StreamEvent(stream=STREAM_IOT_TELEMETRY, source="rt", cow_id=3, payload={"x": 1}))
    fresh = []
    for _ in range(3):  # ретраи чтения: CI-раннеры бывают медленнее block_ms
        events = bus.read(group=group, consumer="c", streams=[STREAM_IOT_TELEMETRY], count=50, block_ms=1500)
        fresh = [e for e in events if e.source == "rt"]
        if fresh:
            break
        time.sleep(0.5)
    assert fresh, "событие не прочитано из Redis Streams"
    for ev in fresh:
        bus.ack(group, ev)


# ---------- Backend: heart_rate + COOSPO seed ----------

def _db_factory():
    from backend.app.database import SessionLocal

    return SessionLocal()


import time  # noqa: E402


def test_seed_has_coospo_device_on_cow_1042(client):
    devices = client.get("/api/devices").json()
    coospo = [d for d in devices if d["device_code"] == "COOSPO-H6-01"]
    assert len(coospo) == 1
    assert coospo[0]["current_cow"]["tag_number"] == "#1042"
    assert coospo[0]["model_name"] == "Coospo H6 (BLE пульсометр)"


def test_cow_1042_has_heart_rate_history(client):
    cows = client.get("/api/cows", params={"search": "1042"}).json()
    detail = client.get(f"/api/cows/{cows[0]['id']}").json()
    hr = [p for p in detail["timeline"] if p["metric_type"] == "heart_rate"]
    assert len(hr) >= 48, f"ожидалась история пульса, найдено {len(hr)}"
    values = [p["value"] for p in hr if p["value"] is not None]
    assert 60 <= min(values) and max(values) <= 78
    assert all(p["unit"] == "bpm" for p in hr)
    assert all(p["source"] == "ble_coospo_h6" for p in hr)


def test_telemetry_accepts_heart_rate(client):
    r = client.post("/api/telemetry", json={
        "device_code": "COOSPO-H6-01", "metric_type": "heart_rate",
        "value": 71.0, "unit": "bpm", "source": "ble_coospo_h6",
        "idempotency_key": "p6-hr-001",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    # дубликат игнорируется
    r2 = client.post("/api/telemetry", json={
        "device_code": "COOSPO-H6-01", "metric_type": "heart_rate",
        "value": 71.0, "unit": "bpm", "source": "ble_coospo_h6",
        "idempotency_key": "p6-hr-001",
    })
    assert r2.json()["status"] == "duplicate_ignored"


def test_telemetry_event_published_to_bus(client):
    # Телеметрия через API публикует событие в шину (тот же singleton, что и backend)
    from ml_pipeline.event_bus import get_event_bus

    bus = get_event_bus()
    client.post("/api/telemetry", json={
        "device_code": "COOSPO-H6-01", "metric_type": "heart_rate",
        "value": 68.0, "unit": "bpm", "source": "ble_coospo_h6",
        "idempotency_key": f"p6-hr-bus-{time.time()}",
    })
    # даём фоновому потоку публикации секунду
    time.sleep(1.2)
    events = bus.read(group=f"g-p6-{int(time.time())}", consumer="c", streams=[STREAM_IOT_TELEMETRY], count=50, block_ms=1500)
    ours = [e for e in events if e.payload.get("metric_type") == "heart_rate" and e.payload.get("value") == 68.0]
    assert ours, f"событие telemetry не опубликовано в шину (mode={bus.mode})"
    for e in ours:
        bus.ack("any", e)
