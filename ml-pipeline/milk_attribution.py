"""Атрибуция недобора молока по группам — детерминированная ветеринарная модель потерь.

Чистый модуль без побочных эффектов: на входе — метрики коровы и дефицит группы,
на выходе — вклад коровы в недобор (л/нед, %, risk_score, находки, причина).
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Правила потерь (л/нед)
LAMENESS_PER_DAY = 2.8
LAYING_PER_DAY = 1.8
HYPERTHERMIA_PER_DAY = 4.5
TACHYCARDIA_PER_DAY = 1.6
FEED_VISIT_PER_DAY = 2.2

MAX_LOSS_PER_COW = 60.0  # разумный кап на корову в неделю


@dataclass
class CowAttribution:
    cow_id: int
    tag_number: str
    name: str
    raw_loss: float = 0.0
    estimated_loss_liters: float = 0.0
    contribution_pct: float = 0.0
    risk_score: float = 0.0
    suspected_cause: str = ""
    cv_findings: list[str] = field(default_factory=list)
    biometric_findings: list[str] = field(default_factory=list)
    components: dict = field(default_factory=dict)

    @property
    def anomalous(self) -> bool:
        return self.raw_loss > 0.5


def estimate_cow_loss(m: dict) -> CowAttribution:
    """m: срез полей cow_weekly_metrics (avg_lying_hours, lameness_score, ...)."""
    a = CowAttribution(
        cow_id=m["cow_id"],
        tag_number=m.get("tag_number", ""),
        name=m.get("name", ""),
    )
    loss = 0.0
    comp: dict[str, float] = {}

    lameness_score = m.get("lameness_score", 0.0) or 0.0
    lameness_days = m.get("lameness_days", 0) or 0
    if lameness_score >= 0.55 or lameness_days >= 2:
        days = max(lameness_days, 2)
        c = LAMENESS_PER_DAY * days * (0.6 + 0.8 * lameness_score)
        comp["lameness"] = c
        loss += c
        a.cv_findings.append(
            f"Признаки хромоты · {days} дн (score {lameness_score:.2f})"
            if lameness_score >= 0.55
            else f"Хромота · {days} дн"
        )

    lying = m.get("avg_lying_hours", 0.0) or 0.0
    if lying > 13.2:
        c = min(LAYING_PER_DAY * 7 * (lying - 12.0) / 2.0, 25.0)
        comp["lying"] = c
        loss += c
        pct = round((lying / 11.0 - 1) * 100)
        a.cv_findings.append(f"Лежит {lying} ч/сут (+{pct}%)")

    max_temp = m.get("max_temp_c", 0.0) or 0.0
    if max_temp >= 39.5:
        days = 3 if max_temp >= 39.8 else 2
        c = HYPERTHERMIA_PER_DAY * days
        comp["hyperthermia"] = c
        loss += c
        a.biometric_findings.append(f"Гипертермия {max_temp} °C ({days} дн)")

    avg_hr = m.get("avg_hr_bpm", 0.0) or 0.0
    episodes = m.get("tachycardia_episodes", 0) or 0
    if episodes >= 2 or avg_hr > 95:
        c = TACHYCARDIA_PER_DAY * 7
        comp["tachycardia"] = c
        loss += c
        a.biometric_findings.append(f"Пульс {avg_hr:.0f} bpm ({episodes} эпизодов)")

    feed_delta = m.get("feed_visits_delta_pct", 0.0) or 0.0
    if feed_delta <= -15:
        c = FEED_VISIT_PER_DAY * 7
        comp["feed_visits"] = c
        loss += c
        a.cv_findings.append(f"Подходы к кормовому столу {feed_delta}%")

    activity_delta = m.get("activity_delta_pct", 0.0) or 0.0
    if activity_delta <= -20:
        c = 0.6 * 7
        comp["activity"] = c
        loss += c
        a.cv_findings.append(f"Активность {activity_delta}%")

    loss = min(loss, MAX_LOSS_PER_COW)
    a.raw_loss = round(loss, 1)
    a.components = {k: round(v, 1) for k, v in comp.items()}

    # Причина — по доминирующей компоненте
    if comp:
        dominant = max(comp, key=comp.get)
        # хромота клинически приоритетнее лежания при сопоставимом вкладе
        if "lameness" in comp and lameness_days >= 3 and comp["lameness"] >= 0.6 * comp[dominant]:
            dominant = "lameness"
        a.suspected_cause = {
            "lameness": "Хромота / болевой синдром",
            "lying": "Избыточный лежачий режим",
            "hyperthermia": "Риск субклинического мастита",
            "tachycardia": "Тахикардия / стресс или охота",
            "feed_visits": "Падение подходов к кормовому столу",
            "activity": "Снижение активности",
        }.get(dominant, "Смешанная этиология")
    return a


def attribute_group(
    metrics: list[dict], deficit_liters: float
) -> list[CowAttribution]:
    """Ранжирует коров по вкладу и нормализует к дефициту группы.

    Сумма вкладов аномальных коров объясняет до 100% дефицита
    (пропорционально raw-потерям). Возвращает отсортированный список.
    """
    attributions = [estimate_cow_loss(m) for m in metrics]
    anomalous = sorted([a for a in attributions if a.anomalous], key=lambda a: -a.raw_loss)

    deficit = max(0.0, deficit_liters)
    total_raw = sum(a.raw_loss for a in anomalous)

    if deficit > 0 and total_raw > 0:
        # Аномальные коровы объясняют выявленный недобор: их вклад нормализуется
        # к величине дефицита (топ-3 объясняют 85–100%), пропорционально raw-потерям.
        attributed_total = deficit
        for rank, a in enumerate(anomalous):
            concentration = 1.0 if rank < 3 else max(0.4, 1.0 - 0.15 * (rank - 2))
            a.estimated_loss_liters = a.raw_loss * concentration
        # перенормировка под attributed_total
        total_est = sum(a.estimated_loss_liters for a in anomalous) or 1.0
        k = attributed_total / total_est
        for a in anomalous:
            a.estimated_loss_liters = round(a.estimated_loss_liters * k, 1)
        max_est = max(a.estimated_loss_liters for a in anomalous) or 1.0
        for a in anomalous:
            a.contribution_pct = round(a.estimated_loss_liters / max(deficit, 1.0) * 100, 1)
            base = min(100.0, a.raw_loss / MAX_LOSS_PER_COW * 100)
            rel = a.estimated_loss_liters / max_est
            a.risk_score = round(min(100.0, base * 0.6 + rel * 40), 0)
    return anomalous
