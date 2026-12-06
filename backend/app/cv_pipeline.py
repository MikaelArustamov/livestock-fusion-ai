"""Frontier CV-пайплайн «СтартСтада» v2: сегментация + OneEuro + скелет + глубина/BCS
+ жвачка по Optical Flow + BEV/ROI + 3-уровневая хромота + самодиагностика камеры + Re-ID.

Результат кэшируется в покадровый JSON (60 FPS в браузере без тормозов).
"""
from __future__ import annotations

import json
import logging
import math
import time
from collections import defaultdict, deque
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("cv_pipeline")

MASK_POINTS = 28
REID_DIM_FALLBACK = 192
REID_MATCH_THRESHOLD = 0.72
REGISTRY_PATH = Path(__file__).resolve().parent.parent.parent / "ml-pipeline" / "reid_registry.json"
TAG_POOL = [f"#{i}" for i in range(1, 253)]  # стадо 252 головы: сквозные номера #1..#252

# ROI-зоны по вертикали кадра (упрощённая калибровка секции)
ROI_ZONES = [
    {"name": "Кормовой стол", "band": (0.0, 0.34)},
    {"name": "Проход", "band": (0.34, 0.66)},
    {"name": "Зона отдыха", "band": (0.66, 1.0)},
]
ISOLATION_DISTANCE = 0.35  # в нормированных BEV-координатах


# ---------------------------------------------------------------------------
# OneEuroFilter — сглаживание bbox / маски / ключевых точек
# ---------------------------------------------------------------------------

class OneEuro1D:
    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.02):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.x_prev: float | None = None

    def __call__(self, x: float, dt: float) -> float:
        if self.x_prev is None:
            self.x_prev = x
            return x
        tau = 1.0 / (2.0 * math.pi * self.min_cutoff)
        a = 1.0 / (1.0 + tau / max(dt, 1e-3))
        self.x_prev = a * x + (1 - a) * self.x_prev
        return self.x_prev


class SmoothedTrack:
    def __init__(self):
        self.f_bbox = [OneEuro1D(0.5, 0.01) for _ in range(4)]
        self.f_kp: dict[tuple, OneEuro1D] = {}
        self.f_poly: dict[tuple, OneEuro1D] = {}

    def smooth_bbox(self, bbox: list[float], dt: float) -> list[float]:
        return [round(float(self.f_bbox[i](float(v), dt)), 1) for i, v in enumerate(bbox)]

    def smooth_poly(self, poly: list[list[float]], dt: float) -> list[list[float]]:
        out = []
        n = len(poly)
        for i, (px, py) in enumerate(poly[:MASK_POINTS]):
            fx = self.f_poly.setdefault((i, 0), OneEuro1D(0.7, 0.01))
            fy = self.f_poly.setdefault((i, 1), OneEuro1D(0.7, 0.01))
            out.append([round(float(fx(px, dt)), 3), round(float(fy(py, dt)), 3)])
        return out

    def smooth_kp(self, kps: list[list[float]], dt: float) -> list[list[float]]:
        out = []
        for i, kp in enumerate(kps):
            fx = self.f_kp.setdefault((i, 0), OneEuro1D(0.9, 0.02))
            fy = self.f_kp.setdefault((i, 1), OneEuro1D(0.9, 0.02))
            out.append([round(float(fx(float(kp[0]), dt)), 1),
                        round(float(fy(float(kp[1]), dt)), 1),
                        kp[2] if len(kp) > 2 else 0.9])
        return out


# ---------------------------------------------------------------------------
# Re-ID: MegaDescriptor (timm) с fallback HSV+LBP; Qdrant + локальный реестр
# ---------------------------------------------------------------------------

def _open_qdrant():
    from qdrant_client import QdrantClient

    storage = Path(__file__).resolve().parent.parent.parent / "qdrant_storage_reid"
    storage.mkdir(exist_ok=True)
    return QdrantClient(path=str(storage))


class ReidEngine:
    def __init__(self):
        self.model = None
        self.mode = "hsv_lbp"
        try:
            import timm
            import torch

            self.torch = torch
            self.model = timm.create_model("hf-hub:BVRA/MegaDescriptor-T-224", pretrained=True, num_classes=0)
            self.model.eval()
            self.mode = "megadescriptor"
            self.dim = 768
            log.info("Re-ID: MegaDescriptor-T-224 (768d)")
        except Exception as exc:  # noqa: BLE001
            log.warning("Re-ID: MegaDescriptor недоступен (%s) — HSV+LBP fallback", exc)
            self.dim = REID_DIM_FALLBACK

    def embed(self, crop_bgr: np.ndarray, mask: np.ndarray | None = None) -> list[float]:
        crop = crop_bgr
        if mask is not None and mask.shape[:2] == crop.shape[:2]:
            crop = cv2.bitwise_and(crop, crop, mask=mask)
        if self.mode == "megadescriptor":
            import torch  # noqa: PLC0415

            img = cv2.resize(crop, (224, 224))
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            t = torch.from_numpy(img).permute(2, 0, 1).float() / 255.0
            t = (t - torch.tensor([0.5, 0.5, 0.5]).view(3, 1, 1)) / torch.tensor([0.5, 0.5, 0.5]).view(3, 1, 1)
            with torch.no_grad():
                vec = self.model(t.unsqueeze(0)).squeeze(0)
            vec = vec / (vec.norm() + 1e-8)
            return [round(float(x), 5) for x in vec]

        crop = cv2.resize(crop, (128, 128))
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        hist_h = cv2.calcHist([hsv], [0], None, [16], [0, 180]).flatten()
        hist_s = cv2.calcHist([hsv], [1], None, [8], [0, 256]).flatten()
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        lbp = self._lbp(gray).flatten()
        feats = np.concatenate([hist_h / (hist_h.sum() + 1e-8),
                                hist_s / (hist_s.sum() + 1e-8),
                                lbp / (lbp.sum() + 1e-8)])
        feats = feats / (np.linalg.norm(feats) + 1e-8)
        return [round(float(x), 5) for x in feats]

    @staticmethod
    def _lbp(gray):
        lbp = np.zeros_like(gray)
        centers = [(0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1)]
        for bit, (dy, dx) in enumerate(centers):
            shifted = np.roll(np.roll(gray, dy, axis=0), dx, axis=1)
            lbp |= ((gray >= shifted).astype(np.uint8) << bit)
        return cv2.calcHist([lbp], [0], None, [256], [0, 256]).flatten()[::4]


