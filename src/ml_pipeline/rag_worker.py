"""RAG-воркер ИИ-ассистента: читает stream:anomalies, обогащает через Qdrant + Groq,
публикует готовые алерты в stream:alerts.

Запуск: uv run python ml-pipeline/rag_worker.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from ml_pipeline.config import get_settings  # noqa: E402
from ml_pipeline.event_bus import (  # noqa: E402
    STREAM_ALERTS,
    STREAM_ANOMALIES,
    StreamEvent,
    get_event_bus,
)
from ml_pipeline.rag import process_anomaly  # noqa: E402
from ml_pipeline.vector_store import bootstrap_knowledge_base  # noqa: E402

log = logging.getLogger("rag_worker")

GROUP = "rag-worker"


def cow_label(cow_id: int | None) -> tuple[str, str]:
    if not cow_id:
        return "", ""
    from backend.app.database import SessionLocal
    from backend.app.models import Cow

    db = SessionLocal()
    try:
        cow = db.get(Cow, cow_id)
        return (cow.tag_number, cow.name) if cow else ("", "")
    finally:
        db.close()


async def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    settings = get_settings()
    log.info("RAG-воркер: LLM=%s (%s), ключ %s",
             settings.llm_model, settings.llm_base_url,
             "задан" if settings.llm_api_key else "НЕ задан (офлайн-fallback)")

    kb = await asyncio.to_thread(bootstrap_knowledge_base)
    log.info("База знаний: проиндексировано %s, пропущено без изменений %s",
             kb["indexed"] or "—", kb["skipped"] or "—")

    bus = get_event_bus()
    log.info("Шина событий: режим %s", bus.mode)

    while True:
        events = await asyncio.to_thread(bus.read, GROUP, "worker-1", [STREAM_ANOMALIES], 10, 1500)
        for ev in events:
            try:
                tag, name = await asyncio.to_thread(cow_label, ev.cow_id)
                alert = await asyncio.to_thread(process_anomaly, ev.payload, tag, name)
                out = StreamEvent(
                    stream=STREAM_ALERTS,
                    source="rag-worker",
                    cow_id=ev.cow_id,
                    payload=alert,
                )
                await asyncio.to_thread(bus.publish, out)
                log.warning("АЛЕРТ [%s] корова %s: %s — %s",
                            alert["llm_mode"], tag or ev.cow_id, alert["title"], alert["severity"])
            except Exception as exc:  # noqa: BLE001
                log.exception("Ошибка обработки аномалии: %s", exc)
            finally:
                bus.ack(GROUP, ev)
        await asyncio.sleep(0.2)


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        log.info("Остановлено")
