"""Тесты Фазы 7: 6 сценариев детектора, IsolationForest, cooldown, эскалация."""
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ["STARTSTADA_DB"] = str(PROJECT_ROOT / "test_phase7.db")

from ml_pipeline.detector import (  # noqa: E402
    ACIDOSIS,
    BRADYCARDIA,
    DEVICE_OFFLINE,
    HYPERTHERMIA,
    TACHYCARDIA,
    ZONE_STALL,
    HybridDetector,
    IFOREST_PATH,
)


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    from backend.app.database import Base, engine
    from backend.app import models  # noqa: F401

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture()
def det():
    """Детектор с коротким cooldown для быстрых тестов."""
    return HybridDetector(window_sec=12, cooldown_sec=1, stale_after_sec=30)


def ts_ago(seconds: float, now: float) -> datetime:
    return datetime.fromtimestamp(now - seconds, tz=timezone.utc)


def feed_hr(det, cow, values, now, step=2.0, baseline=None):
    """Кормит окно пульсом: values — список (value, seconds_ago)."""
    for v, ago in values:
        det.ingest_telemetry(cow, "heart_rate", v, "ok", ts_ago(ago, now))
    if baseline:
        det.hr_baselines[cow] = baseline


# ---------- 1. Тахикардия ----------

def test_tachycardia_high(det):
    now = time.time()
    feed_hr(det, 1, [(110, 8), (112, 6), (115, 4), (118, 2)], now, baseline=(66, 6))
    anomalies = det.evaluate(1, now=now)
    tachy = [a for a in anomalies if a["anomaly_type"] == TACHYCARDIA]
    assert tachy and tachy[0]["severity"] in ("high", "critical")
    assert tachy[0]["features"]["hr_mean"] > 105


def test_tachycardia_critical_extreme(det):
    now = time.time()
    feed_hr(det, 2, [(138, 8), (142, 6), (145, 4), (148, 2)], now, baseline=(66, 6))
    anomalies = det.evaluate(2, now=now)
    tachy = [a for a in anomalies if a["anomaly_type"] == TACHYCARDIA]
    assert tachy and tachy[0]["severity"] == "critical"


def test_tachycardia_zscore_delta_path(det):
    now = time.time()
    # базовая линия очень узкая: z-score быстро растёт
    feed_hr(det, 3, [(70, 10), (72, 8), (98, 5), (99, 2)], now, baseline=(66, 3))
    anomalies = det.evaluate(3, now=now)
    tachy = [a for a in anomalies if a["anomaly_type"] == TACHYCARDIA]
    assert tachy, "путь hr_zscore>2.5 и hr_delta>20 не сработал"
    assert tachy[0]["features"]["hr_delta"] > 20


def test_normal_hr_no_alert(det):
    now = time.time()
    feed_hr(det, 4, [(66, 8), (68, 6), (70, 4), (65, 2)], now, baseline=(66, 6))
    anomalies = det.evaluate(4, now=now)
    assert not [a for a in anomalies if a["anomaly_type"] == TACHYCARDIA]


# ---------- 2. Брадикардия ----------

def test_bradycardia_high(det):
    now = time.time()
    feed_hr(det, 5, [(40, 8), (42, 6), (41, 4), (39, 2)], now, baseline=(66, 6))
    anomalies = det.evaluate(5, now=now)
    brady = [a for a in anomalies if a["anomaly_type"] == BRADYCARDIA]
    assert brady and brady[0]["severity"] == "high"


# ---------- 3. Гипертермия ----------

def test_hyperthermia_critical(det):
    now = time.time()
    feed_hr(det, 6, [(70, 6), (72, 2)], now)
    det.ingest_telemetry(6, "temperature", 39.7, "ok", ts_ago(2, now))
    anomalies = det.evaluate(6, now=now)
    hyper = [a for a in anomalies if a["anomaly_type"] == HYPERTHERMIA]
    assert hyper and hyper[0]["severity"] == "critical"