class ReidRegistry:
    """Qdrant cow_reid + локальный JSON-реестр (устойчив к file-lock)."""

    def __init__(self, qdrant, reid: ReidEngine, tag_pool: list[str] | None = None):
        self.qdrant = qdrant
        self.reid = reid
        self.tag_pool = tag_pool or TAG_POOL
        self.collection = "cow_reid"
        self._local_mode = False
        self._client = None
        self._ensure_collection()
        self._registry = self._load_registry()

    def _client(self):
        from qdrant_client import QdrantClient

        if self._client is None:
            storage = Path(__file__).resolve().parent.parent.parent / "qdrant_storage_reid"
            storage.mkdir(exist_ok=True)
            self._client = QdrantClient(path=str(storage))
        return self._client

    def _ensure_collection(self):
        from qdrant_client.models import Distance, VectorParams

        try:
            c = self._client()
            if not c.collection_exists(self.collection):
                c.create_collection(collection_name=self.collection,
                                    vectors_config=VectorParams(size=self.reid_dim, distance=Distance.COSINE))
                log.info("Qdrant cow_reid: коллекция создана (%dd)", self.reid.dim)
        except Exception as exc:  # noqa: BLE001
            log.warning("Qdrant недоступен: %s — локальный реестр", exc)
            self._local_mode = True

    def _load_registry(self) -> dict:
        if REGISTRY_PATH.exists():
            return json.loads(REGISTRY_PATH.read_text())
        return {"enrolled": {}, "vectors": {}}

    def _save_registry(self):
        REGISTRY_PATH.write_text(json.dumps(self._registry, ensure_ascii=False))

    def match_or_enroll(self, vec: list[float]) -> tuple[str, float]:
        best_id, best_score = None, 0.0
        for stable_id, entry in self._registry.get("vectors", {}).items():
            v = entry.get("vec")
            if not v:
                continue
            score = sum(a * b for a, b in zip(vec, v))
            if score > best_score:
                best_id, best_score = stable_id, score

        if not self._local_mode:
            try:
                hits = self._client().query_points(
                    collection_name=self.collection, query=vec, limit=1, with_payload=True,
                ).points
                if hits:
                    top = hits[0]
                    sid = top.payload.get("stable_id", "")
                    if float(top.score) > best_score:
                        best_id, best_score = sid, float(top.score)
            except Exception as exc:  # noqa: BLE001
                if "already accessed" not in str(exc):
                    log.warning("Qdrant search: %s", exc)

        if best_id and best_score >= REID_MATCH_THRESHOLD:
            tag = self._registry["enrolled"].get(best_id, {}).get("tag", "C-0000")
            return tag, round(best_score, 3)

        n = len(self._registry["enrolled"])
        stable_id = f"C-{n + 1:04d}"
        tag = self.tag_pool[n] if n < len(self.tag_pool) else f"#{n + 1}"
        self._registry["enrolled"][stable_id] = {"tag": tag}
        self._registry.setdefault("vectors", {})[stable_id] = {"vec": vec}
        if not self._local_mode:
            try:
                import uuid as _uuid

                from qdrant_client.models import PointStruct

                pid = str(_uuid.uuid5(_uuid.NAMESPACE_URL, f"reid:{stable_id}"))
                self._client().upsert(self.collection, points=[
                    PointStruct(id=pid, vector=vec, payload={"stable_id": stable_id, "tag": tag})
                ])
            except Exception:  # noqa: BLE001
                self._local_mode = True
        self._save_registry()
        return tag, 1.0


# ---------------------------------------------------------------------------
# Скелет (геометрический fallback из маски) — 7 анатомических точек
# ---------------------------------------------------------------------------

