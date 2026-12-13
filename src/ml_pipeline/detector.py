"""Гибридный двухуровневый детектор аномалий «СтартСтада».

Уровень 1: клинические правила + индивидуальный Z-score пульса.
Уровень 2: IsolationForest (scikit-learn) — многомерный ml_anomaly_score.

Класс готов к юнит-тестированию: чистая функция evaluate(cow_id, window, now)
без побочных эффектов; обучение модели — fit_or_load().
"""
from __future__ import annotations

import logging
import statistics
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("detector")

MODELS_DIR = Path(__file__).resolve().parent / "models"
IFOREST_PATH = MODELS_DIR / "iforest.joblib"

# Порядок признаков в векторе для IsolationForest — фиксирован
FEATURE_ORDER = [
    "hr_mean", "hr_max", "hr_min", "hr_std", "hr_delta", "hr_zscore",
    "temp_latest", "activity_mean", "rumination_mean",
    "seconds_since_last_packet", "cv_passages_window", "cv_zone_stall_flag",
]

DEFAULT_HR_MEAN = 66.0
DEFAULT_HR_STD = 6.0
DEFAULT_RUMINATION_NORM = 55.0

# --- 6 целевых сценариев ---
TACHYCARDIA = "tachycardia_stress_estrus"
BRADYCARDIA = "bradycardia_lethargy"
HYPERTHERMIA = "hyperthermia_mastitis"
ACIDOSIS = "acidosis_rumination_drop"
ZONE_STALL = "sensor_fusion_zone_stall"
DEVICE_OFFLINE = "device_offline_stale"

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


@dataclass
class CowWindow:
    """Скользящее окно сенсоров по одной корове."""

    hr: deque = field(default_factory=lambda: deque(maxlen=200))        # (ts, value)
    temp: deque = field(default_factory=lambda: deque(maxlen=200))
    activity: deque = field(default_factory=lambda: deque(maxlen=200))
    rumination: deque = field(default_factory=lambda: deque(maxlen=200))
    quality_flags: deque = field(default_factory=lambda: deque(maxlen=200))  # (ts, quality_status)
    cv_events: deque = field(default_factory=lambda: deque(maxlen=200))  # (ts, kind, label)
    last_packet_ts: float | None = None
    last_cv_ts: float | None = None
    stale_alerted: bool = False  # device_offline срабатывает один раз до появления нового пакета


def utc_ts(dt: datetime | None = None) -> float:
    if dt is None:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


