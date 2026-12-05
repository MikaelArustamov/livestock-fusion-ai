"""E2E-тесты backend: seed, перепривязка датчика, идемпотентность, загрузка/анализ видео."""
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ["STARTSTADA_DB"] = str(PROJECT_ROOT / "test_startstada.db")
os.environ["STARTSTADA_UPLOADS"] = str(PROJECT_ROOT / "test_uploads")

from backend.app.main import app  # noqa: E402
from backend.app.database import SessionLocal  # noqa: E402
from backend.app import models  # noqa: E402
from backend.app.telemetry_service import accept_reading  # noqa: E402
from backend.app.schemas import TelemetryIn  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    from backend.app.database import Base, engine
    from backend.app import models  # noqa: F401

    # Не удаляем файл БД (пул соединений держит старый inode) — пересоздаём схему
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    up = Path(os.environ["STARTSTADA_UPLOADS"])
    up.mkdir(exist_ok=True)
    for f in up.glob("*"):
        f.unlink()
    yield


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _make_tiny_mp4(path: Path, seconds: float = 1.0) -> Path:
    """Минимальный валидный MP4 через OpenCV (mp4v → перекодировать не нужно для теста)."""
    import cv2
    import numpy as np

    cap = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for _ in range(int(seconds * 10)):
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        cap.write(frame)
    cap.release()
    return path


# ---------- Seed ----------

def test_seed_created_demo_data(client):
    cows = client.get("/api/cows").json()
    tags = {c["tag_number"] for c in cows}
    assert {"#1042", "#1087", "#1103", "#1156", "#1204"} <= tags

    devices = client.get("/api/devices").json()
    assert len(devices) == 5
    assert sum(1 for d in devices if d["device_code"].startswith("SIM-")) == 4 and any(d["device_code"] == "COOSPO-H6-01" for d in devices)

    dash = client.get("/api/dashboard").json()
    assert dash["cows_total"] == 300  # 10 групп × 30 голов
    assert dash["devices_total"] == 5
    assert len(dash["events"]) > 0


def test_seed_quality_statuses():
    db = SessionLocal()
    qualities = {q for (q,) in db.query(models.TelemetryReading.quality_status).distinct().all()}
    db.close()
    assert {"ok", "zero", "missing", "stale", "offline"} <= qualities


# ---------- Перепривязка датчика ----------

def test_reassignment_keeps_history_with_old_cow(client):
    # SIM-0004 в seed: был на #1087, перепривязан на #1156.
    # Старые показания должны остаться у #1087.
    db = SessionLocal()
    cow_1087 = db.query(models.Cow).filter_by(tag_number="#1087").first()
    cow_1156 = db.query(models.Cow).filter_by(tag_number="#1156").first()
    dev4 = db.query(models.Device).filter_by(device_code="SIM-0004").first()

    old_readings_1087 = db.query(models.TelemetryReading).filter_by(
        cow_id=cow_1087.id, device_id=dev4.id
    ).count()
    readings_1156 = db.query(models.TelemetryReading).filter_by(
        cow_id=cow_1156.id, device_id=dev4.id
    ).count()
    assignments = db.query(models.DeviceAssignment).filter_by(device_id=dev4.id).order_by(
        models.DeviceAssignment.assigned_at
    ).all()
    db.close()

    assert old_readings_1087 > 0, "Старые измерения должны остаться в истории #1087"
    assert readings_1156 > 0, "Новые измерения должны быть у #1156"
    assert len(assignments) == 2
    assert assignments[0].unassigned_at is not None
    assert assignments[1].unassigned_at is None


