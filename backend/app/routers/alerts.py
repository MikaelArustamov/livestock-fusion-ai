"""Роутер алертов и ИИ-ассистента: CRUD, SSE-поток, broadcast, assistant/ask, pipeline/status."""
import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Alert, Cow, TelemetryReading

log = logging.getLogger("alerts")

router = APIRouter(prefix="/api", tags=["alerts"])

# активные SSE-подписки браузеров
_sse_queues: set[asyncio.Queue] = set()


class HistoryTurn(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., max_length=2000)


class AskRequest(BaseModel):
    cow_id: int
    question: str = Field(..., min_length=3, max_length=500)
    history: list[HistoryTurn] = Field(default_factory=list)


def _alert_to_dict(a: Alert) -> dict:
    return {
        "id": a.id,
        "cow_id": a.cow_id,
        "anomaly_type": a.anomaly_type,
        "severity": a.severity,
        "title": a.title,
        "summary": a.summary,
        "probable_cause": a.probable_cause,
        "recommended_actions": json.loads(a.recommended_actions_json or "[]"),
        "protocol_source": a.protocol_source,
        "raw_metrics": json.loads(a.raw_metrics_json or "{}"),
        "llm_mode": a.llm_mode,
        "is_acknowledged": a.is_acknowledged,
        "created_at": a.created_at.isoformat(),
    }


# ---------- CRUD ----------

@router.get("/alerts")
def list_alerts(
    cow_id: int | None = Query(None),
    severity: str | None = Query(None, pattern="^(low|medium|high|critical)$"),
    unacknowledged_only: bool = Query(False),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
):
    q = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
    if cow_id is not None:
        q = q.where(Alert.cow_id == cow_id)
    if severity:
        q = q.where(Alert.severity == severity)
    if unacknowledged_only:
        q = q.where(Alert.is_acknowledged.is_(False))
    alerts = db.scalars(q).all()
    return [_alert_to_dict(a) for a in alerts]


@router.post("/alerts/{alert_id}/ack")
def acknowledge_alert(alert_id: int, db: Session = Depends(get_db)):
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Алерта не существует")
    alert.is_acknowledged = True
    db.commit()
    return {"status": "acknowledged", "id": alert_id}


# ---------- SSE ----------

@router.post("/internal/alerts/broadcast")
async def broadcast_alert(request: Request):
    """Внутренний эндпоинт для alert_dispatcher: разослать алерт всем SSE-клиентам."""
    alert = await request.json()
    delivered = 0
    for queue in list(_sse_queues):
        try:
            queue.put_nowait(alert)
            delivered += 1
        except Exception:  # noqa: BLE001
            _sse_queues.discard(queue)
    return {"status": "ok", "delivered": delivered}


@router.get("/alerts/stream")
async def alerts_stream(request: Request):
    """SSE-поток живых алертов для фронтенда."""
    queue: asyncio.Queue = asyncio.Queue()
    _sse_queues.add(queue)

    async def event_generator():
        try:
            # стартовое событие, чтобы клиент сразу открыл соединение
            yield f"data: {json.dumps({'type': 'connected'}, ensure_ascii=False)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    alert = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps({'type': 'alert', 'alert': alert}, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            _sse_queues.discard(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- ИИ-ассистент ----------

@router.post("/assistant/ask")
def assistant_ask(payload: AskRequest, db: Session = Depends(get_db)):
    """Вопрос зоотехника по конкретной корове: метрики + Qdrant + Groq (офлайн-fallback)."""
    cow = db.get(Cow, payload.cow_id)
    if cow is None:
        raise HTTPException(status_code=404, detail="Животное не найдено")

    readings = db.scalars(
        select(TelemetryReading)
        .where(TelemetryReading.cow_id == cow.id)
        .order_by(TelemetryReading.timestamp.desc())
        .limit(30)
    ).all()
    latest: dict[str, dict] = {}
    for r in readings:
        latest.setdefault(r.metric_type, {
            "value": r.value, "unit": r.unit, "quality": r.quality_status,
            "timestamp": r.timestamp.isoformat(),
        })

    anomalies = db.scalars(
        select(Alert).where(Alert.cow_id == cow.id).order_by(Alert.created_at.desc()).limit(3)
    ).all()

    metrics_text = "\n".join(
        f"- {metric}: {d['value']} {d['unit']} ({d['quality']}, {d['timestamp']})"
        for metric, d in latest.items()
    )
    history_text = "\n".join(f"- [{a.severity}] {a.title}: {a.summary[:200]}" for a in anomalies) or "- значимых инцидентов нет"

    from ml_pipeline.rag import _fill_missing, ask_llm, utc_now_iso  # noqa: PLC0415
    from ml_pipeline.vector_store import recall_incidents, search_protocols  # noqa: PLC0415

    protocols = search_protocols(f"{payload.question}. корова {cow.tag_number}", top_k=3)
    memory = recall_incidents(cow.id, query=payload.question, top_k=3)

    history = [{"role": t.role, "content": t.content} for t in payload.history[-6:]]

    prompt = (
        f"КОРОВА: {cow.tag_number} ({cow.name}), группа {cow.group_name}.\n"
        f"ПОСЛЕДНИЕ МЕТРИКИ:\n{metrics_text or '- данных нет'}\n\n"
        f"НЕДАВНИЕ АНОМАЛИИ:\n{history_text}\n\n"
        f"ВОПРОС ЗООТЕХНИКА: {payload.question}\n\n"
        f"ПРОТОКОЛЫ:\n" + "\n---\n".join(f"[{p['file']}]\n{p['text'][:700]}" for p in protocols) +
        (f"\n\nПАМЯТЬ ПО КОРОВЕ:\n" + "\n".join(f"- {m['summary']}" for m in memory) if memory else "")
    )

    answer = ask_llm(prompt, timeout=15.0, history=history)
    if answer:
        result = _fill_missing(answer, {"severity": "medium"})
        result["llm_mode"] = "groq_rag"
    else:
        best = protocols[0] if protocols else None
        actions = [line.strip().lstrip("0123456789.- ").strip()
                   for line in (best["text"].splitlines() if best else [])
                   if len(line.strip()) > 15 and line.strip()[0] in "123456789-"][:3] or \
                  ["Осмотреть животное", "Проверить показания датчика"]
        result = {
            "severity": "medium",
            "title": f"Ответ по корове {cow.tag_number}",
            "summary": (best["text"][:400] if best else
                        "Релевантный протокол не найден. Рекомендуется общий осмотр животного."),
            "probable_cause": (best["title"] if best else "нет данных"),
            "recommended_actions": actions,
            "protocol_source": (best or {}).get("file", "—"),
            "llm_mode": "offline_qdrant",
        }

    result.update({
        "cow_id": cow.id,
        "cow_tag": cow.tag_number,
        "question": payload.question,
        "generated_at": utc_now_iso(),
    })
    return result


