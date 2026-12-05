"""Группы и надои: атрибуция недобора молока по группам."""
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Cow, CowGroup, CowWeeklyMetrics
from ml_pipeline.milk_attribution import attribute_group

log = logging.getLogger("groups")
router = APIRouter(prefix="/api/groups", tags=["groups"])


def _deficit(g: CowGroup) -> float:
    return max(0.0, round(g.weekly_plan_liters - g.weekly_actual_liters, 1))


def _deficit_pct(g: CowGroup) -> float:
    if g.weekly_plan_liters <= 0:
        return 0.0
    return round((g.weekly_actual_liters - g.weekly_plan_liters) / g.weekly_plan_liters * 100, 1)


def _status(g: CowGroup) -> str:
    d = -_deficit_pct(g)
    if d > 5:
        return "critical"
    if d >= 2:
        return "warning"
    return "normal"


def _metrics_for_group(db: Session, group_id: int) -> list[dict]:
    rows = db.execute(
        select(CowWeeklyMetrics, Cow)
        .join(Cow, Cow.id == CowWeeklyMetrics.cow_id)
        .where(CowWeeklyMetrics.group_id == group_id)
    ).all()
    out = []
    for m, cow in rows:
        out.append({
            "cow_id": cow.id, "tag_number": cow.tag_number, "name": cow.name,
            "avg_lying_hours": m.avg_lying_hours, "lameness_score": m.lameness_score,
            "lameness_days": m.lameness_days, "feed_visits_delta_pct": m.feed_visits_delta_pct,
            "avg_temp_c": m.avg_temp_c, "max_temp_c": m.max_temp_c,
            "avg_hr_bpm": m.avg_hr_bpm, "tachycardia_episodes": m.tachycardia_episodes,
            "activity_delta_pct": m.activity_delta_pct,
        })
    return out


@router.get("")
def list_groups(db: Session = Depends(get_db)):
    groups = db.scalars(select(CowGroup).order_by(CowGroup.id)).all()
    result = []
    for g in groups:
        metrics = _metrics_for_group(db, g.id)
        flagged = attribute_group(metrics, _deficit(g))
        deficit = _deficit(g)
        result.append({
            "id": g.id,
            "name": g.name,
            "cow_count": g.cow_count,
            "weekly_plan_liters": g.weekly_plan_liters,
            "weekly_actual_liters": g.weekly_actual_liters,
            "deficit_liters": deficit,
            "deficit_pct": _deficit_pct(g),
            "status": _status(g),
            "flagged_cows_count": len(flagged),
            "week_label": g.week_label,
        })
    return result


def _ai_summary(group: CowGroup, culprits) -> dict:
    """ИИ-саммари по группе: RAG + Groq, всегда с быстрым детерминированным фолбэком."""
    deficit = _deficit(group)
    deficit_pct = _deficit_pct(group)
    top = culprits[:3]
    top_line = "; ".join(
        f"{c['tag_number']} — {c['suspected_cause']} (~{c['estimated_loss_liters']} л, {c['contribution_pct']}%)"
        for c in top
    )
    fallback = {
        "summary": (
            f"Недобор {deficit} л ({abs(deficit_pct)}%) объясняется {len(culprits)} животными "
            f"с подтверждёнными аномалиями CV и биометрии. Основной вклад: {top_line}. "
            f"Рекомендован осмотр в течение суток."
        ),
        "priority_actions": [
            f"Осмотреть {culprits[0]['tag_number']} ({culprits[0]['suspected_cause']}) — вклад {culprits[0]['contribution_pct']}%",
            f"Осмотреть {', '.join(c['tag_number'] for c in culprits[1:3])}" if len(culprits) > 1 else "Контрольный осмотр стада",
            "Проверить кормовой стол и раздачу в секторе группы",
        ],
        "source_doc": "05_sensor_fusion_protocols.md",
    }

    try:
        from ml_pipeline.rag import ask_llm
        from ml_pipeline.vector_store import search_protocols

        protocols = search_protocols(
            f"недобор молока группа хромота мастит тахикардия лежание кормовый стол",
            top_k=2,
        )
        prompt = (
            f"ПРОИЗВОДСТВЕННАЯ ГРУППА: {group.name} ({group.cow_count} коров).\n"
            f"План надоя за неделю: {group.weekly_plan_liters} л, факт: {group.weekly_actual_liters} л, "
            f"недобор: {deficit} л ({deficit_pct}%).\n"
            f"РАНЖИРОВАННЫЕ ВИНОВНИКИ (модель атрибуции):\n" +
            "\n".join(
                f"- {c['tag_number']}: {c['suspected_cause']}, оценка потерь {c['estimated_loss_liters']} л "
                f"({c['contribution_pct']}%), находки: {'; '.join(c['cv_findings'] + c['biometric_findings'])}"
                for c in culprits[:5]
            ) +
            "\n\nДай краткий вывод ветеринара по группе."
        )
        answer = ask_llm(prompt, timeout=12.0)
        if answer:
            return {
                "summary": str(answer.get("summary", fallback["summary"])),
                "priority_actions": [str(x) for x in answer.get("recommended_actions", fallback["priority_actions"])][:4],
                "source_doc": str(answer.get("protocol_source", fallback["source_doc"])),
                "llm_mode": "groq_rag",
            }
    except Exception as exc:  # noqa: BLE001
        log.warning("ai_summary офлайн: %s", exc)

    fallback["llm_mode"] = "offline_qdrant"
    return fallback


@router.get("/{group_id}")
def group_detail(group_id: int, db: Session = Depends(get_db)):
    g = db.get(CowGroup, group_id)
    if g is None:
        raise HTTPException(status_code=404, detail="Группа не найдена")

    metrics = _metrics_for_group(db, g.id)
    deficit = _deficit(g)
    culprits = attribute_group(metrics, deficit)

    culprits_out = []
    for c in culprits:
        m = next(mm for mm in metrics if mm["cow_id"] == c.cow_id)
        culprits_out.append({
            "cow_id": c.cow_id,
            "tag_number": c.tag_number,
            "name": c.name,
            "estimated_loss_liters": c.estimated_loss_liters,
            "contribution_pct": c.contribution_pct,
            "risk_score": c.risk_score,
            "suspected_cause": c.suspected_cause,
            "cv_findings": c.cv_findings,
            "biometric_findings": c.biometric_findings,
            "metrics": {k: v for k, v in m.items() if k not in ("cow_id", "tag_number", "name")},
        })

    healthy = g.cow_count - len(culprits_out)
    return {
        "id": g.id,
        "name": g.name,
        "cow_count": g.cow_count,
        "week_label": g.week_label,
        "weekly_plan_liters": g.weekly_plan_liters,
        "weekly_actual_liters": g.weekly_actual_liters,
        "deficit_liters": deficit,
        "deficit_pct": _deficit_pct(g),
        "status": _status(g),
        "culprits": culprits_out,
        "healthy_count": max(0, healthy),
        "ai_summary": _ai_summary(g, culprits_out or []),
    }


class YieldUpdate(BaseModel):
    weekly_actual_liters: float = Field(..., ge=0, le=100000)


@router.patch("/{group_id}/yield")
def update_yield(group_id: int, payload: YieldUpdate, db: Session = Depends(get_db)):
    g = db.get(CowGroup, group_id)
    if g is None:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    g.weekly_actual_liters = payload.weekly_actual_liters
    db.commit()
    return group_detail(group_id, db)
