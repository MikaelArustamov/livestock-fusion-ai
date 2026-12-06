"""ИИ-агент-ветеринар «СтартСтада» с вызовом инструментов (Tool Calling).

Цикл: OpenAI-совместимый tools/tool_calls (максимум 3 итерации, таймаут 12 с).
Инструменты читают реальные данные из SQLite и Qdrant. Если LLM недоступен —
детерминированный отчёт всё равно собирается локально (offline_fallback).

Отчёты — поддержка принятия решений для осмотра, не ветеринарный диагноз.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from pathlib import Path

from ml_pipeline.config import get_settings

log = logging.getLogger("vet_agent")

AGENT_SYSTEM_PROMPT = """
Ты — живой помощник ветеринара на молочной ферме «СтартСтада».
Видишь данные датчиков, видеоаналитики и регламентов через инструменты.

СТИЛЬ: коротко, живо, по-человечески. Никаких канцеляризмов и технических терминов
(никогда не называй функции, таблицы, поля, JSON, SQL — говори просто «данные датчиков», «видео»).

СТРУКТУРА ОТВЕТА:
1) Главный вывод — 1-2 предложения.
2) Факты по видео и стаду — 2-4 коротких пункта, каждый с номером коровы (#12)
   и точным таймкодом в формате ММ:СС, если речь о видео (например: «#12 в 00:07 — начало хромоты»).
3) Что проверить при осмотре — 1-2 конкретных шага (поддержка решений, не диагноз).

ПРАВИЛА:
- Только реальные цифры из инструментов. Ничего не выдумывай.
- Если просят «возьми любую корову», «кого смотреть» — сам выбери самую проблемную по данным.
- Если передан контекст открытого видео — используй его метрики и таймкоды аномалий.
- Номер коровы всегда с решёткой: #12.
"""

TOOLS_SPEC = [
    {
        "type": "function",
        "function": {
            "name": "get_cow_weekly_report_data",
            "description": "7-дневный профиль коровы: CV-метрики (лежание, хромота, кормовой стол), биометрия (пульс, температура, активность) и вклад в недобор молока группы.",
            "parameters": {
                "type": "object",
                "properties": {"cow_id": {"type": "string", "description": "ID коровы"}},
                "required": ["cow_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_cow_alerts_history",
            "description": "История алертов по корове за последние N дней: время, severity, триггер, статус ack.",
            "parameters": {
                "type": "object",
                "properties": {
                    "cow_id": {"type": "string"},
                    "days": {"type": "integer", "description": "период в днях, по умолчанию 7"},
                },
                "required": ["cow_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_group_summary",
            "description": "План/факт надоя производственной группы и список коров-виновников недобора.",
            "parameters": {
                "type": "object",
                "properties": {"group_id": {"type": "integer"}},
                "required": ["group_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_video_analysis_context",
            "description": "Результаты CV-анализа текущего видео: коровы в кадре, походка (1-3), изгиб спины, BCS, жвачка, изоляция, зоны, самодиагностика камеры и точные таймкоды аномалий.",
            "parameters": {
                "type": "object",
                "properties": {"video_id": {"type": "string"}},
                "required": ["video_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_vet_protocols",
            "description": "Поиск по ветеринарным регламентам: релевантные фрагменты и файлы-источники.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_herd_overview",
            "description": "Сводка по всему стаду: сколько голов, группы с недобором молока, коровы с активными алертами и аномалиями. Используй, когда просят «кого смотреть», «разбери любую корову», «что по стаду».",
            "parameters": {
                "type": "object",
                "properties": {
                    "only_problematic": {"type": "boolean", "description": "только проблемные коровы"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_cows",
            "description": "Поиск коров: по части номера или клички, по группе, по симптому (хромота, лежание, температура, пульс, корм) или по статусу (critical, warning, normal).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "group_id": {"type": "integer"},
                    "symptom": {"type": "string"},
                    "status": {"type": "string"},
                },
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Инструменты (реальные данные)
# ---------------------------------------------------------------------------

def _db():
    from .database import SessionLocal

    return SessionLocal()


def tool_get_cow_weekly_report_data(cow_id: str) -> dict:
    from sqlalchemy import select

    from .models import Cow, CowGroup, CowWeeklyMetrics
    from ml_pipeline.milk_attribution import estimate_cow_loss

    db = _db()
    try:
        cow = db.get(Cow, int(cow_id))
        if cow is None:
            return {"error": f"корова {cow_id} не найдена"}
        m = db.scalar(select(CowWeeklyMetrics).where(CowWeeklyMetrics.cow_id == cow.id))
        group = db.get(CowGroup, cow.group_id) if cow.group_id else None
        mdict = {
            "cow_id": cow.id, "tag_number": cow.tag_number, "name": cow.name,
            "avg_lying_hours": m.avg_lying_hours if m else 11.0,
            "lameness_score": m.lameness_score if m else 0.05,
            "lameness_days": m.lameness_days if m else 0,
            "feed_visits_delta_pct": m.feed_visits_delta_pct if m else 0.0,
            "max_temp_c": m.max_temp_c if m else 38.9,
            "avg_hr_bpm": m.avg_hr_bpm if m else 68.0,
            "tachycardia_episodes": m.tachycardia_episodes if m else 0,
            "activity_delta_pct": m.activity_delta_pct if m else 0.0,
        }
        attr = estimate_cow_loss(mdict)
        return {
            "cow": {"id": cow.id, "tag_number": cow.tag_number, "name": cow.name,
                    "group": group.name if group else None},
            "weekly_metrics": {
                "avg_lying_hours": mdict["avg_lying_hours"],
                "lameness_score": mdict["lameness_score"],
                "lameness_days": mdict["lameness_days"],
                "feed_visits_delta_pct": mdict["feed_visits_delta_pct"],
                "avg_hr_bpm": mdict["avg_hr_bpm"],
                "tachycardia_episodes": mdict["tachycardia_episodes"],
                "max_temp_c": mdict["max_temp_c"],
                "activity_delta_pct": mdict["activity_delta_pct"],
            },
            "estimated_milk_loss_liters": attr.raw_loss,
            "suspected_cause": attr.suspected_cause,
            "cv_findings": attr.cv_findings,
            "biometric_findings": attr.biometric_findings,
            "group_yield": (
                {"name": group.name, "plan": group.weekly_plan_liters,
                 "actual": group.weekly_actual_liters}
                if group else None
            ),
        }
    finally:
        db.close()


def tool_get_cow_alerts_history(cow_id: str, days: int = 7) -> dict:
    from sqlalchemy import select

    from .models import Alert

    db = _db()
    try:
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
        rows = db.scalars(
            select(Alert)
            .where(Alert.cow_id == int(cow_id), Alert.created_at >= since)
            .order_by(Alert.created_at.desc())
            .limit(30)
        ).all()
        by_sev: dict[str, int] = {}
        items = []
        for a in rows:
            by_sev[a.severity] = by_sev.get(a.severity, 0) + 1
            items.append({
                "time": a.created_at.isoformat(),
                "severity": a.severity,
                "title": a.title,
                "acknowledged": a.is_acknowledged,
            })
        return {
            "total": len(rows),
            "by_severity": by_sev,
            "unacknowledged": sum(1 for a in rows if not a.is_acknowledged),
            "items": items[:10],
        }
    finally:
        db.close()


def tool_get_group_summary(group_id: int) -> dict:
    from .routers.groups import group_detail

    return group_detail(int(group_id), _db())


def tool_search_vet_protocols(query: str) -> dict:
    from ml_pipeline.vector_store import search_protocols

    hits = search_protocols(query, top_k=3)
    return {
        "results": [
            {"file": h["file"], "title": h["title"], "text": h["text"][:600]}
            for h in hits
        ]
    }


def tool_list_herd_overview(only_problematic: bool = True, limit: int = 10) -> dict:
    from sqlalchemy import select

    from .models import Alert, Cow, CowGroup, CowWeeklyMetrics

    db = _db()
    try:
        total_cows = db.query(Cow).count()
        groups = db.query(CowGroup).all()
        deficient_groups = [
            {"name": g.name, "plan": g.weekly_plan_liters, "actual": g.weekly_actual_liters,
             "deficit": round(max(0.0, g.weekly_plan_liters - g.weekly_actual_liters), 1)}
            for g in groups if g.weekly_actual_liters < g.weekly_plan_liters
        ]
        unack = db.scalars(
            select(Alert).where(Alert.is_acknowledged.is_(False)).order_by(Alert.created_at.desc())
        ).all()
        top_cows: dict[int, dict] = {}
        for a in unack[:40]:
            if a.cow_id is None or a.cow_id in top_cows:
                continue
            cow = db.get(Cow, a.cow_id)
            if cow is None:
                continue
            top_cows[a.cow_id] = {
                "cow_id": cow.id, "tag_number": cow.tag_number, "name": cow.name,
                "why": a.title, "severity": a.severity,
            }
        for m in db.query(CowWeeklyMetrics).all():
            if m.cow_id in top_cows:
                continue
            bad = (m.lameness_days >= 2 or m.lameness_score >= 0.55 or m.avg_lying_hours > 13.2
                   or m.max_temp_c >= 39.5 or m.tachycardia_episodes >= 2 or m.feed_visits_delta_pct <= -15)
            if bad:
                cow = db.get(Cow, m.cow_id)
                top_cows[m.cow_id] = {
                    "cow_id": m.cow_id, "tag_number": cow.tag_number if cow else f"#{m.cow_id}",
                    "name": cow.name if cow else "", "why": "аномалии CV/биометрии за 7 дней",
                    "severity": "high",
                }
        cows_out = list(top_cows.values())[:limit]
        if not only_problematic:
            extra = []
            for cow in db.scalars(select(Cow).limit(50)).all():
                if cow.id in top_cows:
                    continue
                extra.append({"cow_id": cow.id, "tag_number": cow.tag_number, "name": cow.name,
                              "why": "в норме", "severity": "low"})
            cows_out.extend(extra[:limit])
        return {
            "total_cows": total_cows,
            "groups_with_deficit": deficient_groups,
            "cows_with_alerts": len(unack),
            "cows": cows_out,
        }
    finally:
        db.close()


def tool_find_cows(query: str | None = None, group_id: int | None = None,
                   symptom: str | None = None, status: str | None = None) -> dict:
    from .models import Cow, CowGroup, CowWeeklyMetrics

    db = _db()
    try:
        q = db.query(Cow)
        if group_id:
            q = q.filter(Cow.group_id == int(group_id))
        if query:
            like = f"%{query.strip().lstrip('#')}%"
            q = q.filter((Cow.tag_number.like(like)) | (Cow.name.like(f"%{query.strip()}%")))
        cows = q.limit(60).all()
        symptom_map = {
            "хромота": lambda m: m.lameness_days >= 2 or m.lameness_score >= 0.55,
            "лежание": lambda m: m.avg_lying_hours > 13.2,
            "температура": lambda m: m.max_temp_c >= 39.5,
            "пульс": lambda m: m.avg_hr_bpm > 95 or m.tachycardia_episodes >= 2,
            "корм": lambda m: m.feed_visits_delta_pct <= -15,
        }
        sym_check = symptom_map.get((symptom or "").lower())
        out = []
        for cow in cows:
            m = db.query(CowWeeklyMetrics).filter_by(cow_id=cow.id).first()
            if sym_check and (m is None or not sym_check(m)):
                continue
            risk = "normal"
            why = "в норме"
            if m:
                flags = []
                if m.lameness_days >= 2 or m.lameness_score >= 0.55:
                    flags.append(f"хромота {m.lameness_days} дн")
                if m.avg_lying_hours > 13.2:
                    flags.append(f"лежит {m.avg_lying_hours} ч/сут")
                if m.max_temp_c >= 39.5:
                    flags.append(f"t° {m.max_temp_c}")
                if m.avg_hr_bpm > 95 or m.tachycardia_episodes >= 2:
                    flags.append(f"пульс {m.avg_hr_bpm:.0f} bpm")
                if m.feed_visits_delta_pct <= -15:
                    flags.append(f"кормовой стол {m.feed_visits_delta_pct}%")
                if flags:
                    why = "; ".join(flags)
                    risk = "critical" if len(flags) >= 2 else "warning"
            if status and status != "normal" and risk != status:
                continue
            if status == "normal" and risk != "normal":
                continue
            group = db.get(CowGroup, cow.group_id) if cow.group_id else None
            out.append({"cow_id": cow.id, "tag_number": cow.tag_number, "name": cow.name,
                        "group": group.name if group else None, "status": risk, "findings": why})
            if len(out) >= 15:
                break
        return {"cows": out}
    finally:
        db.close()


def tool_get_video_analysis_context(video_id: str) -> dict:
    from backend.app.models import Video

    db = _db()
    try:
        vid = int(video_id)
        video = db.get(Video, vid)
        if video is None or not video.analysis_json:
            # последнее видео с анализом
            last = db.query(Video).filter(Video.analysis_json.isnot(None)).order_by(Video.id.desc()).first()
            if last is None:
                return {"error": "нет проанализированных видео"}
            video = last
        data = json.loads(Path(video.analysis_json).read_text())
        # компактная выжимка
        cows = {}
        for fkey in sorted(data.get("frames", {}).keys(), key=int):
            for tr in data["frames"][fkey]:
                c = cows.setdefault(tr["cow_id"], {
                    "cow_id": tr["cow_id"], "gait_score": tr.get("gait_score", 1),
                    "back_arch_deg": tr.get("back_arch_deg", 0), "bcs": tr.get("bcs"),
                    "rumination_cpm": tr.get("rumination_cpm"), "behaviors": set(),
                    "anomalies": [], "reid_conf": tr.get("reid_conf", 0.5),
                })
                c["behaviors"].add(tr.get("behavior", ""))
                if tr.get("lameness_pct", 0) >= 20 or tr.get("gait_score", 1) >= 2:
                    c["anomalies"].append(f"{int(fkey) / max(data['video_meta']['fps'], 1):.0f}s")
        out_cows = []
        for c in cows.values():
            c["behaviors"] = sorted(c["behaviors"])
            out_cows.append(c)
        out_cows.sort(key=lambda c: (-c["gait_score"], -len(c["anomalies"])))
        return {
            "video_id": video.id,
            "video_name": video.original_name,
            "camera_health": data.get("camera_health"),
            "cows": out_cows[:12],
            "anomaly_timecodes": sorted({a for c in cows.values() for a in c["anomalies"]}),
        }
    finally:
        db.close()


TOOL_IMPL = {
    "get_cow_weekly_report_data": lambda args: tool_get_cow_weekly_report_data(args.get("cow_id", "")),
    "get_cow_alerts_history": lambda args: tool_get_cow_alerts_history(
        args.get("cow_id", ""), int(args.get("days", 7))
    ),
    "get_group_summary": lambda args: tool_get_group_summary(int(args.get("group_id", 0))),
    "search_vet_protocols": lambda args: tool_search_vet_protocols(args.get("query", "")),
    "list_herd_overview": lambda args: tool_list_herd_overview(
        bool(args.get("only_problematic", True)), int(args.get("limit", 10))
    ),
    "find_cows": lambda args: tool_find_cows(
        args.get("query"), args.get("group_id"), args.get("symptom"), args.get("status")
    ),
    "get_video_analysis_context": lambda args: tool_get_video_analysis_context(args.get("video_id", "")),
}


def dispatch_tool(name: str, arguments: dict) -> dict:
    fn = TOOL_IMPL.get(name)
    if fn is None:
        return {"error": f"неизвестный инструмент {name}"}
    try:
        return fn(arguments)
    except Exception as exc:  # noqa: BLE001
        log.warning("Инструмент %s упал: %s", name, exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Отчётная карточка (детерминированная — строится всегда, даже без LLM)
# ---------------------------------------------------------------------------

def _metric_status(value: float, warn: float, crit: float, higher_is_bad: bool = True) -> str:
    bad = (value >= crit) if higher_is_bad else (value <= crit)
    if bad:
        return "critical"
    w = (value >= warn) if higher_is_bad else (value <= warn)
    return "warning" if w else "normal"


def build_report_card(cow_id: int) -> dict | None:
    data = tool_get_cow_weekly_report_data(str(cow_id))
    if "error" in data:
        return None
    wm = data["weekly_metrics"]
    hist = tool_get_cow_alerts_history(str(cow_id), days=7)

    lying_status = _metric_status(wm["avg_lying_hours"], 12.5, 13.2)
    lameness_status = "critical" if wm["lameness_days"] >= 3 or wm["lameness_score"] >= 0.7 else (
        "warning" if wm["lameness_days"] >= 1 or wm["lameness_score"] >= 0.4 else "normal"
    )
    hr_status = "critical" if wm["tachycardia_episodes"] >= 4 or wm["avg_hr_bpm"] > 105 else (
        "warning" if wm["tachycardia_episodes"] >= 1 or wm["avg_hr_bpm"] > 95 else "normal"
    )
    temp_status = _metric_status(wm["max_temp_c"], 39.3, 39.5)

    loss = data.get("estimated_milk_loss_liters", 0.0)
    risk = "normal"
    if loss >= 40 or hr_status == "critical":
        risk = "critical"
    elif loss >= 15 or hr_status == "warning" or temp_status == "critical":
        risk = "high"
    elif loss > 0 or hist["total"] > 0:
        risk = "warning"

    checklist_source = {
        "Хромота / болевой синдром": [
            "Осмотр копыт: абсцесс, наминка, язва подошвы (протокол 02)",
            "Оценка походки по шкале Sprecher 1–5",
            "При оценке 3+ — обработка и НПВС по назначению ветеринара",
        ],
        "Риск субклинического мастита": [
            "Калифорнийский тест (CMT) по долям вымени",
            "Изолировать молоко больных долей из общего танка",
            "Контроль температуры через 6 часов",
        ],
        "Тахикардия / стресс или охота": [
            "Исключить стресс-факторы за последний час (перегруппировка, шум)",
            "Проверить признаки охоты — окно осеменения 12–18 ч",
            "Повторный замер пульса через 20–30 минут",
        ],
    }
    checklist = checklist_source.get(
        data.get("suspected_cause", ""),
        ["Общий клинический осмотр животного", "Повторная проверка датчика через 15 минут"],
    )
    if hist["total"] >= 3:
        checklist = list(checklist) + [f"Учесть {hist['total']} алертов за 7 дней — динамика негативная"]

    return {
        "period": "Последние 7 дней",
        "cow_id": data["cow"]["tag_number"],
        "risk_level": risk,
        "estimated_milk_loss_l": round(loss, 1),
        "key_metrics": [
            {"label": "Лежание (CV)", "value": f"{wm['avg_lying_hours']} ч/сут", "status": lying_status},
            {"label": "Хромота (CV)", "value": f"{wm['lameness_days']} дн · {wm['lameness_score']}", "status": lameness_status},
            {"label": "Пульс (BLE)", "value": f"{wm['avg_hr_bpm']} bpm", "status": hr_status},
            {"label": "Температура", "value": f"{wm['max_temp_c']} °C", "status": temp_status},
        ],
        "checklist": checklist[:4],
        "suspected_cause": data.get("suspected_cause", ""),
    }


# ---------------------------------------------------------------------------
# Детерминированный офлайн-отчёт (Markdown) — без LLM
# ---------------------------------------------------------------------------

def build_offline_markdown(card: dict | None, hist: dict) -> str:
    if card is None:
        return "Данных по корове не найдено."
    km = {m["label"]: m for m in card["key_metrics"]}
    cause = card.get("suspected_cause", "")
    lines = [
        "## Сводка статуса за 7 дней",
        f"Ключевой риск: **{cause or 'отклонений не выявлено'}**. "
        f"Оценка потерь молока: ~{card['estimated_milk_loss_l']} л/нед.",
        "",
        "## Биометрия (BLE/датчики)",
        f"- Пульс: {km.get('Пульс (BLE)', {}).get('value', '—')} ({km.get('Пульс (BLE)', {}).get('status', '')})",
        f"- Температура: {km.get('Температура', {}).get('value', '—')}",
        "",
        "## Поведение (CV)",
        f"- Лежание: {km.get('Лежание (CV)', {}).get('value', '—')}",
        f"- Хромота: {km.get('Хромота (CV)', {}).get('value', '—')}",
        "",
        "## История алертов",
        f"- Всего за 7 дней: {hist.get('total', 0)}, необработанных: {hist.get('unacknowledged', 0)}",
        "",
        "## Рекомендуемый план осмотра",
    ]
    for step in card["checklist"]:
        lines.append(f"1. {step}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Agent loop
# ---------------------------------------------------------------------------

def _llm_chat(messages: list[dict], tools: list[dict] | None = None) -> dict | None:
    s = get_settings()
    if not s.llm_api_key:
        return None
    headers = {"Authorization": f"Bearer {s.llm_api_key}", "Content-Type": "application/json"}
    is_local = "localhost" in s.llm_base_url or "127.0.0.1" in s.llm_base_url
    # фолбэк-модели — только для Groq; для локальной Ollama пробуем ровно одну
    models = [s.llm_model] if is_local else [s.llm_model, "openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    seen: set[str] = set()
    models = [m for m in models if not (m in seen or seen.add(m))]
    timeout = 90.0 if is_local else 12.0
    for model in models:
        try:
            payload: dict = {"model": model, "messages": messages, "temperature": 0.2, "max_tokens": 900}
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            resp = httpx.post(
                f"{s.llm_base_url.rstrip('/')}/chat/completions",
                headers=headers, json=payload, timeout=timeout,
            )
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("retry-after", 3))
                log.warning("vet_agent LLM %s: 429, ждём %.0f с", model, retry_after)
                import time as _t
                _t.sleep(min(retry_after, 20.0))
                continue
            resp.raise_for_status()
            msg = resp.json()["choices"][0]["message"]
            msg["_model"] = model
            return msg
        except Exception as exc:  # noqa: BLE001
            log.warning("vet_agent LLM %s: %s", model, exc)
    return None


def run_agent(cow_id: int | None, group_id: int | None, message: str,
              mode: str = "chat", history: list[dict] | None = None,
              context: dict | None = None) -> dict:
    """Основной вход: reply_markdown + report_card + tools_used + sources."""
    settings = get_settings()
    tools_used: list[str] = []
    sources: list[str] = []

    card = build_report_card(cow_id) if cow_id else None
    hist_tool = tool_get_cow_alerts_history(str(cow_id), 7) if cow_id else {"total": 0}

    ctx = context or {}
    ctx_bits = []
    video_ctx_data = None
    if ctx.get("page"):
        ctx_bits.append(f"экран: {ctx['page']}")
    if ctx.get("page") == "video" and (ctx.get("video_id") or ctx.get("video_title")):
        t_sec = ctx.get("current_time_sec") or 0
        mmss = f"{int(t_sec) // 60:02d}:{int(t_sec) % 60:02d}"
        cow_part = f", выбрана корова #{ctx['selected_cow_id']}" if ctx.get("selected_cow_id") else ""
        ctx_bits.append(f"открыто видео «{ctx['video_title']}» на момент {mmss}{cow_part}")
        # детерминированно подтягиваем CV-контекст видео
        try:
            video_ctx_data = tool_get_video_analysis_context(str(ctx.get("video_id") or ""))
            if "error" not in video_ctx_data:
                tools_used.append("get_video_analysis_context")
                anomaly_times = video_ctx_data.get("anomaly_timecodes", [])[:6]
                ctx_bits.append(f"таймкоды аномалий на видео: {', '.join(anomaly_times) if anomaly_times else 'нет'}")
        except Exception as exc:  # noqa: BLE001
            log.warning("video ctx: %s", exc)
    if ctx.get("cow_id"):
        ctx_bits.append(f"открыта корова #{ctx['cow_id']}")
    if ctx.get("group_id"):
        ctx_bits.append(f"открыта группа №{ctx['group_id']}")
    context_hint = ""
    if video_ctx_data and video_ctx_data.get("cows"):
        cow_lines = []
        for c in video_ctx_data["cows"][:6]:
            rum = f", жвачка {c['rumination_cpm']:.0f}/мин" if c.get("rumination_cpm") is not None else ""
            cow_lines.append(
                f"- {c['cow_id']}: походка {c['gait_score']}/3, изгиб спины +{c['back_arch_deg']}°, "
                f"BCS {c.get('bcs', '—')}{rum}, поведение: {', '.join(c['behaviors'])}"
            )
        context_hint += (
            "\n\n[CV-данные текущего видео]\n" + "\n".join(cow_lines) +
            "\nИспользуй эти цифры и указывай таймкоды аномалий в формате ММ:СС."
        )
    if ctx_bits:
        context_hint = (
            "\n\n[Контекст: ветеринар сейчас смотрит " + ", ".join(ctx_bits) +
            ". Если вопрос без уточнения животного — ориентируйся на этот контекст, "
            "но для вопросов про других коров или всё стадо свободно используй поиск.]"
        )
    if mode == "weekly_report" and card:
        context_hint += (
            "\n\n[Данные уже собраны]\n"
            f"weekly_metrics: {json.dumps(card['key_metrics'], ensure_ascii=False)}\n"
            f"estimated_milk_loss_l: {card['estimated_milk_loss_l']}\n"
            f"suspected_cause: {card.get('suspected_cause')}\n"
            f"алерты за 7 дней: {json.dumps(hist_tool.get('by_severity', {}), ensure_ascii=False)}\n"
            "Построи клинический отчёт по блокам. В конце — план осмотра."
        )
        tools_used.extend(["get_cow_weekly_report_data", "get_cow_alerts_history"])

    llm_messages: list[dict] = [{"role": "system", "content": AGENT_SYSTEM_PROMPT + context_hint}]
    for turn in (history or [])[-6:]:
        llm_messages.append({"role": "user" if turn.get("role") == "user" else "assistant",
                             "content": str(turn.get("content", ""))[:1500]})
    llm_messages.append({"role": "user", "content": message})

    reply: str | None = None
    llm_ok = False
    if settings.llm_api_key:
        for iteration in range(4):
            msg = _llm_chat(llm_messages, tools=TOOLS_SPEC)
            if msg is None:
                if iteration >= 2:
                    break
                continue
            tool_calls = msg.get("tool_calls")
            if tool_calls:
                llm_messages.append({"role": "assistant", "content": msg.get("content") or "",
                                     "tool_calls": tool_calls})
                for tc in tool_calls[:3]:
                    try:
                        args = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    name = tc["function"]["name"]
                    tools_used.append(name)
                    if name == "search_vet_protocols":
                        for h in tool_search_vet_protocols(args.get("query", ""))["results"]:
                            if h["file"] not in sources:
                                sources.append(h["file"])
                    result = dispatch_tool(name, args)
                    llm_messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, ensure_ascii=False)[:1600],
                    })
                continue
            content = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
            if content:
                reply = content
                llm_ok = True
            else:
                # модель задумалась/пустой ответ — мягкая доводка
                llm_messages.append({"role": "user", "content": "Используй данные инструментов и дай финальный ответ сейчас."})
            break

    if reply is None:
        # офлайн-fallback: всё собирается локально
        if mode == "weekly_report":
            reply = build_offline_markdown(card, hist_tool)
        elif cow_id and card:
            reply = (
                f"По {card.get('cow_id', 'этой корове')}: оценка потерь молока ~{card['estimated_milk_loss_l']} л/нед, "
                f"вероятная причина — {card.get('suspected_cause', 'не выявлена')}.\n\n"
                "План осмотра:\n" + "\n".join(f"- {s}" for s in card["checklist"][:3])
            )
        elif video_ctx_data and video_ctx_data.get("cows"):
            lines = [f"Смотрю видео «{video_ctx_data.get('video_name', '')}»."]
            problem = [c for c in video_ctx_data["cows"] if c["gait_score"] >= 2 or c["anomalies"]]
            if problem:
                lines.append("Требуют осмотра:")
                for c in problem[:4]:
                    for a in c["anomalies"][:2]:
                        mmss = f"{int(float(a)) // 60:02d}:{int(float(a)) % 60:02d}"
                        lines.append(f"- {c['cow_id']} в {mmss} — походка {c['gait_score']}/3, BCS {c.get('bcs', '—')}")
                    break
                rum = [c for c in video_ctx_data["cows"] if c.get("rumination_cpm") is not None]
                if rum:
                    rp = ", ".join(f"{c['cow_id']} {c['rumination_cpm']:.0f}/мин" for c in rum[:3])
                    lines.append(f"Жвачка: {rp}")
            else:
                lines.append("Выраженных аномалий движения не выявлено.")
            if video_ctx_data.get("camera_health"):
                ch = video_ctx_data["camera_health"]
                lines.append(f"Оптика: {ch.get('exposure', '—')}, {ch.get('lens_status', '—')}.")
            reply = "\n".join(lines)
        else:
            overview = tool_list_herd_overview(only_problematic=True, limit=5)
            lines = ["Смотрю стадо целиком."]
            if overview.get("cows_with_alerts"):
                lines.append(f"Активных алертов: {overview['cows_with_alerts']}.")
            for g in overview.get("groups_with_deficit", [])[:2]:
                lines.append(f"- {g['name']}: недобор {g['deficit']} л")
            for c in overview.get("cows", [])[:4]:
                lines.append(f"- {c['tag_number']}: {c['why']}")
            if len(lines) == 1:
                lines.append("Проблемных коров нет — стадо в норме.")
            reply = "\n".join(lines)

    if not sources and cow_id:
        try:
            for h in tool_search_vet_protocols(message or "осмотр коровы")["results"]:
                sources.append(h["file"])
        except Exception:  # noqa: BLE001
            pass
    tools_used = list(dict.fromkeys(tools_used))

    return {
        "reply_markdown": reply or "",
        "report_card": card if mode == "weekly_report" else None,
        "tools_used": tools_used,
        "sources": sources[:3],
        "engine": "groq_agent" if llm_ok else "offline_fallback",
    }


def data_tag(card: dict) -> str:
    return card.get("cow_id", "")
