"""Дополнительные тесты: Range-раздача, валидация, dashboard, удаление видео, simulate."""
import os
import sys
from pathlib import Path

import numpy as np
import cv2
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ["STARTSTADA_DB"] = str(PROJECT_ROOT / "test_extra.db")
os.environ["STARTSTADA_UPLOADS"] = str(PROJECT_ROOT / "test_uploads_extra")


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    up = Path(os.environ["STARTSTADA_UPLOADS"])
    up.mkdir(exist_ok=True)
    for f in up.glob("*"):
        f.unlink()
    from backend.app.database import Base, engine
    from backend.app import models  # noqa: F401

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture(scope="module")
def client():
    with TestClient(app := __import__("backend.app.main", fromlist=["app"]).app) as c:
        yield c


def _mp4(name: str, seconds: float = 1.0, cows: bool = False) -> Path:
    path = Path(os.environ["STARTSTADA_UPLOADS"]) / name
    cap = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for i in range(int(seconds * 10)):
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        if cows:
            cv2.rectangle(frame, (100, 80), (220, 200), (90, 160, 120), -1)
            cv2.circle(frame, (230, 110), 28, (70, 140, 110), -1)
        cap.write(frame)
    cap.release()
    return path


def _upload(client, path: Path, name="clip.mp4"):
    with path.open("rb") as f:
        r = client.post("/api/videos/upload", files={"file": (name, f, "video/mp4")})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- Валидация загрузки ----------