def test_hyperthermia_pulse_temperature_combo(det):
    now = time.time()
    feed_hr(det, 7, [(100, 8), (102, 6), (101, 4), (103, 2)], now)
    det.ingest_telemetry(7, "temperature", 39.4, "ok", ts_ago(2, now))
    anomalies = det.evaluate(7, now=now)
    hyper = [a for a in anomalies if a["anomaly_type"] == HYPERTHERMIA]
    assert hyper and hyper[0]["severity"] == "critical"


# ---------- 4. Ацидоз (падение жвачки + ML) ----------

def test_acidosis_rumination_drop_with_ml(det):
    now = time.time()
    det.fit_or_load()  # обучаем IsolationForest
    # пульс с нормальной вариабельностью, чтобы профиль был «нормальным» во всех измерениях, кроме жвачки
    feed_hr(det, 8, [(62, 8), (70, 6), (66, 4), (74, 2)], now)
    det.ingest_telemetry(8, "rumination", 25, "ok", ts_ago(6, now))
    det.ingest_telemetry(8, "rumination", 22, "ok", ts_ago(2, now))
    anomalies = det.evaluate(8, now=now)
    acid = [a for a in anomalies if a["anomaly_type"] == ACIDOSIS]
    assert acid, "ацидоз не сработал (ML не подтвердил аномальность)"
    assert acid[0]["severity"] == "medium"
    assert acid[0]["ml_is_anomaly"] is True


# ---------- 5. Sensor Fusion zone stall ----------

def test_sensor_fusion_zone_stall(det):
    now = time.time()
    feed_hr(det, 9, [(92, 8), (95, 6), (94, 4), (96, 2)], now, baseline=(66, 6))
    det.ingest_cv_event(9, {"zone_crossings": [{"local_label": "Корова 01", "zone_crossing": "in"}]}, ts_ago(5, now))
    anomalies = det.evaluate(9, now=now)
    stall = [a for a in anomalies if a["anomaly_type"] == ZONE_STALL]
    assert stall and stall[0]["severity"] == "critical"
    assert stall[0]["features"]["cv_zone_stall_flag"] == 1.0


def test_zone_stall_requires_bio_deviation(det):
    now = time.time()
    feed_hr(det, 10, [(68, 8), (70, 2)], now, baseline=(66, 6))
    det.ingest_telemetry(10, "activity", 40, "ok", ts_ago(2, now))
    det.ingest_cv_event(10, {"zone_crossings": [{"local_label": "Корова 02", "zone_crossing": "in"}]}, ts_ago(5, now))
    anomalies = det.evaluate(10, now=now)
    assert not [a for a in anomalies if a["anomaly_type"] == ZONE_STALL], "stall без био-отклонения не должен срабатывать"


# ---------- 6. Device offline / stale ----------

def test_device_offline_stale(det):
    now = time.time()
    det.ingest_telemetry(11, "heart_rate", 66, "ok", ts_ago(60, now))
    det.ingest_telemetry(11, "temperature", 38.5, "ok", ts_ago(45, now))
    anomalies = det.evaluate(11, now=now)
    offline = [a for a in anomalies if a["anomaly_type"] == DEVICE_OFFLINE]
    assert offline and offline[0]["severity"] == "low"


def test_offline_quality_flag_path(det):
    now = time.time()
    det.ingest_telemetry(12, "heart_rate", 0, "offline", ts_ago(5, now))
    det.ingest_telemetry(12, "heart_rate", None, "offline", ts_ago(2, now))
    features = det.extract_features(12, now=now)
    assert features["seconds_since_last_packet"] < 30  # пакеты приходили, но с флагом offline
    # флаг качества виден в окне (используется диспетчером воркера)


# ---------- IsolationForest ----------