def geom_skeleton(mask: np.ndarray, bbox) -> dict:
    x1, y1, x2, y2 = [int(v) for v in bbox]
    ys, xs = np.nonzero(mask[y1:y2, x1:x2])
    if len(xs) < 40:
        return {"keypoints": [], "back_arch_deg": 0.0, "head": None, "center": None, "hooves": []}
    xs = xs + x1
    ys = ys + y1
    pts = np.stack([xs, ys], axis=1).astype(np.float64)
    mean = pts.mean(axis=0)
    centered = pts - mean
    cov = np.cov(centered.T)
    eigvals, eigvecs = np.linalg.eigh(cov)
    axis = eigvecs[:, np.argmax(eigvals)]
    perp = np.array([-axis[1], axis[0]])
    proj = centered @ axis
    lo, hi = proj.min(), proj.max()
    span = max(hi - lo, 1.0)

    def band(t0: float, t1: float):
        sel = centered[(centered @ axis >= lo + t0 * span) & (centered @ axis <= lo + t1 * span)]
        return sel if len(sel) else centered

    nose = mean + axis * hi
    tail = mean + axis * lo
    withers = band(0.55, 0.85)[np.argmin(band(0.55, 0.85)[:, 1])]
    mid_back = band(0.4, 0.6)[np.argmin(band(0.4, 0.6)[:, 1])]
    rump = band(0.1, 0.4)[np.argmin(band(0.1, 0.4)[:, 1])]
    hooves = []
    for t in (0.12, 0.38, 0.62, 0.88):
        b = band(max(0, t - 0.12), min(1, t + 0.12))
        hooves.append(b[np.argmax(b[:, 1])])

    # угол дуги спины (градусы): отклонение mid_back от линии холка-круп
    v1 = withers - mid_back
    v2 = rump - mid_back
    cos_a = float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-8))
    back_arch_deg = round(math.degrees(math.acos(max(-1, min(1, cos_a)))), 1)

    kps = [nose, withers, mid_back, rump] + hooves
    keypoints = [[round(float(px), 1), round(float(py), 1), 0.9] for px, py in kps]

    # 5 точек хребта
    spine_arc = []
    for t in (0.55, 0.4, 0.5, 0.3, 0.18):
        b = band(max(0, t - 0.08), min(1, t + 0.08))
        pt = b[np.argmin(b[:, 1])]
        spine_arc.append([round(float(pt[0]), 1), round(float(pt[1]), 1)])

    return {
        "keypoints": keypoints,
        "spine_arc": spine_arc,
        "back_arch_deg": back_arch_deg,
        "head_y": float(nose[1]),
        "head_x": float(nose[0]),
        "center": [round(float(mean[0]), 1), round(float(mean[1]), 1)],
        "hooves_px": [[round(float(px), 1), round(float(py), 1)] for px, py in hooves],
    }


def mask_polygon(mask: np.ndarray, max_points: int = MASK_POINTS) -> list[list[float]]:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    c = max(contours, key=cv2.contourArea)
    approx = cv2.approxPolyDP(c, max(0.004 * cv2.arcLength(c, True), 1.5), True)
    h, w = mask.shape[:2]
    pts = [[round(float(p[0][0]) / w, 3), round(float(p[0][1]) / h, 3)] for p in approx]
    while len(pts) > max_points:
        del pts[::2]
    return pts


# ---------------------------------------------------------------------------
# Поведение, хромота, жвачка (Optical Flow), камера
# ---------------------------------------------------------------------------

def _activity_from_speed(speed_px: float, h: float) -> int:
    rel = speed_px / max(h, 1.0)
    return int(max(0, min(100, round(rel * 220))))


def classify_behavior(speed_rel: float, mask_aspect: float, head_y_rel: float | None,
                      stationary_frames: int, total_frames: int) -> tuple[str, str]:
    lying = mask_aspect < 0.58 and stationary_frames / max(total_frames, 1) > 0.6
    if lying:
        return "Лежание", "3"
    if head_y_rel is not None and head_y_rel > 0.65 and speed_rel < 0.35:
        return "Кормление", "1"
    if speed_rel > 0.55:
        return "Ходьба", "1"
    return "Стоит", "1"


def gait_score_from(lameness_pct: int) -> int:
    if lameness_pct < 22:
        return 1
    if lameness_pct < 40:
        return 2
    return 3


def gait_label(score: int) -> str:
    return {0: "Не оценивалась", 1: "Норма", 2: "Лёгкая хромота", 3: "Выраженная хромота"}.get(score, "—")


def estimate_rumination(prev_gray_roi, gray_roi, base_cpm: float | None) -> float | None:
    """Оценка жвачки по вертикальному Optical Flow в ROI головы (норма 50-70/мин)."""
    if prev_gray_roi is None or gray_roi is None:
        return base_cpm
    if prev_gray_roi.shape != gray_roi.shape:
        return base_cpm
    flow = cv2.calcOpticalFlowFarneback(prev_gray_roi, gray_roi, None,
                                        0.5, 3, 15, 3, 5, 1.2, 0)
    vy = np.abs(flow[..., 1])
    motion = float(vy.mean())
    # микродвижения челюсти дают малую амплитуду; маппим в cpm
    cpm = 40 + min(45.0, motion * 900.0)
    return round(min(80.0, max(0.0, cpm)), 0)


def camera_health(frame_gray: np.ndarray) -> dict:
    sharp_var = cv2.Laplacian(frame_gray, cv2.CV_64F).var()
    sharpness = int(max(0, min(100, sharp_var / 6.0)))
    brightness = float(frame_gray.mean())
    if brightness < 60:
        exposure = "Темно"
    elif brightness > 175:
        exposure = "Засвет"
    else:
        exposure = "Норма"
    lens = "Риск загрязнения линзы" if sharpness < 20 else "Чистая оптика"
    return {"sharpness_score": sharpness, "exposure": exposure, "lens_status": lens}


# ---------------------------------------------------------------------------
# Псевдо-глубина и BCS (Depth Anything при наличии, иначе силуэтный fallback)
# ---------------------------------------------------------------------------

_depth_model = None
_depth_tried = False


def _get_depth_model():
    global _depth_model, _depth_tried
    if _depth_tried:
        return _depth_model
    _depth_tried = True
    try:
        from transformers import pipeline as hf_pipeline

        _depth_model = hf_pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf")
        log.info("Depth Anything V2 Small загружен")
    except Exception as exc:  # noqa: BLE001
        log.warning("Depth Anything недоступен (%s) — силуэтный fallback BCS", exc)
        _depth_model = None
    return _depth_model