class HybridDetector:
    def __init__(self, window_sec: int, cooldown_sec: int, stale_after_sec: int,
                 hr_baselines: dict[int, tuple[float, float]] | None = None):
        self.window_sec = window_sec
        self.cooldown_sec = cooldown_sec
        self.stale_after_sec = stale_after_sec
        self.hr_baselines = hr_baselines or {}
        self.windows: dict[int, CowWindow] = defaultdict(CowWindow)
        self._last_fire: dict[tuple[int, str], tuple[float, str]] = {}  # (cow, type) -> (ts, severity)
        self.model = None
        MODELS_DIR.mkdir(exist_ok=True)

    # ---------- модель ----------

    def fit_or_load(self, db_rows: list[tuple[float, float, float]] | None = None,
                    force_refit: bool = False) -> None:
        """Обучает IsolationForest на нормальных профилях (из БД + синтетика) или загружает."""
        import joblib
        from sklearn.ensemble import IsolationForest

        if IFOREST_PATH.exists() and not force_refit:
            try:
                self.model = joblib.load(IFOREST_PATH)
                log.info("IsolationForest загружен из %s", IFOREST_PATH)
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("Не удалось загрузить iforest.joblib (%s) — переобучение", exc)

        import random

        rng = random.Random(42)
        X = []
        # Синтетический клинический baseline нормы
        for _ in range(400):
            hr = rng.uniform(55, 85)
            hr_std = rng.uniform(2, 6)
            delta = rng.uniform(-8, 8)
            temp = rng.uniform(38.2, 39.2)
            activity = rng.uniform(20, 50)
            rumination = rng.uniform(40, 75)
            passages = rng.randint(0, 2)
            X.append([hr, hr + 2, hr - 2, hr_std, delta, temp,
                      activity, rumination, 0.0, passages, 0.0])
        # Реальные «нормальные» точки из БД (value в норме)
        for hr_mean, temp, activity in db_rows or []:
            X.append(self._vector_from_raw(hr_mean, hr_mean, hr_mean, 3.0, 0.0, temp, activity,
                                           DEFAULT_RUMINATION_NORM, 0.0, 1, 0.0))

        self.model = IsolationForest(n_estimators=100, contamination=0.15, random_state=42)
        self.model.fit(X)
        joblib.dump(self.model, IFOREST_PATH)
        log.info("IsolationForest обучен на %d профилях, сохранён в %s", len(X), IFOREST_PATH)

    def _vector_from_raw(self, hr_mean, hr_max, hr_min, hr_std, hr_z,
                         temp, activity, rumination, seconds_since, cv_passages, cv_stall) -> list[float]:
        return [hr_mean, hr_max, hr_min, hr_std, hr_z, temp, activity, rumination,
                seconds_since, cv_passages, cv_stall]

    # ---------- окна ----------

    def window(self, cow_id: int) -> CowWindow:
        return self.windows[cow_id]

    def ingest_telemetry(self, cow_id: int, metric_type: str, value: float | None,
                         quality_status: str, ts: datetime) -> None:
        w = self.window(cow_id)
        t = utc_ts(ts)
        if metric_type == "heart_rate" and value is not None:
            w.hr.append((t, value))
        elif metric_type == "temperature" and value is not None:
            w.temp.append((t, value))
        elif metric_type == "activity" and value is not None:
            w.activity.append((t, value))
        elif metric_type == "rumination" and value is not None:
            w.rumination.append((t, value))
        w.quality_flags.append((t, quality_status))
        w.last_packet_ts = t
        w.stale_alerted = False  # связь восстановилась — разрешаем будущий алерт о потере

    def ingest_cv_event(self, cow_id: int | None, payload: dict, ts: datetime | None = None) -> None:
        if cow_id is None:
            return
        w = self.window(cow_id)
        t = utc_ts(ts)
        for crossing in payload.get("zone_crossings") or []:
            direction = crossing.get("zone_crossing")
            label = crossing.get("local_label", "?")
            w.cv_events.append((t, direction, label))
        w.last_cv_ts = t

    # ---------- признаки ----------

    def _baseline(self, cow_id: int) -> tuple[float, float]:
        return self.hr_baselines.get(cow_id, (DEFAULT_HR_MEAN, DEFAULT_HR_STD))

    def extract_features(self, cow_id: int, now: float | None = None) -> dict:
        now = now or utc_ts()
        w = self.window(cow_id)
        cutoff = now - self.window_sec

        hr = [v for t, v in w.hr if t >= cutoff]
        temps = [v for t, v in w.temp if t >= cutoff]
        acts = [v for t, v in w.activity if t >= cutoff]
        rums = [v for t, v in w.rumination if t >= cutoff]
        cvs = [(t, kind, label) for t, kind, label in w.cv_events if t >= cutoff]

        base_mean, base_std = self._baseline(cow_id)

        def mean(xs):
            return statistics.fmean(xs) if xs else None

        hr_mean = mean(hr)
        hr_max = max(hr) if hr else None
        hr_min = min(hr) if hr else None
        hr_std = statistics.pstdev(hr) if len(hr) > 1 else 0.0
        hr_delta = (hr[-1] - hr[0]) if len(hr) >= 2 else 0.0
        hr_zscore = ((hr_mean - base_mean) / base_std) if hr_mean is not None and base_std > 0 else 0.0

        seconds_since = (now - w.last_packet_ts) if w.last_packet_ts else 0.0

        # zone stall: был вход в зону без последующего выхода той же особи в окне
        stall = False
        last_in: dict[str, float] = {}
        for t, kind, label in cvs:
            if kind == "in":
                last_in[label] = t
            elif kind == "out" and label in last_in:
                last_in.pop(label)
        stall = bool(last_in)

        feats = {
            "hr_mean": round(hr_mean, 2) if hr_mean is not None else None,
            "hr_max": hr_max,
            "hr_min": hr_min,
            "hr_std": round(hr_std, 2),
            "hr_delta": round(hr_delta, 2),
            "hr_zscore": round(hr_zscore, 2),
            "temp_latest": temps[-1] if temps else None,
            "activity_mean": round(mean(acts), 1) if acts else None,
            "rumination_mean": round(mean(rums), 1) if rums else None,
            "seconds_since_last_packet": round(seconds_since, 1),
            "cv_passages_window": len(cvs),
            "cv_zone_stall_flag": 1.0 if stall else 0.0,
        }
        return feats

    def _ml_score(self, feats: dict) -> tuple[float, bool]:
        """(decision_function, is_anomaly). Если модель не готова — (0.0, False)."""
        if self.model is None:
            return 0.0, False
        row = [feats["hr_mean"] or 66, feats["hr_max"] or 66, feats["hr_min"] or 66,
               feats["hr_std"], feats["hr_delta"], feats["temp_latest"] or 38.6,
               feats["activity_mean"] or 35, feats["rumination_mean"] or 55,
               min(feats["seconds_since_last_packet"], 600), feats["cv_passages_window"],
               feats["cv_zone_stall_flag"]]
        try:
            score = float(self.model.decision_function([row])[0])
            is_anom = self.model.predict([row])[0] == -1
            return round(score, 4), bool(is_anom)
        except Exception as exc:  # noqa: BLE001
            log.warning("IsolationForest ошибка: %s", exc)
            return 0.0, False

    # ---------- cooldown / эскалация ----------

    def _cooldown_ok(self, cow_id: int, anomaly_type: str, severity: str, now: float) -> bool:
        key = (cow_id, anomaly_type)
        if key not in self._last_fire:
            return True
        last_ts, last_sev = self._last_fire[key]
        escalated = SEVERITY_RANK.get(severity, 0) > SEVERITY_RANK.get(last_sev, 0)
        if escalated:
            return True  # эскалация уровня сбрасывает cooldown
        return (now - last_ts) >= self.cooldown_sec

    def _mark_fired(self, cow_id: int, anomaly_type: str, severity: str, now: float) -> None:
        self._last_fire[(cow_id, anomaly_type)] = (now, severity)

    # ---------- правила (уровень 1) ----------

    def _rules(self, cow_id: int, f: dict, ml_anom: bool) -> list[tuple[str, str, str]]:
        """Возвращает [(anomaly_type, severity, rule_description)]."""
        out = []
        hr_mean = f["hr_mean"]
        hr_n = 0  # заполним снаружи через window в evaluate

        if hr_mean is not None:
            if hr_mean > 105:
                sev = "critical" if hr_mean > 125 else "high"
                out.append((TACHYCARDIA, sev,
                            f"Средний пульс {hr_mean} bpm за окно (z={f['hr_zscore']}, рост +{f['hr_delta']} bpm)"))
            elif f["hr_zscore"] > 2.5 and f["hr_delta"] > 20:
                out.append((TACHYCARDIA, "high",
                            f"Резкий рост пульса +{f['hr_delta']} bpm при z={f['hr_zscore']}"))

            if hr_mean < 45:
                out.append((BRADYCARDIA, "high", f"Средний пульс {hr_mean} bpm — ниже клинического порога 45"))

        temp = f["temp_latest"]
        if temp is not None:
            if temp > 39.5:
                out.append((HYPERTHERMIA, "critical", f"Температура {temp} °C — выше 39.5 °C"))
            elif temp > 39.3 and hr_mean is not None and hr_mean > 95:
                out.append((HYPERTHERMIA, "critical",
                            f"Связка: пульс {hr_mean} bpm + температура {temp} °C"))

        rum = f["rumination_mean"]
        ml_confirms = ml_anom or f.get("_ml_score", 0) < 0
        if rum is not None and rum < DEFAULT_RUMINATION_NORM * 0.7 and ml_confirms:
            out.append((ACIDOSIS, "medium",
                        f"Жвачка {rum} мин/ч — падение >30% от нормы, ML подтверждает аномалию "
                        f"(score {f.get('_ml_score')})"))

        if f["cv_zone_stall_flag"] and ((f["hr_zscore"] or 0) > 1.5 or (f["activity_mean"] is not None and f["activity_mean"] < 15)):
            out.append((ZONE_STALL, "critical",
                        "Fusion: животное задержано в зоне без выхода + отклонение пульса/активности"))

        if f["seconds_since_last_packet"] > self.stale_after_sec and f["seconds_since_last_packet"] < 86400:
            w = self.windows.get(cow_id)
            if w is None or not w.stale_alerted:  # один раз до появления нового пакета
                if w is not None:
                    w.stale_alerted = True
                out.append((DEVICE_OFFLINE, "low",
                            f"Нет пакетов от датчика {f['seconds_since_last_packet']:.0f} сек"))

        return out

    # ---------- главная точка входа ----------

    def evaluate(self, cow_id: int, now: float | None = None) -> list[dict]:
        """Считает фичи, гоняет правила + IsolationForest, учитывает cooldown."""
        now = now or utc_ts()
        f = self.extract_features(cow_id, now)
        ml_score, ml_anom = self._ml_score(f)
        f["_ml_score"] = ml_score
        anomalies = []

        w = self.window(cow_id)
        cutoff = now - self.window_sec
        hr_n = sum(1 for t, _v in w.hr if t >= cutoff)

        for anomaly_type, severity, rule in self._rules(cow_id, f, ml_anom):
            # подтверждение длительности: нужно >=2 замера пульса в окне
            if anomaly_type in (TACHYCARDIA, BRADYCARDIA) and hr_n < 2:
                continue
            if anomaly_type == ACIDOSIS and not (ml_anom or ml_score < 0):
                continue
            if not self._cooldown_ok(cow_id, anomaly_type, severity, now):
                continue
            self._mark_fired(cow_id, anomaly_type, severity, now)
            anomalies.append({
                "anomaly_type": anomaly_type,
                "severity": severity,
                "cow_id": cow_id,
                "rule": rule,
                "features": {k: v for k, v in f.items() if not k.startswith("_")},
                "z_score": f["hr_zscore"],
                "ml_anomaly_score": ml_score,
                "ml_is_anomaly": ml_anom,
                "detected_at": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
            })
        return anomalies
