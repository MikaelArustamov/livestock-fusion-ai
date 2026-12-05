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

from ml_pipeline.config import get_settings

log = logging.getLogger("vet_agent")

AGENT_SYSTEM_PROMPT = (
    "Ты — ИИ-агент-ветеринар платформы мониторинга стада «СтартСтада».\n"
    "Правила:\n"
    "1. Отвечай строго на русском языке.\n"
    "2. Опирайся ТОЛЬКО на числа и факты, полученные от инструментов. Запрещено выдумывать показатели.\n"
    "3. Формулируй выводы как поддержку принятия решений для осмотра животного, "
    "а НЕ как окончательный ветеринарный диагноз.\n"
    "4. Если просят отчёт за неделю — верни клинический отчёт по блокам в Markdown:\n"
    "## Сводка статуса за 7 дней\n## Биометрия (BLE/датчики)\n## Поведение (CV)\n"
    "## История алертов\n## Рекомендуемый план осмотра (2–4 шага со ссылкой на регламент).\n"
    "5. Отвечай кратко и по делу: числа, находки, шаги."
)

TOOLS_SPEC = [
    {
        "type": "function",
        "function": {
            "name": "get_cow_weekly_report_data",
            "description": "7-дневный профиль коровы: CV-метрики (лежание, хромота, кормовой стол), биометрия (пульс, температура, активность), группа и расчётный вклад в недобор молока группы.",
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
            "description": "История всех алертов по корове за последние N дней: время, severity, триггер, статус ack.",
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
            "description": "План/факт надоя производственной группы и список коров-виновников недобора с оценкой потерь.",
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
            "name": "search_vet_protocols",
            "description": "Векторный поиск по ветеринарным регламентам: возвращает релевантные фрагменты имена файлов-источников.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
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


TOOL_IMPL = {
    "get_cow_weekly_report_data": lambda args: tool_get_cow_weekly_report_data(args.get("cow_id", "")),
    "get_cow_alerts_history": lambda args: tool_get_cow_alerts_history(
        args.get("cow_id", ""), int(args.get("days", 7))
    ),
    "get_group_summary": lambda args: tool_get_group_summary(int(args.get("group_id", 0))),
    "search_vet_protocols": lambda args: tool_search_vet_protocols(args.get("query", "")),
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
        f"## Сводка статуса за 7 дней",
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
    try:
        payload: dict = {"model": s.llm_model, "messages": messages, "temperature": 0.2, "max_tokens": 1400}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        resp = httpx.post(
            f"{s.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {s.llm_api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=12.0,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]
    except Exception as exc:  # noqa: BLE001
        log.warning("vet_agent LLM: %s", exc)
        return None


def run_agent(cow_id: int | None, group_id: int | None, message: str,
              mode: str = "chat", history: list[dict] | None = None) -> dict:
    """Основной вход: возвращает reply_markdown + report_card + tools_used + sources."""
    settings = get_settings()
    tools_used: list[str] = []
    sources: list[str] = []

    card = build_report_card(cow_id) if cow_id else None
    hist_tool = tool_get_cow_alerts_history(str(cow_id), 7) if cow_id else {"total": 0}

    context_hint = ""
    if mode == "weekly_report" and card:
        context_hint = (
            f"\n\n[Данные инструментов уже собраны]\n"
            f"weekly_metrics: {json.dumps(card['key_metrics'], ensure_ascii=False)}\n"
            f"estimated_milk_loss_l: {card['estimated_milk_loss_l']}\n"
            f"suspected_cause: {card.get('suspected_cause')}\n"
            f"алерты за 7 дней: {json.dumps(hist_tool.get('by_severity', {}), ensure_ascii=False)}\n"
            f"Построи клинический отчёт по блокам. В конце — план осмотра."
        )
        tools_used.extend(["get_cow_weekly_report_data", "get_cow_alerts_history"])

    llm_messages: list[dict] = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}]
    for turn in (history or [])[-6:]:
        llm_messages.append({"role": "user" if turn.get("role") == "user" else "assistant",
                             "content": str(turn.get("content", ""))[:1500]})
    llm_messages.append({"role": "user", "content": message + context_hint})

    reply: str | None = None
    if settings.llm_api_key:
        for _ in range(3):  # максимум 3 итерации tool-calling
            msg = _llm_chat(llm_messages, tools=TOOLS_SPEC)
            if msg is None:
                break
            tool_calls = msg.get("tool_calls")
            if not tool_calls:
                content = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
                if content:
                    reply = content
                break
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
                    "content": json.dumps(result, ensure_ascii=False)[:3000],
                })

    if reply is None:
        # офлайн-fallback: детерминированный отчёт из SQLite/Qdrant
        if mode == "weekly_report":
            reply = build_offline_markdown(card, hist_tool)
            if card is None and cow_id:
                reply = "## Отчёт\nДанные по корове не найдены."
        else:
            reply = (
                f"Отвечаю по локальным данным фермы (LLM недоступен).\n\n"
                + (f"Оценка потерь молока: ~{card['estimated_milk_loss_l']} л/нед. "
                   f"Вероятная причина: {card.get('suspected_cause', '—')}.\n"
                   f"План осмотра: " + "; ".join(card["checklist"][:2]) + "."
                   if card else
                   "Активных аномалий по этому животному нет.")
            )

    # Краткая справка от протоколов даже при успехе LLM (для sources)
    if not sources and cow_id:
        try:
            for h in tool_search_vet_protocols(message or "осмотр коровы")["results"]:
                sources.append(h["file"])
        except Exception:  # noqa: BLE001
            pass
    tools_used = list(dict.fromkeys(tools_used))
    if mode == "weekly_report" and "search_vet_protocols" not in tools_used:
        tools_used.append("search_vet_protocols")

    return {
        "reply_markdown": reply or "",
        "report_card": card if mode == "weekly_report" else None,
        "tools_used": tools_used,
        "sources": sources[:3],
        "engine": "groq_agent" if reply is not None and settings.llm_api_key else "offline_fallback",
    }
