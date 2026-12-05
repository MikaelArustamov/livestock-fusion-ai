"""API ИИ-агента-ветеринара: диалог с tool calling, история, очистка контекста."""
import json

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..database import SessionLocal
from ..models import AgentMessage
from ..vet_agent import run_agent

router = APIRouter(prefix="/api/agent", tags=["agent"])


class ChatContext(BaseModel):
    page: str | None = None
    cow_id: int | None = None
    group_id: int | None = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=1000)
    cow_id: int | None = None
    group_id: int | None = None
    mode: str = Field("chat", pattern="^(chat|weekly_report)$")
    context: ChatContext = Field(default_factory=ChatContext)
    history: list[dict] = Field(default_factory=list)


def _session_key(payload: ChatRequest) -> str:
    # Единая сквозная сессия: переписка не теряется при переходах между экранами
    return "global"


def _save(session_key: str, role: str, content: str, meta: dict) -> None:
    db = SessionLocal()
    try:
        db.add(AgentMessage(
            session_key=session_key, role=role, content=content,
            meta_json=json.dumps(meta, ensure_ascii=False),
        ))
        db.commit()
    finally:
        db.close()


def _serialize(m: AgentMessage) -> dict:
    meta = {}
    try:
        meta = json.loads(m.meta_json or "{}")
    except json.JSONDecodeError:
        pass
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "meta": meta,
        "created_at": m.created_at.isoformat(),
    }


@router.post("/chat")
def agent_chat(payload: ChatRequest):
    key = _session_key(payload)
    history = [{"role": t["role"], "content": t["content"]}
               for t in payload.history[-6:]]

    _save(key, "user", payload.message, {"mode": payload.mode})

    result = run_agent(
        cow_id=payload.cow_id,
        group_id=payload.group_id,
        message=payload.message,
        mode=payload.mode,
        history=history,
        context=payload.context.model_dump(),
    )

    meta = {
        "report_card": result.get("report_card"),
        "tools_used": result.get("tools_used", []),
        "sources": result.get("sources", []),
        "engine": result.get("engine"),
        "mode": payload.mode,
    }
    _save(key, "assistant", result["reply_markdown"], meta)

    return {
        "reply_markdown": result["reply_markdown"],
        "report_card": result.get("report_card"),
        "tools_used": result["tools_used"],
        "sources": result["sources"],
        "engine": result["engine"],
    }


@router.get("/history")
def agent_history(cow_id: int | None = Query(None), group_id: int | None = Query(None),
                  limit: int = Query(50, le=100)):
    # Единая глобальная сессия по умолчанию
    key = f"cow:{cow_id}" if cow_id else f"group:{group_id}" if group_id else "global"
    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentMessage)
            .where(AgentMessage.session_key == key)
            .order_by(AgentMessage.id.desc())
            .limit(limit)
        ).all()
        return [_serialize(m) for m in reversed(rows)]
    finally:
        db.close()


@router.delete("/history")
def clear_history(cow_id: int | None = Query(None), group_id: int | None = Query(None)):
    key = f"cow:{cow_id}" if cow_id else f"group:{group_id}" if group_id else "global"
    db = SessionLocal()
    try:
        n = db.query(AgentMessage).filter(AgentMessage.session_key == key).delete()
        db.commit()
        return {"status": "cleared", "deleted": n}
    finally:
        db.close()