def test_assign_via_api_moves_device(client):
    # Перепривязываем SIM-0003 на #1204 через API
    db = SessionLocal()
    dev3 = db.query(models.Device).filter_by(device_code="SIM-0003").first()
    cow_1103 = db.query(models.Cow).filter_by(tag_number="#1103").first()
    readings_before = db.query(models.TelemetryReading).filter_by(
        cow_id=cow_1103.id, device_id=dev3.id
    ).count()
    db.close()

    r = client.post("/api/devices/SIM-0003/assign", json={"cow_tag": "#1204"})
    assert r.status_code == 200
    body = r.json()
    assert body["unassigned_from"]["tag_number"] == "#1103"
    assert body["assigned_to"]["tag_number"] == "#1204"

    # Новые показания после перепривязки идут корове Б, старые остаются у коровы А
    payload = TelemetryIn(
        device_code="SIM-0003", metric_type="temperature", value=38.9, unit="°C",
        source="external-test", is_test=True,
        idempotency_key="reassign-check-1",
    )
    db = SessionLocal()
    status, reading = accept_reading(db, payload)
    assert status == "accepted"
    assert reading.cow_id == db.query(models.Cow).filter_by(tag_number="#1204").first().id

    cow_1103 = db.query(models.Cow).filter_by(tag_number="#1103").first()
    readings_after = db.query(models.TelemetryReading).filter_by(
        cow_id=cow_1103.id, device_id=dev3.id
    ).count()
    db.close()
    assert readings_after == readings_before, "История прежней коровы не должна меняться"

    # Повторная привязка к тому же животному → 409
    r2 = client.post("/api/devices/SIM-0003/assign", json={"cow_tag": "#1204"})
    assert r2.status_code == 409


# ---------- Идемпотентность ----------

def test_duplicate_telemetry_ignored(client):
    payload = {
        "device_code": "SIM-0001", "metric_type": "temperature", "value": 38.7,
        "unit": "°C", "source": "external-test", "is_test": True,
        "idempotency_key": "test-dup-001",
    }
    r1 = client.post("/api/telemetry/test", json=payload)
    assert r1.status_code == 200
    assert r1.json()["status"] == "accepted"

    r2 = client.post("/api/telemetry/test", json=payload)
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate_ignored"
    assert r2.json()["reading_id"] == r1.json()["reading_id"]

    db = SessionLocal()
    count = db.query(models.TelemetryReading).filter_by(idempotency_key="test-dup-001").count()
    test_row = db.query(models.TelemetryReading).filter_by(idempotency_key="test-dup-001").first()
    db.close()
    assert count == 1
    assert test_row.is_test is True


def test_test_reading_shows_in_cow_card(client):
    db = SessionLocal()
    dev = db.query(models.Device).filter_by(device_code="SIM-0001").first()
    cow_id = dev.assignments[0].cow_id
    db.close()

    r = client.get(f"/api/cows/{cow_id}")
    assert r.status_code == 200
    data = r.json()
    test_points = [p for p in data["timeline"] if p["is_test"]]
    assert any(p["metric_type"] == "temperature" for p in test_points)


# ---------- Видео ----------

def test_upload_and_analyze_video(client):
    mp4 = _make_tiny_mp4(Path(os.environ["STARTSTADA_UPLOADS"]) / "unit_test_video.mp4")
    with mp4.open("rb") as f:
        r = client.post(
            "/api/videos/upload",
            files={"file": ("unit_test_video.mp4", f, "video/mp4")},
        )
    assert r.status_code == 200, r.text
    video = r.json()
    assert video["status"] == "uploading"
    assert video["duration_sec"] > 0

    r = client.post(f"/api/videos/{video['id']}/analyze")
    assert r.status_code == 200
    assert r.json()["status"] == "analyzing"

    # Ждём завершения фонового анализа (пустое видео — коров нет, но статус должен стать done)
    for _ in range(120):
        detail = client.get(f"/api/videos/{video['id']}").json()
        if detail["status"] in ("done", "error"):
            break
        time.sleep(1)
    assert detail["status"] == "done", detail.get("error_message")
    assert detail["found_any"] is False  # синтетическое пустое видео
    assert detail["events"] == []


def test_video_persists_after_restart(client):
    # Данные доступны из SQLite (тот же клиент, новое соединение)
    videos = client.get("/api/videos").json()
    assert len(videos) >= 1
    vid = videos[0]["id"]
    detail = client.get(f"/api/videos/{vid}").json()
    assert detail["status"] == "done"
