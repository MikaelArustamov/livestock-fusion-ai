"""Диспетчер алертов «СтартСтада»: stream:alerts → SQLite Alert + SSE broadcast в браузер.

Запуск: uv run python ml-pipeline/alert_dispatcher.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from ml_pipeline.event_bus import STREAM_ALERTS, get_event_bus  # noqa: E402

log = logging.getLogger("alert_dispatcher")

GROUP = "alert-dispatcher"


def save_alert(alert: dict) -> int:
    """Сохраняет алерт в таблицу Alert. Возвращает id."""
    from backend.app.database import SessionLocal
    from backend.app.models import Alert

    db = SessionLocal()
    try:
        row = Alert(
            cow_id=alert.get("cow_id"),
            anomaly_type=alert.get("anomaly_type", "unknown"),
            severity=alert.get("severity", "medium"),
            title=alert.get("title", ""),
            summary=alert.get("summary", ""),
            probable_cause=alert.get("probable_cause", ""),
            recommended_actions_json=json.dumps(alert.get("recommended_actions", []), ensure_ascii=False),
            protocol_source=alert.get("protocol_source", ""),
            raw_metrics_json=json.dumps(alert.get("raw_metrics", {}), ensure_ascii=False),
            llm_mode=alert.get("llm_mode", "offline_qdrant"),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id
    finally:
        db.close()


def broadcast_to_backend(alert: dict) -> int:
    """POST на внутренний broadcast → FastAPI разошлёт по SSE всем браузерам."""
    import httpx

    from ml_pipeline.config import get_settings

    url = f"{get_settings().backend_internal_url}/api/internal/alerts/broadcast"
    try:
        resp = httpx.post(url, json=alert, timeout=3.0)
        if resp.status_code == 200:
            delivered = resp.json().get("delivered", 0)
            log.info("SSE broadcast: доставлено %d клиентам", delivered)
            return delivered
        log.warning("Broadcast ответил %s: %s", resp.status_code, resp.text[:150])
    except Exception as exc:  # noqa: BLE001
        log.warning("Broadcast недоступен (%s) — алерт всё равно сохранён в БД", exc)
    return 0


def cow_tag(cow_id: int | None) -> str:
    if not cow_id:
        return ""
    from backend.app.database import SessionLocal
    from backend.app.models import Cow

    db = SessionLocal()
    try:
        cow = db.get(Cow, cow_id)
        return cow.tag_number if cow else ""
    finally:
        db.close()


async def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    from ml_pipeline.config import get_settings

    log.info("Диспетчер алертов: backend=%s", get_settings().backend_internal_url)

    bus = get_event_bus()
    log.info("Шина событий: режим %s", bus.mode)

    while True:
        events = await asyncio.to_thread(bus.read, GROUP, "worker-1", [STREAM_ALERTS], 10, 1500)
        for ev in events:
            try:
                alert = ev.payload
                alert_id = await asyncio.to_thread(save_alert, alert)
                broadcast_to_backend(alert)
                log.warning("АЛЕРТ #%s [%s] %s сохранён и разослан",
                            alert_id, alert.get("severity"), alert.get("title"))
            except Exception as exc:  # noqa: BLE001
                log.exception("Ошибка диспетчеризации алерта: %s", exc)
            finally:
                bus.ack(GROUP, ev)
        await asyncio.sleep(0.2)


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        log.info("Остановлено")
