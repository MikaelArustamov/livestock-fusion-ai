"""Тесты Фазы 8: индексация Qdrant без дублей, сквозной прогон anomaly → Qdrant → RAG → SQLite Alert."""
import os
import sys
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ["STARTSTADA_DB"] = str(PROJECT_ROOT / "test_phase8.db")

from ml_pipeline.config import get_settings  # noqa: E402
from ml_pipeline.event_bus import STREAM_ALERTS, STREAM_ANOMALIES, EventBus, StreamEvent  # noqa: E402
from ml_pipeline.rag import process_anomaly  # noqa: E402
from ml_pipeline.vector_store import (  # noqa: E402
    bootstrap_knowledge_base,
    recall_incidents,
    remember_incident,
    search_protocols,
)


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    from backend.app.database import Base, engine
    from backend.app import models  # noqa: F401

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    # минимальный seed: корова #1042
    from backend.app.database import SessionLocal
    from backend.app.models import Cow

    db = SessionLocal()
    if not db.query(Cow).filter_by(tag_number="#1042").first():
        db.add(Cow(tag_number="#1042", name="Зорька", group_name="Дойная группа"))
        db.commit()
    db.close()
    yield


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from backend.app.main import app

    with TestClient(app) as c:
        yield c


ANOMALY = {
    "anomaly_type": "tachycardia_stress_estrus",
    "severity": "high",
    "cow_id": None,  # подставим в тестах
    "rule": "Средний пульс 118 bpm за окно (z=8.7, рост +6 bpm)",
    "features": {"hr_mean": 118.0, "hr_max": 122, "hr_min": 114, "hr_std": 2.8,
                 "hr_delta": 6, "hr_zscore": 8.7, "temp_latest": None,
                 "activity_mean": None, "rumination_mean": None,
                 "seconds_since_last_packet": 2.0, "cv_passages_window": 0,
                 "cv_zone_stall_flag": 0.0},
    "z_score": 8.7,
    "ml_anomaly_score": -0.02,
    "ml_is_anomaly": True,
    "detected_at": "2026-12-04T12:00:00+00:00",
}


# ---------- Qdrant: индексация без дублей ----------

def test_kb_index_no_duplicates_on_rerun():
    first = bootstrap_knowledge_base()  # возможно, база уже проиндексирована раньше
    total_first = _count_vet_points()
    assert total_first >= 12, "чанки протоколов должны быть в базе"

    second = bootstrap_knowledge_base()
    assert second["indexed"] == [], "неизменённые файлы не должны переиндексироваться"
    assert len(second["skipped"]) == 6
    assert _count_vet_points() == total_first, "появились дубли после повторного запуска"


def _count_vet_points() -> int:
    from ml_pipeline.vector_store import VET_COLLECTION, open_qdrant

    with open_qdrant() as client:
        return client.count(VET_COLLECTION, exact=True).count


def test_search_returns_relevant_protocol():
    hits = search_protocols("у коровы пульс 125 ударов в минуту, тахикардия", top_k=3)
    assert hits and hits[0]["score"] > 0.5
    assert any("tachycardia" in h["file"] for h in hits)


def test_cow_memory_write_and_recall():
    remember_incident(42, "tachycardia_stress_estrus", "high",
                      "Тахикардия 118 bpm 04.12, причина — перегруппировка стада")
    hits = recall_incidents(42, query="тахикардия пульс")
    assert hits and any("118" in h["summary"] for h in hits)
    # фильтр по cow_id: чужая память не читается
    assert recall_incidents(999, query="тахикардия") == []


# ---------- RAG: process_anomaly ----------

def test_process_anomaly_produces_valid_alert():
    anomaly = dict(ANOMALY, cow_id=1)
    alert = process_anomaly(anomaly, "#1042", "Зорька")

    assert alert["severity"] in ("low", "medium", "high", "critical")
    assert alert["title"] and alert["summary"]
    assert isinstance(alert["recommended_actions"], list) and 1 <= len(alert["recommended_actions"]) <= 3
    assert alert["llm_mode"] in ("groq_rag", "offline_qdrant")
    assert alert["anomaly_type"] == "tachycardia_stress_estrus"
    assert alert["cow_id"] == 1
    # RAG нашёл протокол
    if alert["llm_mode"] == "offline_qdrant":
        assert "tachycardia" in alert["protocol_source"] or alert["protocol_source"] != "—"