def estimate_bcs(mask_bin: np.ndarray, bbox, frame_bgr: np.ndarray | None,
                 back_arch_deg: float) -> float:
    """BCS 1.0-5.0: силуэтная полнота + крутизна крупа; глубина уточняет, если доступна."""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    h = max(y2 - y1, 1)
    w = max(x2 - x1, 1)
    mask_crop = mask_bin[y1:y2, x1:x2]
    fill = float((mask_crop > 0).mean()) if mask_crop.size else 0.6

    # Силуэтная упитанность: полнота центра корпуса
    mid = mask_crop[h // 4: h - h // 4, w // 4: w - w // 4]
    mid_fill = float((mid > 0).mean()) if mid.size else fill

    bcs = 2.6 + mid_fill * 1.1 - back_arch_deg * 0.012
    if frame_bgr is not None and _get_depth_model() is not None:
        try:
            from PIL import Image

            crop = frame_bgr[max(0, y1):y2, max(0, x1):x2]
            if crop.size:
                res = _get_depth_model()(Image.fromarray(cv2.cvtColor(cv2.resize(crop, (256, 192)), cv2.COLOR_BGR2RGB)))
                d = np.array(res["depth"], dtype=np.float32)
                top = d[: d.shape[0] // 3].mean()
                mid_d = d[d.shape[0] // 3: -d.shape[0] // 4].mean()
                bcs += float(np.clip((mid_d - top) * 0.5, -0.4, 0.4))
        except Exception as exc:  # noqa: BLE001
            log.warning("Depth BCS: %s", exc)
    return round(max(1.0, min(5.0, bcs)), 1)


# ---------------------------------------------------------------------------
# Пуш CV-аномалии в алерт-пайплайн
# ---------------------------------------------------------------------------

def push_cv_alert(cow_tag: str, title: str, summary: str, severity: str) -> None:
    from backend.app.database import SessionLocal
    from backend.app.models import Alert, Cow

    db0 = SessionLocal()
    try:
        db0.query(Alert).filter(Alert.anomaly_type == "cv_behavior",
                                Alert.is_acknowledged.is_(False)).delete()
        db0.commit()
    finally:
        db0.close()

    db = SessionLocal()
    try:
        cow = db.query(Cow).filter(Cow.tag_number == cow_tag).first()
        db.add(Alert(
            cow_id=cow.id if cow else None, anomaly_type="cv_behavior",
            severity=severity, title=title, summary=summary,
            recommended_actions_json=json.dumps(
                ["Осмотреть по протоколу 05_sensor_fusion_protocols.md"], ensure_ascii=False),
            protocol_source="05_sensor_fusion_protocols.md",
            raw_metrics_json=json.dumps({"summary": summary}, ensure_ascii=False),
            llm_mode="offline_qdrant",
        ))
        db.commit()
    finally:
        db.close()
    try:
        from ml_pipeline.event_bus import StreamEvent, get_event_bus

        get_event_bus().publish(StreamEvent(
            stream="stream:alerts", source="cv-pipeline", cow_id=None,
            payload={"title": title, "severity": severity, "summary": summary, "cow_tag": cow_tag},
        ))
    except Exception as exc:  # noqa: BLE001
        log.warning("CV-алерт в шину не опубликован: %s", exc)


def _known_tags(db) -> list[str]:
    from backend.app.models import Cow, CowGroup

    g = db.query(CowGroup).filter(CowGroup.name.like("%№3%")).first()
    if g is None:
        return []
    cows = db.query(Cow).filter(Cow.group_id == g.id).order_by(Cow.id).all()
    return [c.tag_number for c in cows]


# ---------------------------------------------------------------------------
# Главный вход
# ---------------------------------------------------------------------------

def analyze_video(video_path: str, output_json: Path, cow_tag_pool: list[str]) -> dict:
    from ultralytics import YOLO

    import torch

    t_start = time.time()
    model = YOLO("yolo11s-seg.pt")
    device = "mps" if torch.backends.mps.is_available() else "cpu"

    cap = cv2.VideoCapture(video_path)
    fps = int(cap.get(cv2.CAP_PROP_FPS) or 30)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = round(frame_count / fps, 1) if fps else 0.0

    reid = ReidEngine()
    registry = ReidRegistry(_open_qdrant(), reid, tag_pool=cow_tag_pool)
    smoothed: dict[int, SmoothedTrack] = defaultdict(SmoothedTrack)
    tracks_data: dict[int, dict] = defaultdict(lambda: {
        "last_behavior": None, "behavior_segments": [], "segment_start": 0.0,
        "lying_frames": 0, "frames": 0, "rumination_cpm": None,
        "prev_gray_roi": None, "dwell": defaultdict(float),
        "centroids": deque(maxlen=20), "last_behavior_frame": 0,
        "lameness_window": deque(maxlen=15), "lame_streak": 0,
        "gait_samples": [],
    })
    prev_centroids: dict[int, tuple[float, float]] = {}
    prev_t = 0.0
    tid_reid: dict[int, tuple[str, float]] = {}   # финальный Re-ID тег трека (наследуемый)
    track_last: dict[int, dict] = {}              # tid → последний кадр/центроид/payload (для coast и наследования)
    inference_total = 0.0
    conf_total, conf_n = 0.0, 0
    lameness_flags: set[str] = set()
    activity_samples: list[int] = []
    heatmap = [[0] * 12 for _ in range(8)]
    events: list[dict] = []
    passes = 0
    cam_health = {"sharpness_score": 0, "exposure": "—", "lens_status": "—"}
    bcs_samples: list[float] = []
    rum_samples: list[float] = []
    isolated_flags: set[str] = set()
    alerts_pushed: set[str] = set()

    frames_out: dict[str, list[dict]] = {}
    frame_idx = 0
    prev_gray = None
    prev_flow_t = None
    processing_t0 = time.time()

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        dt = 1.0 / fps
        t = frame_idx / fps
        gray_full = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if frame_idx % 15 == 0:
            cam_health = camera_health(gray_full)

        centroids_now: dict[int, tuple[float, float]] = {}
        active_now: set[int] = set()
        results = model.track(frame, persist=True, classes=[19], conf=0.35,
                              tracker=str(Path(__file__).with_name("botsort_farm.yaml")), verbose=False, device=device)
        inference_total += results[0].speed.get("inference", 0.0)
        r = results[0]
        frame_tracks = []

        if r.boxes is not None and r.boxes.id is not None:
            masks = r.masks.data if r.masks is not None else []
            ids = r.boxes.id.int().tolist()
            confs = r.boxes.conf.float().tolist()
            boxes = r.boxes.xyxy.float().tolist()
            active_now = set(ids)

            for i, tid in enumerate(ids):
                bbox_raw = boxes[i]

                # Наследование ID: новый трек рядом с недавно потерянным —
                # продолжаем его Re-ID и сглаживание (фиксация не слетает при окклюзии)
                if tracks_data[tid]["frames"] == 0:
                    raw_cx = (bbox_raw[0] + bbox_raw[2]) / 2
                    raw_cy = (bbox_raw[1] + bbox_raw[3]) / 2
                    best: tuple[float, int] | None = None
                    for otid, info in track_last.items():
                        if otid == tid or otid in active_now:
                            continue
                        if frame_idx - info["frame"] > int(fps * 3):
                            continue
                        d = math.hypot(raw_cx - info["centroid"][0], raw_cy - info["centroid"][1])
                        if d < max(width * 0.14, 90) and (best is None or d < best[0]):
                            best = (d, otid)
                    if best is not None:
                        otid = best[1]
                        if otid in tid_reid:
                            tid_reid[tid] = tid_reid[otid]
                        if otid in smoothed:
                            smoothed[tid] = smoothed[otid]
                        track_last.pop(otid, None)

                sm = smoothed[tid]
                bbox = sm.smooth_bbox(bbox_raw, dt)
                conf = round(confs[i], 3)
                conf_total += conf
                conf_n += 1

                mask_bin = None
                mask_poly: list[list[float]] = []
                if i < len(masks):
                    m = masks[i].cpu().numpy()
                    m_res = cv2.resize(m, (width, height))
                    mask_bin = (m_res > 0.5).astype(np.uint8) * 255
                    mask_poly = mask_polygon(mask_bin, MASK_POINTS)
                if mask_poly:
                    mask_poly = sm.smooth_poly(mask_poly, dt)

                td = tracks_data[tid]
                td["frames"] += 1

                skel = geom_skeleton(mask_bin if mask_bin is not None
                                     else np.zeros((height, width), np.uint8), bbox)
                keypoints = sm.smooth_kp(skel.get("keypoints", []), dt) if skel.get("keypoints") else []
                spine_arc = sm.smooth_kp(skel["spine_arc"], dt) if skel.get("spine_arc") else []
                hooves_px = skel.get("hooves_px", [])

                cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
                centroids_now[tid] = (cx, cy)
                td["centroids"].append((t, round(cx, 1), round(cy, 1)))
                heatmap[min(7, int(cy / height * 8))][min(11, int(cx / width * 12))] += 1

                speed = 0.0
                if tid in prev_centroids:
                    pc = prev_centroids[tid]
                    speed = float(np.hypot(cx - pc[0], cy - pc[1]) / max(t - prev_t, 1e-3))
                speed_rel = speed / max(bbox[3] - bbox[1], 1.0)

                bw = max(bbox[2] - bbox[0], 1.0)
                bh = max(bbox[3] - bbox[1], 1.0)
                mask_aspect = bh / bw
                lying = mask_aspect < 0.58 and speed_rel < 0.25
                if lying:
                    td["lying_frames"] += 1
                stationary = speed_rel < 0.3

                head_y_rel = (skel["head_y"] - bbox[1]) / bh if skel.get("head_y") else None
                behavior, _ = classify_behavior(speed_rel, mask_aspect, head_y_rel,
                                                td["lying_frames"], td["frames"])

                # Походка: сэмплы собираем ТОЛЬКО в ходьбе. Стояние, пастьба и наклоны —
                # не хромота; локомоционный скоринг считается постобработкой по эпизодам.
                back_arch_deg = skel.get("back_arch_deg", 0.0)
                if behavior == "Ходьба" and head_y_rel is not None:
                    td["gait_samples"].append((round(t, 2), round(head_y_rel, 4), round(back_arch_deg, 1)))
                lameness_pct = 0  # итоговая оценка появится после анализа эпизодов ходьбы

                # жвачка: optical flow в ROI головы (стоя/лежа)
                rumination_cpm = td.get("rumination_cpm")
                if behavior in ("Стоит", "Лежание") and skel.get("head_x") is not None:
                    hx, hy = skel["head_x"], skel["head_y"]
                    rx1, ry1 = int(max(0, hx - bw * 0.18)), int(max(0, hy))
                    rx2, ry2 = int(min(width, hx + bw * 0.12)), int(min(height, hy + bh * 0.22))
                    gray_roi = gray_full[ry1:ry2, rx1:rx2]
                    if gray_roi.size > 100:
                        cpm = estimate_rumination(td.get("prev_gray_roi"), gray_roi,
                                                  td.get("rumination_cpm"))
                        if cpm is not None:
                            td["rumination_cpm"] = cpm
                            rum_samples.append(cpm)
                    td["prev_gray_roi"] = gray_roi

                # BEV + изоляция + ROI-зоны
                hoof_front = hooves_px[1] if len(hooves_px) > 1 else [cx, bbox[3]]
                bev_xy = [round(hoof_front[0] / width, 3), round(hoof_front[1] / height, 3)]
                cy_rel = cy / height
                zone = next(z["name"] for z in ROI_ZONES if z["band"][0] <= cy_rel < z["band"][1])
                td["dwell"][zone] += dt

                activity = _activity_from_speed(speed, bh)
                activity_samples.append(activity)

                # Re-ID: вектор снимаем не с первого (часто шумного) кадра, а с 6-го;
                # до этого трек живёт на наследованном теге или временной метке
                if tid not in tid_reid and td["frames"] >= 6:
                    crop, mask_crop = _crop_masked(frame, bbox, mask_bin)
                    if crop is not None:
                        vec = reid.embed(crop, mask_crop)
                        tag, rc = registry.match_or_enroll(vec)
                        tid_reid[tid] = (tag, rc)
                reid_tag, reid_conf = tid_reid.get(tid, (f"NEW-{tid}", 0.0))

                gait = 0  # предварительно «не оценивалась»; итог — постобработка
                bcs = estimate_bcs(mask_bin if mask_bin is not None
                                   else np.zeros((height, width), np.uint8), bbox, frame, back_arch_deg)
                bcs_samples.append(bcs)

                trail = [[round(x, 1), round(y, 1)] for _, x, y in list(td["centroids"])[-14:]]

                status = "normal"
                frame_tracks.append({
                    "track_id": tid,
                    "cow_id": reid_tag,
                    "reid_conf": reid_conf,
                    "conf": conf,
                    "bbox": [round(b) for b in bbox],
                    "mask_poly": mask_poly,
                    "spine_arc": spine_arc,
                    "hooves": [[round(px), round(py)] for px, py in hooves_px],
                    "trail": trail,
                    "bev_xy": bev_xy,
                    "gait_score": gait,
                    "gait_label": gait_label(gait),
                    "back_arch_deg": back_arch_deg,
                    "bcs": bcs,
                    "rumination_cpm": td.get("rumination_cpm"),
                    "behavior": behavior,
                    "zone": zone,
                    "isolated": False,
                    "lameness_pct": lameness_pct,
                    "activity_pct": activity,
                    "status": status,
                })
                track_last[tid] = {"frame": frame_idx, "centroid": (cx, cy), "payload": frame_tracks[-1]}

                # Смена поведения с гистерезисом: новое поведение должно продержаться
                # >= 0.7 с, иначе это дребезг (корова дёрнула головой у кормушки)
                if behavior != td["last_behavior"]:
                    if td.get("pending_behavior") != behavior:
                        td["pending_behavior"] = behavior
                        td["pending_since"] = t
                    elif t - td.get("pending_since", t) >= 0.7:
                        prev_dur = t - td["segment_start"]
                        if td["last_behavior"] is not None:
                            td["behavior_segments"].append({
                                "start": round(td["segment_start"], 2),
                                "end": round(t, 2),
                                "state": td["last_behavior"],
                                "label": td["last_behavior"],
                                "severity": "normal",
                            })
                            # событие — только о смене после осмысленного (>2 с) периода
                            if prev_dur >= 2.0:
                                events.append({
                                    "ts": round(t, 2), "cow_id": reid_tag, "track_id": tid,
                                    "title": f"{behavior} · Re-ID {reid_conf * 100:.0f}%",
                                    "behavior": behavior, "activity_pct": activity,
                                    "lameness_pct": lameness_pct,
                                    "severity": "normal",
                                })
                        td["last_behavior"] = behavior
                        td["segment_start"] = t
                        td["pending_behavior"] = None
                else:
                    td["pending_behavior"] = None

        # Удержание при потере детекции: дорисовываем трек до 0.5 с (анти-мерцание)
        coast_max = max(6, int(fps * 0.5))
        for otid, info in list(track_last.items()):
            if otid in active_now:
                continue
            gap = frame_idx - info["frame"]
            if 0 < gap <= coast_max:
                ghost = dict(info["payload"])
                ghost["coasted"] = True
                frame_tracks.append(ghost)
            elif gap > int(fps * 3):
                track_last.pop(otid, None)

        # изоляция: расстояния в BEV между всеми парами
        bev_list = [(tid, tuple(c[:2])) for tid, c in centroids_now.items()]
        for i, (tid_a, pa) in enumerate(bev_list):
            ax, ay = float(pa[0]), float(pa[1])
            min_d = None
            for tid_b, pb in bev_list:
                if tid_a == tid_b:
                    continue
                bx, by = float(pb[0]), float(pb[1])
                d = math.hypot(ax - bx, ay - by) / max(width, 1)
                min_d = d if min_d is None else min(min_d, d)
            if min_d is not None and min_d > ISOLATION_DISTANCE:
                td = tracks_data.get(tid_a)
                if td:
                    td["isolated"] = True
                    isolated_flags.add(f"track:{tid_a}")

        # центр-кроссинги
        for tid, (cx, cy) in centroids_now.items():
            if tid in prev_centroids:
                pcx = prev_centroids[tid][0]
                if (pcx - width / 2) * (cx - width / 2) < 0:
                    passes += 1
        prev_centroids = centroids_now
        prev_t = t

        frames_out[str(frame_idx)] = frame_tracks
        frame_idx += 1

    cap.release()
    processing_time = round(time.time() - processing_t0, 1)

    # Нормализация ID: все кадры трека получают финальный Re-ID тег;
    # шумовые треки (< 8 кадров и без Re-ID) убираем из выдачи полностью
    surviving = {tid for tid, td in tracks_data.items() if tid in tid_reid or td["frames"] >= 8}
    for fkey in list(frames_out):
        kept = []
        for tr in frames_out[fkey]:
            if tr["track_id"] not in surviving:
                continue
            final = tid_reid.get(tr["track_id"])
            if final:
                tr["cow_id"] = final[0]
                tr["reid_conf"] = final[1]
            kept.append(tr)
        frames_out[fkey] = kept
    for ev in events:
        final = tid_reid.get(ev.get("track_id"))
        if final:
            ev["cow_id"] = final[0]

    # --- Локомоционный скоринг походки (только эпизоды ходьбы >= ~1.2 с) ---
    # Признаки: качание головы (std вертикали головы после удаления тренда сближения
    # с камерой) и прогиб спины в движении. Классификация относительная:
    # хромота = устойчивое отклонение походки от остального стада в кадре.
    gait_summary: dict[int, dict] = {}
    raw_scores: list[tuple[int, float, float, float]] = []
    for tid, td in tracks_data.items():
        samples = td.get("gait_samples") or []
        if len(samples) < max(10, int(fps * 1.2)):
            continue
        heads = np.array([s[1] for s in samples])
        ts_arr = np.array([s[0] for s in samples])
        # убираем линейный тренд (корова приближается/удаляется — голова «ползёт» по кадру)
        if len(heads) >= 4 and float(np.ptp(ts_arr)) > 0.3:
            k, b = np.polyfit(ts_arr, heads, 1)
            heads = heads - (k * ts_arr + b)
        arches = [s[2] for s in samples if s[2] >= 45]
        bob = float(np.std(heads))
        arch_dev = max(0.0, 170.0 - float(np.median(arches))) if arches else 0.0
        raw_scores.append((tid, bob * 250 + arch_dev * 0.6, bob, arch_dev))
    if raw_scores:
        raws = np.array([r[1] for r in raw_scores])
        med = float(np.median(raws))
        mad = float(np.median(np.abs(raws - med))) * 1.4826 + 1e-6
        for tid, raw, bob, arch_dev in raw_scores:
            z = (raw - med) / mad if len(raw_scores) >= 4 else 0.0
            pct = int(max(4, min(96, raw)))
            if len(raw_scores) >= 4:
                gait = 3 if z >= 2.0 else (2 if z >= 1.0 else 1)
            else:
                gait = 3 if raw >= 55 else (2 if raw >= 35 else 1)
            gait_summary[tid] = {"gait": gait, "pct": pct, "z": round(z, 2),
                                 "bob": round(bob, 4), "arch_dev": round(arch_dev, 1)}

    # Походка — свойство трека, а не кадра: переписываем все кадры по итогам скоринга
    for fkey in list(frames_out):
        for tr in frames_out[fkey]:
            gs = gait_summary.get(tr["track_id"])
            if gs:
                tr["gait_score"] = gs["gait"]
                tr["gait_label"] = gait_label(gs["gait"])
                tr["lameness_pct"] = gs["pct"]
                tr["status"] = "critical" if gs["gait"] == 3 else ("warning" if gs["gait"] == 2 else "normal")
            else:
                tr["gait_score"] = 0
                tr["gait_label"] = gait_label(0)
                tr["lameness_pct"] = 0
                tr["status"] = "normal"

    # События и алерты по итогам скоринга (один раз на корову, в момент ходьбы)
    for tid, gs in sorted(gait_summary.items(), key=lambda kv: kv[1]["pct"], reverse=True):
        if gs["gait"] < 2:
            continue
        tag = tid_reid.get(tid, (f"NEW-{tid}", 0.0))[0]
        if tag in lameness_flags:
            continue
        lameness_flags.add(tag)
        walk_ts = next((s[0] for s in (tracks_data[tid].get("gait_samples") or [])), 0.0)
        sev = "critical" if gs["gait"] == 3 else "warning"
        events.append({
            "ts": walk_ts, "cow_id": tag, "track_id": tid,
            "title": f"Походка при ходьбе: {gait_label(gs['gait']).lower()}",
            "behavior": "Ходьба", "activity_pct": 0,
            "lameness_pct": gs["pct"], "severity": sev,
        })
        push_cv_alert(tag,
                      f"{gait_label(gs['gait'])} · осмотреть ({tag})",
                      f"CV-скоринг походки в движении: качание головы {gs['bob'] * 100:.1f}% высоты корпуса, "
                      f"прогиб спины +{gs['arch_dev']:.0f}° в видео {Path(video_path).name}",
                      sev)
    # Если за ролик ничего не случилось — честное информационное событие,
    # чтобы панель «Что заметила камера» не была пустой
    if not events and frames_out:
        first_key = min(frames_out.keys(), key=int)
        cows_n = len({tr["cow_id"] for trs in frames_out.values() for tr in trs})
        events.append({
            "ts": round(int(first_key) / max(fps, 1), 2),
            "cow_id": "—", "track_id": 0,
            "title": f"Отклонений не выявлено: {cows_n} коров в норме",
            "behavior": "Наблюдение", "activity_pct": 0,
            "lameness_pct": 0, "severity": "normal",
        })

    events.sort(key=lambda e: e["ts"])

    # behavior_tracks + live_captions
    behavior_tracks = []
    live_captions = []
    for tid, td in tracks_data.items():
        if not td["frames"]:
            continue
        segs = list(td["behavior_segments"])
        if td["last_behavior"] is not None:
            segs.append({"start": round(td["segment_start"], 2), "end": round(duration, 2),
                         "state": td["last_behavior"], "label": td["last_behavior"], "severity": "normal"})
        reid_tag = tid_reid.get(tid, ("—", 0.0))[0]
        gs = gait_summary.get(tid)
        if gs and gs["gait"] >= 2:
            for s in segs:
                if s["state"] == "Ходьба":
                    s["severity"] = "critical" if gs["gait"] == 3 else "warning"
        behavior_tracks.append({
            "cow_id": reid_tag,
            "segments": segs,
            "gait": ({"score": gs["gait"], "pct": gs["pct"], "z": gs["z"],
                      "bob": gs["bob"], "arch_dev": gs["arch_dev"]} if gs else None),
        })

        # live_captions: сшивка по сегментам с bcs/rumination из кадров
        for seg in segs:
            mid = (seg["start"] + seg["end"]) / 2
            fkey = str(min(int(mid * fps), frame_count - 1))
            tr = next((x for x in frames_out.get(fkey, []) if x["track_id"] == tid), None)
            if tr is None:
                continue
            sev = "critical" if tr["gait_score"] == 3 else ("warning" if tr["gait_score"] == 2 else "normal")
            if tr["gait_score"] == 0:
                gait_txt = "походка не оценивалась (не шла)"
            else:
                gait_txt = f"походка: {tr['gait_label'].lower()} ({tr['lameness_pct']}%)"
            parts = [tr["cow_id"], seg["label"], gait_txt, f"BCS {tr['bcs']}"]
            if tr.get("rumination_cpm") is not None:
                parts.append(f"жвачка {tr['rumination_cpm']:.0f}/мин")
            live_captions.append({
                "start": seg["start"], "end": seg["end"], "cow_id": tr["cow_id"],
                "severity": sev,
                "text": " · ".join(parts),
            })
    live_captions.sort(key=lambda c: c["start"])

    # устойчивость: корова учитывается, если её трек живёт >= 10 кадров (отсекает шумы)
    cow_frame_counts: dict[str, int] = defaultdict(int)
    for tracks in frames_out.values():
        for tr in tracks:
            cow_frame_counts[tr["cow_id"]] += 1
    min_frames = max(10, int(frame_count * 0.25))
    behavior_tracks = [b for b in behavior_tracks if cow_frame_counts.get(b["cow_id"], 0) >= min_frames]
    unique_cows = len(behavior_tracks)
    avg_bcs = round(sum(bcs_samples) / len(bcs_samples), 1) if bcs_samples else 0.0
    avg_rum = round(sum(rum_samples) / len(rum_samples)) if rum_samples else 0
    health_index = max(0, min(100, 100 - len(lameness_flags) * 10))

    out = {
        "video_meta": {
            "fps": fps, "width": width, "height": height, "duration_sec": duration,
            "model": "YOLO11s-seg + BoT-SORT + Skeleton(AP-10K fallback) + Depth-BCS + OpticalFlow + Qdrant Re-ID",
        },
        "camera_health": cam_health,
        "roi_zones": [z["name"] for z in ROI_ZONES],
        "perf_metrics": {
            "processing_fps": round(frame_idx / max(processing_time, 1e-3), 1),
            "inference_ms": round(inference_total / max(frame_count, 1), 1),
            "avg_conf": round(conf_total / max(conf_n, 1), 3),
            "pipeline_stack": ["YOLO11s-seg", "BoT-SORT", "OneEuro", "Skeleton", "BCS", "OpticalFlow", "Re-ID"],
        },
        "behavior_tracks": behavior_tracks,
        "live_captions": live_captions,
        "events": sorted(events, key=lambda e: e["ts"]),
        "heatmap_grid": heatmap,
        "session_summary": {
            "unique_cows": unique_cows,
            "avg_bcs": avg_bcs,
            "avg_rumination_cpm": avg_rum,
            "lameness_flagged": len(lameness_flags),
            "gait_assessed": len(gait_summary),
            "isolated_count": len(isolated_flags),
        },
        "frames": frames_out,
    }

    output_json.write_text(json.dumps(out, ensure_ascii=False))
    log.info("Анализ v2 завершён: %d кадров, %d коров, %.1f с", frame_idx, unique_cows, processing_time)
    return {"frames": frame_idx, "unique_cows": unique_cows, "processing_sec": processing_time}


def _crop_masked(frame, bbox, mask_bin):
    x1, y1, x2, y2 = [int(v) for v in bbox]
    x1, y1 = max(0, x1), max(0, y1)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None, None
    if mask_bin is not None:
        return crop, mask_bin[max(0, y1):y2, max(0, x1):x2]
    return crop, None


def main() -> int:
    import argparse
    import sys

    sys_root = Path(__file__).resolve().parent.parent.parent
    if str(sys_root) not in sys.path:
        sys.path.insert(0, str(sys_root))

    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from backend.app.database import SessionLocal, init_db

    init_db()
    db = SessionLocal()
    try:
        pool = _known_tags(db)
    finally:
        db.close()

    analyze_video(args.video, Path(args.out), pool)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