def test_iforest_trains_loads_and_flags_extreme(det):
    det.fit_or_load(force_refit=True)
    assert det.model is not None
    assert IFOREST_PATH.exists()

    # Повторная загрузка — из файла, без переобучения
    det2 = HybridDetector(window_sec=12, cooldown_sec=1, stale_after_sec=30)
    det2.fit_or_load()
    assert det2.model is not None

    # Экстремальный профиль должен быть помечен аномальным
    feats = {
        "hr_mean": 140.0, "hr_max": 145.0, "hr_min": 135.0, "hr_std": 4.0,
        "hr_delta": 40.0, "hr_zscore": 12.0, "temp_latest": 40.2,
        "activity_mean": 5.0, "rumination_mean": 10.0,
        "seconds_since_last_packet": 0.0, "cv_passages_window": 0,
        "cv_zone_stall_flag": 0.0,
    }
    score, is_anom = det._ml_score(feats)
    assert is_anom, f"экстремальный профиль не помечен аномальным (score={score})"

    # Нормальный профиль — не аномальный
    normal = {
        "hr_mean": 66.0, "hr_max": 70.0, "hr_min": 62.0, "hr_std": 3.0,
        "hr_delta": 2.0, "hr_zscore": 0.2, "temp_latest": 38.6,
        "activity_mean": 35.0, "rumination_mean": 55.0,
        "seconds_since_last_packet": 0.0, "cv_passages_window": 1,
        "cv_zone_stall_flag": 0.0,
    }
    _, normal_anom = det._ml_score(normal)
    assert not normal_anom


# ---------- Cooldown и эскалация ----------

def test_cooldown_suppresses_repeat(det):
    now = time.time()
    feed_hr(det, 20, [(110, 8), (115, 6), (118, 4), (120, 2)], now, baseline=(66, 6))
    first = det.evaluate(20, now=now)
    assert [a for a in first if a["anomaly_type"] == TACHYCARDIA]
    # сразу повторно — cooldown 1 сек ещё не истёк
    second = det.evaluate(20, now=now + 0.3)
    assert not [a for a in second if a["anomaly_type"] == TACHYCARDIA]
    # после истечения cooldown — снова срабатывает
    third = det.evaluate(20, now=now + 1.5)
    assert [a for a in third if a["anomaly_type"] == TACHYCARDIA]


def test_escalation_resets_cooldown():
    det = HybridDetector(window_sec=12, cooldown_sec=25, stale_after_sec=30)  # боевой cooldown
    now = time.time()
    feed_hr(det, 21, [(110, 8), (112, 6), (115, 4), (118, 2)], now, baseline=(66, 6))
    first = det.evaluate(21, now=now)
    assert first[0]["severity"] == "high"
    # пульс скакнул до 155+ — эскалация пробивает cooldown
    feed_hr(det, 21, [(155, 3), (160, 1)], now)
    second = det.evaluate(21, now=now + 2)
    esc = [a for a in second if a["anomaly_type"] == TACHYCARDIA]
    assert esc and esc[0]["severity"] == "critical", "эскалация medium/high -> critical должна сбрасывать cooldown"


def test_features_vector_complete(det):
    now = time.time()
    feed_hr(det, 22, [(70, 8), (75, 2)], now)
    det.ingest_telemetry(22, "temperature", 38.7, "ok", ts_ago(2, now))
    det.ingest_telemetry(22, "activity", 30, "ok", ts_ago(2, now))
    det.ingest_telemetry(22, "rumination", 50, "ok", ts_ago(2, now))
    f = det.extract_features(22, now=now)
    for key in ("hr_mean", "hr_max", "hr_min", "hr_std", "hr_delta", "hr_zscore",
                "temp_latest", "activity_mean", "rumination_mean",
                "seconds_since_last_packet", "cv_passages_window", "cv_zone_stall_flag"):
        assert key in f, f"нет признака {key}"
        assert f[key] is not None, f"признак {key} is None"