def test_rag_offline_fallback_valid_without_llm(monkeypatch):
    from ml_pipeline import rag

    monkeypatch.setattr(rag, "ask_llm", lambda *a, **kw: None)  # LLM недоступен
    alert = rag.process_anomaly(dict(ANOMALY, cow_id=1), "#1042", "Зорька")
    assert alert["llm_mode"] == "offline_qdrant"
    assert alert["summary"] and alert["recommended_actions"]


def test_rag_writes_cow_memory():
    process_anomaly(dict(ANOMALY, cow_id=1), "#1042", "Зорька")
    memory = recall_incidents(1, query="тахикардия пульс")
    assert memory, "инцидент не записан в cow_memory"


# ---------- Сквозной прогон: шина → RAG → dispatcher → SQLite ----------

def test_end_to_end_anomaly_to_sqlite_alert(client):
    marker = f"e2e-{time.time()}"

    def read_until(stream, group, predicate, max_batches=40):
        """Читает поток пачками (пропуская бэклог группы), пока не найдёт нужное событие."""
        found = []
        for _ in range(max_batches):
            events = bus.read(group=group, consumer="c", streams=[stream], count=50, block_ms=300)
            if not events:
                break
            for ev in events:
                if predicate(ev.payload):
                    found.append(ev)
                bus.ack(group, ev)
            if found:
                return found
        return found

    # 1. Публикуем аномалию в шину (как это делает anomaly_worker)
    bus = EventBus(get_settings().redis_url, db_factory=_db_factory)
    anomaly = dict(ANOMALY, cow_id=1)
    anomaly["marker"] = marker
    bus.publish(StreamEvent(stream=STREAM_ANOMALIES, source="anomaly-worker", cow_id=1, payload=anomaly))

    # 2. Как rag_worker: читаем, обогащаем, публикуем алерт
    group_rag = f"test-rag-{time.time()}"
    ours = read_until(STREAM_ANOMALIES, group_rag, lambda p: p.get("marker") == marker)
    assert ours, "аномалия не прочитана из шины"
    alert = process_anomaly(ours[0].payload, "#1042", "Зорька")
    alert["marker"] = marker
    bus.publish(StreamEvent(stream=STREAM_ALERTS, source="rag-worker", cow_id=1, payload=alert))

    # 3. Как alert_dispatcher: читаем, сохраняем в SQLite
    group_disp = f"test-disp-{time.time()}"
    ours_alerts = read_until(STREAM_ALERTS, group_disp, lambda p: p.get("marker") == marker)
    assert ours_alerts
    from ml_pipeline.alert_dispatcher import save_alert

    alert_id = save_alert(ours_alerts[0].payload)
    assert alert_id > 0

    # 4. Алерт виден через API
    rows = client.get("/api/alerts", params={"cow_id": 1}).json()
    match = [r for r in rows if r["id"] == alert_id]
    assert match
    assert match[0]["title"] and match[0]["llm_mode"] in ("groq_rag", "offline_qdrant")
    assert match[0]["is_acknowledged"] is False

    # 5. Ack
    r = client.post(f"/api/alerts/{alert_id}/ack")
    assert r.status_code == 200
    rows = client.get("/api/alerts", params={"cow_id": 1, "unacknowledged_only": True}).json()
    assert not [r for r in rows if r["id"] == alert_id]


def _db_factory():
    from backend.app.database import SessionLocal

    return SessionLocal()


# ---------- API алертов ----------

def test_alerts_api_filters(client):
    r = client.get("/api/alerts", params={"severity": "critical"})
    assert r.status_code == 200
    assert all(a["severity"] == "critical" for a in r.json())
    r = client.get("/api/alerts", params={"cow_id": 99999})
    assert r.json() == []


def test_broadcast_endpoint(client):
    r = client.post("/api/internal/alerts/broadcast", json={"title": "тест", "severity": "low"})
    assert r.status_code == 200
    assert "delivered" in r.json()


def test_pipeline_status(client):
    r = client.get("/api/pipeline/status")
    assert r.status_code == 200
    data = r.json()
    assert data["event_bus_mode"] in ("redis", "sqlite")
    assert isinstance(data["llm_configured"], bool)
    assert data["qdrant_docs_count"] > 0
    assert isinstance(data["active_alerts_count"], int)


def test_assistant_ask(client):
    r = client.post("/api/assistant/ask", json={"cow_id": 1, "question": "Оцени текущий риск по корове"})
    assert r.status_code == 200
    data = r.json()
    assert data["cow_tag"] == "#1042"
    assert data["summary"]
    assert data["llm_mode"] in ("groq_rag", "offline_qdrant")
    assert data["recommended_actions"]
