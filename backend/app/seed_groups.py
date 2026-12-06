"""Идемпотентное сидирование производственных групп: 6 групп × 42 коровы = 252 головы.

Вызывается при старте приложения после seed_if_empty. Безопасно запускать повторно.
"""
import logging
import random

from sqlalchemy import select

from .models import Cow, CowGroup, CowWeeklyMetrics

log = logging.getLogger("seed_groups")

GROUPS = [
    # (name, plan, actual) — 6 групп по 42 головы, всего 252
    ("Группа №1 · Новотельные", 8800.0, 8890.0),
    ("Группа №2 · Отёл", 8100.0, 8070.0),
    ("Группа №3 · Основное стадо", 8800.0, 8130.0),  # недобор -670 л (-7.6%)
    ("Группа №4 · Средний удой", 7500.0, 7530.0),
    ("Группа №5 · Первотёлки", 6600.0, 6410.0),      # лёгкий недобор -2.9%
    ("Группа №6 · Сухостой", 3600.0, 3560.0),
]
COWS_PER_GROUP = 42
TOTAL_COWS = 252


def _migrate(db) -> None:
    """Идемпотентная миграция: колонка cows.group_id для живых БД."""
    from sqlalchemy import text

    cols = [r[1] for r in db.execute(text("PRAGMA table_info(cows)")).fetchall()]
    if "group_id" not in cols:
        db.execute(text("ALTER TABLE cows ADD COLUMN group_id INTEGER"))
        db.commit()
        log.info("Добавлена колонка cows.group_id")


def seed_groups(db) -> bool:
    _migrate(db)
    created = False
    if db.scalar(select(CowGroup).limit(1)) is not None:
        log.info("Группы уже сидированы")
        return False

    rng = random.Random(3042)
    groups = []
    for name, plan, actual in GROUPS:
        g = CowGroup(name=name, cow_count=COWS_PER_GROUP, weekly_plan_liters=plan,
                     weekly_actual_liters=actual, week_label="Текущая неделя")
        db.add(g)
        groups.append(g)
    db.flush()

    # Именованные коровы закрепляем за группами:
    # #1, #6, #7 -> проблемная Группа №3; остальные именованные — по группам.
    known = {c.tag_number: c for c in db.scalars(select(Cow)).all()}
    placement = {
        "#1": 2, "#6": 2, "#7": 2,               # Группа №3 (индекс 2)
        "#2": 0, "#3": 0,
        "#4": 1, "#5": 1,
    }
    counters = [0] * len(groups)
    used_tags = set()

    seq = iter(range(1, TOTAL_COWS + 1))

    def next_tag() -> str:
        # сквозная нумерация #1..#252
        for n in seq:
            tag = f"#{n}"
            if tag not in used_tags and tag not in known:
                used_tags.add(tag)
                return tag
        raise RuntimeError("Пул тегов исчерпан")

    def add_cow(tag: str, name: str, group_idx: int, group_name: str) -> Cow:
        used_tags.add(tag)
        cow = Cow(tag_number=tag, name=name, group_name=group_name, group_id=groups[group_idx].id)
        db.add(cow)
        db.flush()
        counters[group_idx] += 1
        return cow

    for tag, gidx in placement.items():
        cow = known.get(tag)
        if cow is None:
            cow = add_cow(tag, "", gidx, groups[gidx].name)
        else:
            cow.group_id = groups[gidx].id
            db.flush()
            counters[gidx] += 1

    # Добиваем каждую группу до 30 голов
    for gidx, group in enumerate(groups):
        while counters[gidx] < COWS_PER_GROUP:
            add_cow(next_tag(), "", gidx, group.name)

    db.flush()

    # 7-дневные метрики CV + биометрии на каждую корову
    culprits = {
        # tag: переопределения метрик (проблемная Группа №3)
        "#1": dict(avg_lying_hours=15.4, lameness_score=0.84, lameness_days=5,
                      feed_visits_delta_pct=0.0, avg_temp_c=38.8, max_temp_c=39.1,
                      avg_hr_bpm=112.0, tachycardia_episodes=6, activity_delta_pct=0.0),
        "#6": dict(avg_lying_hours=11.5, lameness_score=0.10, lameness_days=0,
                      feed_visits_delta_pct=-29.0, avg_temp_c=39.2, max_temp_c=39.8,
                      avg_hr_bpm=88.0, tachycardia_episodes=1, activity_delta_pct=-6.0),
        "#7": dict(avg_lying_hours=14.1, lameness_score=0.10, lameness_days=0,
                      feed_visits_delta_pct=-4.0, avg_temp_c=38.7, max_temp_c=38.8,
                      avg_hr_bpm=70.0, tachycardia_episodes=0, activity_delta_pct=-24.0),
    }
    # Лёгкие отклонения для групп №2, №8, №10 (по 2 коровы с мягкими аномалиями)
    mild_by_group = {
        1: {"feed_visits_delta_pct": -18.0},
        4: {"avg_lying_hours": 13.6},
        5: {"max_temp_c": 39.6, "avg_temp_c": 39.0},
    }

    cows = db.scalars(select(Cow).where(Cow.group_id.isnot(None))).all()
    metrics_rows = []
    for cow in cows:
        overrides = culprits.get(cow.tag_number)
        if overrides:
            row = dict(
                avg_lying_hours=11.2, lameness_score=0.05, lameness_days=0,
                feed_visits_delta_pct=rng.uniform(-4, 4), avg_temp_c=38.6,
                max_temp_c=38.9, avg_hr_bpm=rng.uniform(62, 74),
                tachycardia_episodes=0, activity_delta_pct=rng.uniform(-5, 5),
            )
            row.update(overrides)
        else:
            row = dict(
                avg_lying_hours=round(rng.uniform(10.2, 12.1), 1),
                lameness_score=round(rng.uniform(0.0, 0.35), 2),
                lameness_days=1 if rng.random() < 0.12 else 0,
                feed_visits_delta_pct=round(rng.uniform(-9, 9), 1),
                avg_temp_c=round(rng.uniform(38.3, 38.9), 1),
                max_temp_c=round(rng.uniform(38.7, 39.3), 1),
                avg_hr_bpm=round(rng.uniform(60, 78), 0),
                tachycardia_episodes=0,
                activity_delta_pct=round(rng.uniform(-8, 8), 1),
            )
            mild = mild_by_group.get(
                next((i for i, g in enumerate(groups) if g.id == cow.group_id), -1)
            )
            if mild and rng.random() < 0.15:
                row.update(mild)
        metrics_rows.append(CowWeeklyMetrics(
            cow_id=cow.id, group_id=cow.group_id, **row
        ))
    db.add_all(metrics_rows)

    # Фактическая численность
    for gidx, group in enumerate(groups):
        group.cow_count = counters[gidx]

    db.commit()
    total = sum(counters)
    log.info("Группы сидированы: %d групп × 42 = %d голов, проблемная Группа №3 (-7.6%%)",
             len(groups), total)
    return True