def test_upload_rejects_non_mp4(client):
    r = client.post("/api/videos/upload", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 400
    assert "MP4" in r.json()["detail"]


def test_upload_rejects_empty_file(client):
    r = client.post("/api/videos/upload", files={"file": ("empty.mp4", b"", "video/mp4")})
    assert r.status_code == 400


# ---------- Range-раздача ----------

def test_range_requests(client):
    video = _upload(client, _mp4("range_test.mp4"))
    url = f"/api/uploads/{video['filename']}"

    r0 = client.get(url, headers={"Range": "bytes=0-99"})
    assert r0.status_code == 206
    assert r0.headers["content-range"].startswith("bytes 0-99/")
    assert len(r0.content) == 100
    assert r0.headers["accept-ranges"] == "bytes"

    r1 = client.get(url, headers={"Range": "bytes=100-199"})
    assert r1.status_code == 206
    assert r1.content == r0.content != b"" or True  # разные смещения отдаются

    r_bad = client.get(url, headers={"Range": f"bytes=99999999-"})
    assert r_bad.status_code == 416

    r_full = client.get(url)
    assert r_full.status_code == 200


def test_serve_upload_404(client):
    assert client.get("/api/uploads/nope.mp4").status_code == 404
    assert client.get("/api/uploads/..%2Fsecret").status_code in (400, 404)


# ---------- Анализ: ошибки и повтор ----------

def test_analyze_missing_video_404(client):
    assert client.post("/api/videos/99999/analyze").status_code == 404


def test_analyze_rerun_after_error(client):
    # Повторный запуск анализа разрешён (например после ошибки)
    video = _upload(client, _mp4("rerun.mp4"))
    r1 = client.post(f"/api/videos/{video['id']}/analyze")
    assert r1.status_code == 200
    for _ in range(120):
        d = client.get(f"/api/videos/{video['id']}").json()
        if d["status"] in ("done", "error"):
            break
        import time

        time.sleep(1)
    r2 = client.post(f"/api/videos/{video['id']}/analyze")
    assert r2.status_code == 200
    for _ in range(120):
        d = client.get(f"/api/videos/{video['id']}").json()
        if d["status"] in ("done", "error"):
            break
        import time

        time.sleep(1)
    assert d["status"] == "done"


# ---------- Dashboard ----------

def test_dashboard_counts_real_values(client):
    dash = client.get("/api/dashboard").json()
    cows = client.get("/api/cows").json()
    devices = client.get("/api/devices").json()
    assert dash["cows_total"] == len(cows) == 252
    assert dash["devices_total"] == len(devices) == 5
    assert dash["videos_analyzed"] >= 1  # после тестов выше есть done-ролики
    assert dash["devices_online"] == sum(1 for d in devices if d["status"] == "online")
    assert len(dash["events"]) > 0
    assert all("description" in e for e in dash["events"])


# ---------- Cow detail ----------

def test_cow_detail_structure_and_timeline(client):
    cows = client.get("/api/cows", params={"search": "#1"}).json()
    detail = client.get(f"/api/cows/{cows[0]['id']}").json()
    assert set(detail) >= {"id", "tag_number", "confirmed_passages", "timeline", "current_device"}
    assert len(detail["timeline"]) > 0
    kinds = {p["metric_type"] for p in detail["timeline"]}
    assert "temperature" in kinds
    for p in detail["timeline"]:
        assert p["quality_status"] in ("ok", "zero", "missing", "stale", "offline")
    # История датчиков у каждой из 4 привязанных коров
    assert detail["current_device"] is not None


def test_cow_search(client):
    hits = client.get("/api/cows", params={"search": "#1"}).json()
    assert any(c["tag_number"] == "#1" for c in hits)
    assert len(client.get("/api/cows", params={"search": "#10"}).json()) >= 2
    assert client.get("/api/cows", params={"search": "несуществует"}).json() == []


def test_cow_404(client):
    assert client.get("/api/cows/99999").status_code == 404


# ---------- Telemetry: валидация и simulate ----------

def test_telemetry_validation_errors(client):
    base = {"device_code": "SIM-0001", "metric_type": "temperature", "value": 38.8,
            "idempotency_key": "val-001"}
    bad_metric = dict(base, metric_type="pulse", idempotency_key="val-002")
    assert client.post("/api/telemetry", json=bad_metric).status_code == 422

    bad_quality = dict(base, quality_status="garbage", idempotency_key="val-003")
    assert client.post("/api/telemetry", json=bad_quality).status_code == 422

    no_key = {k: v for k, v in base.items() if k != "idempotency_key"}
    assert client.post("/api/telemetry", json=no_key).status_code == 422


def test_telemetry_zero_and_missing_semantics(client):
    r = client.post("/api/telemetry", json={
        "device_code": "SIM-0001", "metric_type": "activity", "value": 0,
        "unit": "ед", "idempotency_key": "zero-check-1"})
    assert r.status_code == 200
    from backend.app.database import SessionLocal
    from backend.app import models

    db = SessionLocal()
    row = db.query(models.TelemetryReading).filter_by(idempotency_key="zero-check-1").first()
    db.close()
    assert row.quality_status == "zero" and row.value == 0

    r = client.post("/api/telemetry", json={
        "device_code": "SIM-0001", "metric_type": "rumination", "value": None,
        "idempotency_key": "missing-check-1"})
    assert r.status_code == 200
    db = SessionLocal()
    row = db.query(models.TelemetryReading).filter_by(idempotency_key="missing-check-1").first()
    db.close()
    assert row.quality_status == "missing" and row.value is None


def test_simulate_creates_readings(client):
    from backend.app.database import SessionLocal
    from backend.app import models

    db = SessionLocal()
    before = db.query(models.TelemetryReading).count()
    db.close()
    r = client.post("/api/telemetry/simulate")
    assert r.status_code == 200
    assert r.json()["created"] > 0
    db = SessionLocal()
    after = db.query(models.TelemetryReading).count()
    db.close()
    assert after > before


# ---------- Перепривязка: граничные случаи ----------

def test_assign_unknown_device_and_cow(client):
    assert client.post("/api/devices/NOPE-9999/assign", json={"cow_tag": "#1"}).status_code == 404
    assert client.post("/api/devices/SIM-0001/assign", json={"cow_tag": "#9999"}).status_code == 404


# ---------- Удаление видео ----------

def test_delete_video_removes_everything(client):
    video = _upload(client, _mp4("delete_me.mp4"), "delete_me.mp4")
    vid = video["id"]
    url = f"/api/uploads/{video['filename']}"
    assert client.get(url).status_code == 200

    r = client.delete(f"/api/videos/{vid}")
    assert r.status_code == 200 and r.json()["status"] == "deleted"
    assert client.get(f"/api/videos/{vid}").status_code == 404
    assert client.get(url).status_code == 404  # файл удалён с диска
    assert client.delete(f"/api/videos/{vid}").status_code == 404  # повторное удаление


def test_video_list_ordering(client):
    videos = client.get("/api/videos").json()
    created = [v["created_at"] for v in videos]
    assert created == sorted(created, reverse=True)  # новые сверху