# ---------- Симуляция сценариев для защиты (без физического датчика) ----------

_sim_lock = asyncio.Lock()


async def _push_readings(scenario: str, readings: list[dict]) -> dict:
    """Кормит показания напрямую в шину и приёмник телеметрии (как реальный датчик)."""
    import httpx

    from ml_pipeline.config import get_settings

    base = get_settings().backend_internal_url
    sent = 0
    async with httpx.AsyncClient(timeout=3.0) as client:
        for reading in readings:
            try:
                resp = await client.post(f"{base}/api/telemetry", json=reading)
                if resp.status_code == 200:
                    sent += 1
            except Exception as exc:  # noqa: BLE001
                log.warning("Симуляция: пакет не доставлен (%s)", exc)
            await asyncio.sleep(0.4)
    return {"status": "ok", "scenario": scenario, "readings_sent": sent}


@router.post("/simulate/{scenario}")
async def simulate_scenario(scenario: str):
    """Отправляет серию показаний от COOSPO-H6-01/#1042, провоцирующую конкретную аномалию.

    ML-воркер подхватит события из шины и запустит цепочку anomaly → RAG → SSE.
    """
    if not _sim_lock.locked():
        async with _sim_lock:
            pass

    now_iso = datetime.now(timezone.utc).isoformat()
    seq = int(time.time())
    base = {"device_code": "COOSPO-H6-01", "source": "demo_simulator", "quality_status": "ok", "is_test": False}

    def key(n: int) -> str:
        return f"sim-{scenario}-{seq}-{n}"

    if scenario == "tachycardia":
        readings = [
            {**base, "metric_type": "heart_rate", "value": float(v), "unit": "bpm",
             "timestamp": now_iso, "idempotency_key": key(i)}
            for i, v in enumerate((112, 116, 119, 122, 124), 1)
        ]
    elif scenario == "hyperthermia":
        readings = [
            {**base, "metric_type": "temperature", "value": 40.1, "unit": "°C",
             "timestamp": now_iso, "idempotency_key": key(1)},
            {**base, "metric_type": "heart_rate", "value": 108.0, "unit": "bpm",
             "timestamp": now_iso, "idempotency_key": key(2)},
            {**base, "metric_type": "heart_rate", "value": 112.0, "unit": "bpm",
             "timestamp": now_iso, "idempotency_key": key(3)},
        ]
    elif scenario == "fusion":
        readings = [
            {**base, "metric_type": "heart_rate", "value": 98.0, "unit": "bpm",
             "timestamp": now_iso, "idempotency_key": key(1)},
            {**base, "metric_type": "activity", "value": 8.0, "unit": "ед",
             "timestamp": now_iso, "idempotency_key": key(2)},
        ]
    else:
        raise HTTPException(status_code=404, detail=f"Неизвестный сценарий: {scenario}")

    asyncio.create_task(_push_readings(scenario, readings))
    return {"status": "started", "scenario": scenario, "readings": len(readings)}


# ---------- статус пайплайна ----------

@router.get("/pipeline/status")
def pipeline_status(db: Session = Depends(get_db)):
    from ml_pipeline.config import get_settings
    from ml_pipeline.event_bus import get_event_bus

    settings = get_settings()
    bus = get_event_bus()

    qdrant_docs = 0
    try:
        from ml_pipeline.vector_store import VET_COLLECTION, open_qdrant

        with open_qdrant() as client:
            if client.collection_exists(VET_COLLECTION):
                qdrant_docs = client.count(VET_COLLECTION, exact=True).count
    except Exception as exc:  # noqa: BLE001
        log.warning("Qdrant недоступен для статуса: %s", exc)

    active_alerts = db.query(Alert).filter(Alert.is_acknowledged.is_(False)).count()

    return {
        "event_bus_mode": bus.mode,
        "qdrant_docs_count": qdrant_docs,
        "llm_configured": bool(settings.llm_api_key),
        "llm_model": settings.llm_model,
        "active_alerts_count": active_alerts,
        "demo_mode": settings.demo_mode,
        "sse_clients": len(_sse_queues),
    }
