"""RAG-ядро ИИ-ветеринара «СтартСтада»: Qdrant + Groq (OpenAI-совместимый) + офлайн-fallback.

Используется и rag_worker.py (поток stream:anomalies), и бэкендом (/api/assistant/ask).
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone

import httpx

from ml_pipeline.config import get_settings
from ml_pipeline.vector_store import recall_incidents, remember_incident, search_protocols

log = logging.getLogger("rag")

SYSTEM_PROMPT = (
    "Ты — ИИ-ветеринар фермы «СтартСтада». Тебе дают данные датчиков коровы, подтверждённую "
    "аномалию и фрагменты ветеринарных протоколов. Отвечай строго на русском языке и ТОЛЬКО "
    "валидным JSON вида: {\"severity\": \"low|medium|high|critical\", \"title\": \"...\", "
    "\"summary\": \"...\", \"probable_cause\": \"...\", \"recommended_actions\": [\"шаг 1\", \"шаг 2\", \"шаг 3\"], "
    "\"protocol_source\": \"название протокола\"}. Пиши конкретные практические шаги для зоотехника."
)


def llm_configured() -> bool:
    return bool(get_settings().llm_api_key)


def ask_llm(user_prompt: str, timeout: float | None = None, history: list[dict] | None = None) -> dict | None:
    """Вызывает OpenAI-совместимый /chat/completions. Ретрай при сбое. None → офлайн-fallback."""
    s = get_settings()
    if not s.llm_api_key:
        log.info("LLM_API_KEY пуст — офлайн-режим (Qdrant)")
        return None

    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for turn in history or []:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        messages.append({"role": role, "content": str(turn.get("content", ""))[:2000]})
    messages.append({"role": "user", "content": user_prompt})

    payload = {
        "model": s.llm_model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 1000,
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {s.llm_api_key}", "Content-Type": "application/json"}
    url = f"{s.llm_base_url.rstrip('/')}/chat/completions"
    if timeout is None:
        # локальная Ollama генерирует медленнее облачного API
        timeout = 90.0 if ("localhost" in url or "127.0.0.1" in url) else 15.0

    last_error = None
    for attempt in (1, 2):
        try:
            resp = httpx.post(url, headers=headers, json=payload, timeout=timeout)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            # qwen/reasoning-модели могут обернуть ответ в <think>…</think>
            content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
            parsed = json.loads(content)
            if not isinstance(parsed, dict) or "summary" not in parsed:
                log.warning("LLM вернул неожиданный формат: %s", str(parsed)[:200])
                return None
            log.info("LLM (%s) ответил за попытку %d", s.llm_model, attempt)
            return parsed
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            log.warning("LLM попытка %d не удалась: %s", attempt, exc)
            if attempt == 1:
                time.sleep(1.0)
    log.warning("LLM недоступен после 2 попыток (%s) — офлайн-fallback на Qdrant", last_error)
    return None


def _offline_alert(anomaly: dict, protocols: list[dict]) -> dict:
    """Валидный структурированный алерт из лучшего чанка Qdrant и метрик аномалии."""
    best = protocols[0] if protocols else None
    actions: list[str] = []
    if best:
        for line in best["text"].splitlines():
            line = line.strip()
            if re.match(r"^(\d+\.\s|-\s)", line) and 10 < len(line) < 220:
                actions.append(re.sub(r"^(\d+\.|-\s)\s*", "", line))
            if len(actions) >= 3:
                break
    if not actions:
        actions = ["Осмотреть животное лично в течение 15 минут", "Повторно проверить показания датчика через 10 минут"]

    rule = anomaly.get("rule", "")
    feats = anomaly.get("features", {})
    metrics_bits = []
    if feats.get("hr_mean") is not None:
        metrics_bits.append(f"пульс {feats['hr_mean']} bpm")
    if feats.get("temp_latest") is not None:
        metrics_bits.append(f"t° {feats['temp_latest']} °C")
    if feats.get("rumination_mean") is not None:
        metrics_bits.append(f"жвачка {feats['rumination_mean']} мин/ч")
    if feats.get("activity_mean") is not None:
        metrics_bits.append(f"активность {feats['activity_mean']}")

    severity = anomaly.get("severity", "medium")
    title = {
        "tachycardia_stress_estrus": "Тахикардия: стресс, тепловой удар или охота",
        "bradycardia_lethargy": "Брадикардия и вялость",
        "hyperthermia_mastitis": "Гипертермия: риск мастита",
        "acidosis_rumination_drop": "Падение жвачки: риск ацидоза",
        "sensor_fusion_zone_stall": "Fusion: животное задержано в зоне",
        "device_offline_stale": "Нет связи с датчиком",
    }.get(anomaly.get("anomaly_type", ""), "Аномалия биометрии")

    return {
        "severity": severity,
        "title": title,
        "summary": f"{rule or 'Обнаружено отклонение'} ({'; '.join(metrics_bits) or 'метрики в payload'}). "
                   f"Рекомендации по протоколу «{(best or {}).get('title', 'Регламент')}».",
        "probable_cause": (best["text"][:300] + "…") if best and len(best["text"]) > 300
                          else (best or {}).get("text", "Требуется осмотр зоотехником."),
        "recommended_actions": actions,
        "protocol_source": (best or {}).get("file", "—"),
    }


BRAND_RE = re.compile(r'coospo\s*h6|coospo[-_ ]?ble[_-]?bridge|coospo', re.IGNORECASE)


def _scrub(text: str) -> str:
    """Убирает потребительские бренды из пользовательского текста."""
    text = BRAND_RE.sub('BLE-датчик', text)
    return text.replace('iot-bridge/coospo_ble_bridge.py', 'iot-bridge/ble_bridge.py')


def _fill_missing(alert: dict, anomaly: dict) -> dict:
    """Гарантирует все обязательные поля и sane-значения."""
    alert.setdefault("severity", anomaly.get("severity", "medium"))
    alert.setdefault("title", "Аномалия биометрии")
    alert.setdefault("summary", anomaly.get("rule", "Обнаружено отклонение"))
    alert.setdefault("probable_cause", "")
    actions = alert.get("recommended_actions")
    if not isinstance(actions, list) or not actions:
        actions = ["Осмотреть животное", "Проверить показания датчика через 10 минут"]
    alert["recommended_actions"] = [str(a)[:220] for a in actions[:3]]
    alert.setdefault("protocol_source", "—")
    sev = str(alert["severity"]).lower()
    alert["severity"] = sev if sev in ("low", "medium", "high", "critical") else "medium"
    alert["title"] = _scrub(str(alert["title"]))
    alert["summary"] = _scrub(str(alert["summary"]))
    alert["probable_cause"] = _scrub(str(alert["probable_cause"]))
    alert["recommended_actions"] = [_scrub(str(a)) for a in alert["recommended_actions"]]
    alert["protocol_source"] = _scrub(str(alert["protocol_source"]))
    return alert


def process_anomaly(anomaly: dict, cow_tag: str = "", cow_name: str = "") -> dict:
    """Аномалия → RAG (Qdrant + LLM) → готовый алерт. Также пишет в cow_memory.

    Возвращает алерт с полями severity/title/summary/probable_cause/
    recommended_actions/protocol_source + llm_mode.
    """
    cow_id = anomaly.get("cow_id")
    feats = anomaly.get("features", {})

    query_bits = [anomaly.get("anomaly_type", "")]
    if feats.get("hr_mean") is not None:
        query_bits.append(f"пульс {feats['hr_mean']} уд/мин")
    if feats.get("temp_latest") is not None:
        query_bits.append(f"температура {feats['temp_latest']}")
    if feats.get("rumination_mean") is not None:
        query_bits.append("падение жвачки")
    if feats.get("cv_zone_stall_flag"):
        query_bits.append("задержка в зоне камеры")

    protocols = search_protocols(". ".join(query_bits), top_k=3)
    history = recall_incidents(cow_id, query=". ".join(query_bits), top_k=3) if cow_id else []

    prompt = (
        f"КОРОВА: {cow_tag or cow_id} ({cow_name or 'без клички'}).\n"
        f"ПОДТВЕРЖДЁННАЯ АНОМАЛИЯ: {anomaly.get('anomaly_type')} "
        f"(severity: {anomaly.get('severity')}).\n"
        f"Правило: {anomaly.get('rule', '')}\n"
        f"Метрики: {json.dumps({k: v for k, v in feats.items() if not k.startswith('_')}, ensure_ascii=False)}\n"
        f"ML: z_score={anomaly.get('z_score')}, ml_anomaly_score={anomaly.get('ml_anomaly_score')}\n\n"
        f"РЕЛЕВАНТНЫЕ ПРОТОКОЛЫ:\n" +
        "\n---\n".join(f"[{p['file']} | {p['title']}]\n{p['text'][:800]}" for p in protocols) +
        ("\n\nИСТОРИЯ ИНЦИДЕНТОВ ЭТОЙ КОРОВЫ:\n" +
         "\n".join(f"- {h['summary']}" for h in history) if history else "")
    )

    llm_answer = ask_llm(prompt)
    if llm_answer:
        alert = _fill_missing(llm_answer, anomaly)
        alert["llm_mode"] = "groq_rag"
    else:
        alert = _fill_missing(_offline_alert(anomaly, protocols), anomaly)
        alert["llm_mode"] = "offline_qdrant"

    alert["cow_id"] = cow_id
    alert["anomaly_type"] = anomaly.get("anomaly_type", "unknown")
    alert["raw_metrics"] = {k: v for k, v in feats.items() if not k.startswith("_")}

    # Долгосрочная память коровы
    try:
        remember_incident(
            cow_id=cow_id or 0,
            anomaly_type=alert["anomaly_type"],
            severity=alert["severity"],
            summary=f"{alert['title']}: {alert['summary'][:220]}",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось записать cow_memory: %s", exc)

    return alert


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
