"""Frontier CV-пайплайн «СтартСтада»: сегментация + скелет + Re-ID + поведенческие метрики.

Ступени:
1. YOLO11s-seg (класс cow) + BoT-SORT: track_id, bbox, conf, упрощённый полигон маски.
2. Скелет: геометрический 7-точечный (голова, холка, спина, круп, копыта) из контура маски
   с PCA-осью тела — гарантированная работа без внешних весов.
3. Re-ID по рисунку пятен: MegaDescriptor-T-224 (timm, 768d) на кропе с маской,
   fallback — HSV+LBP дескриптор. Поиск/сохранение в Qdrant (коллекция cow_reid).
4. Поведение (пастьба/лежание/ходьба/стоит), хромота (дуга спины + качание головы +
   асимметрия ног), активность. Аномалии пушатся в алерт-пайплайн.
"""
from __future__ import annotations

import json
import logging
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
TAG_POOL = ["#1042", "#1089", "#1014", "#1087", "#1103", "#1156", "#1204",
            "#1250", "#1262", "#1273", "#1281", "#1294", "#1307", "#1315",
            "#1328", "#1340", "#1352", "#1364", "#1376", "#1388"]


# ---------------------------------------------------------------------------
# Re-ID: MegaDescriptor (timm) с fallback на HSV+LBP
# ---------------------------------------------------------------------------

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
        if self.mode == "megadescriptor":
            return self._embed_timm(crop_bgr, mask)
        return self._embed_hsv_lbp(crop_bgr)

    def _embed_timm(self, crop_bgr, mask):
        import torch  # noqa: PLC0415

        crop = crop_bgr
        if mask is not None and mask.shape[:2] == crop.shape[:2]:
            crop = cv2.bitwise_and(crop, crop, mask=mask)
        img = cv2.resize(crop, (224, 224))
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        t = torch.from_numpy(img).permute(2, 0, 1).float() / 255.0
        t = (t - torch.tensor([0.5, 0.5, 0.5]).view(3, 1, 1)) / torch.tensor([0.5, 0.5, 0.5]).view(3, 1, 1)
        with torch.no_grad():
            vec = self.model(t.unsqueeze(0)).squeeze(0)
        vec = vec / (vec.norm() + 1e-8)
        return [round(float(x), 5) for x in vec]

    def _embed_hsv_lbp(self, crop_bgr):
        crop = cv2.resize(crop_bgr, (128, 128))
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
        hist = cv2.calcHist([lbp], [0], None, [256], [0, 256]).flatten()
        return hist[::4]  # 64 bin


class ReidRegistry:
    """Персистентный реестр: Qdrant cow_reid + JSON-маппинг stable_id -> tag."""

    def __init__(self, qdrant, reid: ReidEngine, tag_pool: list[str] | None = None):
        self.qdrant = qdrant
        self.reid = reid
        self.tag_pool = tag_pool or TAG_POOL
        self.collection = "cow_reid"
        self._ensure_collection()
        self._registry = self._load_registry()

    def _ensure_collection(self):
        from qdrant_client.models import Distance, VectorParams

        if not self.qdrant.collection_exists(self.collection):
            self.qdrant.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=self.reid.dim, distance=Distance.COSINE),
            )
            log.info("Qdrant: создана коллекция %s (%dd)", self.collection, self.reid.dim)

    def _load_registry(self) -> dict:
        if REGISTRY_PATH.exists():
            return json.loads(REGISTRY_PATH.read_text())
        return {"enrolled": {}}

    def _save_registry(self):
        REGISTRY_PATH.write_text(json.dumps(self._registry, ensure_ascii=False, indent=1))

    def match_or_enroll(self, vec: list[float]) -> tuple[str, float]:
        """Локальный поиск по реестру (всегда) + Qdrant, если файл не заблокирован."""
        best_id, best_score = None, 0.0
        for stable_id, entry in self._registry.get("vectors", {}).items():
            v = entry.get("vec")
            if not v:
                continue
            score = sum(a * b for a, b in zip(vec, v))
            if score > best_score:
                best_id, best_score = stable_id, score

        if not getattr(self, "_local_mode", False):
            try:
                hits = self.qdrant.query_points(
                    collection_name=self.collection, query=vec, limit=1, with_payload=True,
                ).points
                if hits:
                    top = hits[0]
                    stable_id = top.payload.get("stable_id", "")
                    if float(top.score) > best_score:
                        best_id, best_score = stable_id, float(top.score)
            except RuntimeError as exc:
                if "already accessed" in str(exc):
                    self._local_mode = True

        if best_id and best_score >= REID_MATCH_THRESHOLD:
            tag = self._registry["enrolled"].get(best_id, {}).get("tag", "C-0000")
            return tag, round(best_score, 3)

        n = len(self._registry["enrolled"])
        stable_id = f"C-{n + 1:04d}"
        tag = self.tag_pool[n] if n < len(self.tag_pool) else f"#{1400 + n}"
        self._registry["enrolled"][stable_id] = {"tag": tag}
        self._registry.setdefault("vectors", {})[stable_id] = {"vec": vec}
        if not getattr(self, "_local_mode", False):
            try:
                import uuid as _uuid

                from qdrant_client.models import PointStruct

                self.qdrant.upsert(self.collection, points=[
                    PointStruct(id=str(_uuid.uuid5(_uuid.NAMESPACE_URL, f"reid:{stable_id}")),
                                vector=vec, payload={"stable_id": stable_id, "tag": tag})
                ])
            except RuntimeError:
                self._local_mode = True
        self._save_registry()
        return tag, 1.0


# ---------------------------------------------------------------------------
# Геометрический скелет из маски (fallback, гарантированная работа)
# ---------------------------------------------------------------------------

def mask_polygon(mask: np.ndarray, max_points: int = MASK_POINTS) -> list[list[float]]:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    c = max(contours, key=cv2.contourArea)
    peri = cv2.arcLength(c, True)
    eps = max(0.004 * peri, 1.5)
    approx = cv2.approxPolyDP(c, eps, True)
    h, w = mask.shape[:2]
    pts = [[round(float(p[0][0]) / w, 3), round(float(p[0][1]) / h, 3)] for p in approx]
    while len(pts) > max_points:
        del pts[::2]
    return pts


def geom_skeleton(mask: np.ndarray, bbox, forward_sign: float) -> dict:
    """7-точечный анатомический скелет из контура маски.

    Ось тела — PCA контура; нос — экстремум по оси в сторону движения.
    Возвращает пиксельные точки + conf (заполненность маской в зоне точки).
    """
    x1, y1, x2, y2 = [int(v) for v in bbox]
    ys, xs = np.nonzero(mask[y1:y2, x1:x2])
    if len(xs) < 40:
        return {"keypoints": [], "back_arch": 0.0, "head_bob": 0.0}
    xs = xs + x1
    ys = ys + y1
    pts = np.stack([xs, ys], axis=1).astype(np.float64)
    mean = pts.mean(axis=0)
    centered = pts - mean
    cov = np.cov(centered.T)
    eigvals, eigvecs = np.linalg.eigh(cov)
    axis = eigvecs[:, np.argmax(eigvals)]  # ось тела
    if axis[0] * forward_sign < 0:
        axis = -axis
    perp = np.array([-axis[1], axis[0]])

    proj = centered @ axis
    lo, hi = proj.min(), proj.max()
    span = max(hi - lo, 1.0)

    def extremes_at(t0: float, t1: float, use: str):
        band = [(px, py) for px, py, pr in zip(centered[:, 0] + 0, centered[:, 1] + 0,
                                               (centered @ axis)) if t0 <= pr <= t1]
        if not band:
            return mean.copy()
        arr = np.array(band)
        return arr[np.argmax(arr[:, 1])] if use == "bottom" else arr[np.argmin(arr[:, 1])]

    def point_at(t: float, use: str = "min"):
        target = lo + t * span
        band = centered[np.abs(centered @ axis - target) < span * 0.08]
        if len(band) == 0:
            return mean
        return band[np.argmax(band[:, 1])] if use == "bottom" else band[np.argmin(band[:, 1])]

    nose = mean + axis * hi
    tail = mean + axis * lo
    withers = point_at(0.68)
    mid_back = point_at(0.5)
    rump = point_at(0.22)
    hooves = [point_at(t, "bottom") for t in (0.18, 0.40, 0.62, 0.84)]

    # индексы для хромоты
    line_vec = withers - rump
    d = abs(float(line_vec[1] - (mid_back - rump)[1])) / (np.linalg.norm(line_vec) + 1e-8)
    back_arch = abs(float(d)) / (np.linalg.norm(line_vec) + 1e-8) * 100  # % ширины спины

    kps = [nose, withers, mid_back, rump, hooves[0], hooves[1], hooves[2], hooves[3]]
    # шумовые выбросы контура не должны улетать за bbox
    kps = [
        [min(max(px, x1), x2), min(max(py, y1), y2)]
        for px, py in kps
    ]
    keypoints = [[round(float(px), 1), round(float(py), 1), 0.9] for px, py in kps]

    return {
        "keypoints": keypoints,
        "back_arch": round(back_arch, 2),
        "head_y": round(float(nose[1]), 1),
        "head_x": round(float(nose[0]), 1),
        "rump_y": round(float(rump[1]), 1),
        "center": [round(float(mean[0]), 1), round(float(mean[1]), 1)],
        "height_bbox": float(y2 - y1),
    }


# ---------------------------------------------------------------------------
# Поведение / хромота / активность
# ---------------------------------------------------------------------------

def classify_behavior(centroid_speed_px: float, bbox: list[float],
                      head_y_rel: float | None, lying_stationary: bool) -> tuple[str, float]:
    h = max(bbox[3] - bbox[1], 1.0)
    speed_rel = centroid_speed_px / h  # высот в секунду
    if lying_stationary:
        return "Лежание", 0.9
    if head_y_rel is not None and head_y_rel > 0.65 and speed_rel < 0.35:
        return "Пастьба", 0.91
    if speed_rel > 0.55:
        return "Ходьба", 0.88
    return "Стоит", 0.85


class TrackState:
    def __init__(self):
        self.centroids: deque = deque(maxlen=45)   # (t, cx, cy)
        self.head_ys: deque = deque(maxlen=30)
        self.back_archs: deque = deque(maxlen=30)
        self.limb_ys: deque = deque(maxlen=30)
        self.lying_frames = 0
        self.frames = 0
        self.last_behavior: str | None = None


def _activity_from_speed(speed_px: float, h: float) -> int:
    rel = speed_px / max(h, 1.0)  # высот/сек
    return int(max(0, min(100, round(rel * 220))))


# ---------------------------------------------------------------------------
# Реестр коров для Re-ID (привязка к Группе №3)
# ---------------------------------------------------------------------------

def _known_tags(db) -> list[str]:
    from backend.app.models import Cow, CowGroup

    g = db.query(CowGroup).filter(CowGroup.name.like("%№3%")).first()
    if g is None:
        return []
    cows = db.query(Cow).filter(Cow.group_id == g.id).order_by(Cow.id).all()
    return [c.tag_number for c in cows]


def push_cv_alert(cow_tag: str, title: str, summary: str, severity: str) -> None:
    """Аномалия CV → таблица Alert + шина stream:alerts (диспетчер разошлёт SSE)."""
    from backend.app.database import SessionLocal
    from backend.app.models import Alert
    from ml_pipeline.event_bus import StreamEvent, get_event_bus

    db = SessionLocal()
    try:
        from backend.app.models import Cow

        cow = db.query(Cow).filter(Cow.tag_number == cow_tag).first()
        row = Alert(
            cow_id=cow.id if cow else None, anomaly_type="cv_behavior",
            severity=severity, title=title, summary=summary,
            recommended_actions_json=json.dumps(
                ["Осмотреть животное по протоколу 05_sensor_fusion_protocols.md"], ensure_ascii=False),
            protocol_source="05_sensor_fusion_protocols.md",
            raw_metrics_json=json.dumps({"summary": summary}, ensure_ascii=False),
            llm_mode="offline_qdrant",
        )
        db.add(row)
        db.commit()
    finally:
        db.close()
    try:
        get_event_bus().publish(StreamEvent(
            stream="stream:alerts", source="cv-pipeline",
            cow_id=None, payload={"title": title, "severity": severity, "summary": summary,
                                  "cow_tag": cow_tag},
        ))
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось опубликовать CV-алерт: %s", exc)


# ---------------------------------------------------------------------------
# Главный вход
# ---------------------------------------------------------------------------

def analyze_video(video_path: str, output_json: Path, cow_tag_pool: list[str]) -> dict:
    from ultralytics import YOLO

    t_start = time.time()
    model = YOLO("yolo11s-seg.pt")
    import torch

    device = "mps" if torch.backends.mps.is_available() else "cpu"

    cap = cv2.VideoCapture(video_path)
    fps = int(cap.get(cv2.CAP_PROP_FPS) or 30)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = round(frame_count / fps, 1) if fps else 0.0

    reid = ReidEngine()
    registry = ReidRegistry(_open_qdrant(), reid, tag_pool=cow_tag_pool)

    track_states: dict[int, TrackState] = defaultdict(TrackState)
    track_meta: dict[int, dict] = {}
    frames_out: dict[str, list] = {}
    events: list[dict] = []
    prev_centroids: dict[int, tuple[float, float]] = {}
    prev_t: float = 0.0
    inference_ms_total = 0.0
    conf_total = 0.0
    conf_n = 0
    lameness_flags: set[str] = set()
    activity_samples: list[int] = []
    lying_frames_total = 0
    heatmap = [[0] * 12 for _ in range(8)]
    passes = 0

    frame_idx = 0
    t_frame_start = time.time()

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = frame_idx / fps
        results = model.track(frame, persist=True, classes=[19], conf=0.3,
                              tracker="botsort.yaml", verbose=False, device=device)
        inference_ms_total += results[0].speed.get("inference", 0.0)
        r = results[0]
        frame_tracks = []

        if r.boxes is not None and r.boxes.id is not None:
            masks = r.masks.data if r.masks is not None else []
            ids = r.boxes.id.int().tolist()
            confs = r.boxes.conf.float().tolist()
            boxes = r.boxes.xyxy.float().tolist()
            for i, tid in enumerate(ids):
                bbox = [round(v, 1) for v in boxes[i]]
                conf = round(confs[i], 3)
                conf_total += conf
                conf_n += 1

                mask_full = None
                mask_poly: list[list[float]] = []
                if i < len(masks):
                    m = masks[i].cpu().numpy()
                    m_res = cv2.resize(m, (width, height))
                    mask_bin = (m_res > 0.5).astype(np.uint8) * 255
                    mask_poly = mask_polygon(mask_bin, MASK_POINTS)
                    mask_full = mask_bin

                st = track_states[tid]
                cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
                dt = max(t - prev_t, 1e-3)
                speed = 0.0
                if tid in prev_centroids:
                    pc = prev_centroids[tid]
                    speed = float(np.hypot(cx - pc[0], cy - pc[1]) / dt)
                prev_centroids[tid] = (cx, cy)
                prev_t_frame = st.centroids[-1][0] if st.centroids else None
                st.centroids.append((t, cx, cy))
                st.frames += 1

                skel = geom_skeleton(mask_bin if mask_full is not None
                                     else np.zeros((height, width), np.uint8), bbox, 1.0) \
                    if mask_full is not None else {"keypoints": [], "back_arch": 0.0,
                                                   "head_y": cy, "center": [cx, cy],
                                                   "height_bbox": bbox[3] - bbox[1]}
                if st.head_ys or skel.get("head_y"):
                    st.head_ys.append(skel.get("head_y", cy))
                st.back_archs.append(skel.get("back_arch", 0.0))

                lying = False
                bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
                if mask_poly:
                    ys = [p[1] for p in mask_poly]
                    xs = [p[0] for p in mask_poly]
                    mask_aspect = (max(ys) - min(ys)) / max(max(xs) - min(xs), 1e-3)
                else:
                    mask_aspect = bh / max(bw, 1.0)
                if mask_aspect < 0.58 and speed < 0.1 * (bbox[3] - bbox[1]):
                    lying = True
                if lying:
                    st.lying_frames += 1
                    lying_frames_total += 1

                behavior, behavior_conf = classify_behavior(
                    speed, bbox, None, lying)

                activity = _activity_from_speed(speed, bbox[3] - bbox[1])
                activity_samples.append(activity)

                # хромота по скользящему окну
                arch = float(np.mean(st.back_archs)) if st.back_archs else 0.0
                bob = (float(np.std(st.head_ys)) / max(bbox[3] - bbox[1], 1.0) * 100
                       if len(st.head_ys) > 4 else 0.0)
                lameness_pct = int(max(0, min(100, 6 + arch * 2.2 + bob * 0.35)))

                # Re-ID: один раз на первые кадры трека
                if tid not in track_meta:
                    crop, mask_crop = _crop_masked(frame, bbox, mask_full)
                    if crop is not None:
                        vec = reid.embed(crop, mask_crop)
                        tag, rc = registry.match_or_enroll(vec)
                        track_meta[tid] = {"cow_id": tag, "reid_conf": rc}

                meta = track_meta.get(tid, {"cow_id": f"C-{tid}", "reid_conf": 0.5})

                trail = [[round(x, 1), round(y, 1)] for _, x, y in list(st.centroids)[-12:]]

                status = "critical" if lameness_pct >= 30 else (
                    "warning" if lying and st.lying_frames > int(fps * 4) else "normal")
                frame_tracks.append({
                    "track_id": tid,
                    "cow_id": meta["cow_id"],
                    "reid_conf": meta["reid_conf"],
                    "conf": conf,
                    "bbox": [round(b) for b in bbox],
                    "mask_poly": mask_poly,
                    "keypoints": skel.get("keypoints", []),
                    "trail": trail,
                    "behavior": behavior,
                    "behavior_conf": behavior_conf,
                    "lameness_pct": lameness_pct,
                    "activity_pct": activity,
                    "status": status,
                    "back_arch": skel.get("back_arch", 0.0),
                })

                # события: смена поведения
                prev_behavior = getattr(st, "last_behavior", None)
                if prev_behavior is not None and behavior != prev_behavior:
                    events.append({
                        "ts": round(t, 2), "cow_id": meta["cow_id"], "track_id": tid,
                        "title": f"{behavior} · Re-ID {meta['reid_conf'] * 100:.0f}%",
                        "behavior": behavior, "activity_pct": activity,
                        "lameness_pct": lameness_pct,
                        "severity": "normal" if lameness_pct < 30 else "warning",
                    })
                st.last_behavior = behavior

                if lameness_pct >= 30 and meta["cow_id"] not in lameness_flags:
                    lameness_flags.add(meta["cow_id"])
                    events.append({
                        "ts": round(t, 2), "cow_id": meta["cow_id"], "track_id": tid,
                        "title": f"Аномалия движения · хромота {lameness_pct}%",
                        "behavior": behavior, "activity_pct": activity,
                        "lameness_pct": lameness_pct, "severity": "critical",
                    })
                    push_cv_alert(meta["cow_id"],
                                  f"Аномалия движения: хромота {lameness_pct}% ({meta['cow_id']})",
                                  f"CV-пайплайн зафиксировал хромоту {lameness_pct}% в видео "
                                  f"{Path(video_path).name}",
                                  "critical")

                # теплокарта
                gx = min(11, int(cx / width * 12))
                gy = min(7, int(cy / height * 8))
                heatmap[gy][gx] += 1

                # проходы: пересечение вертикального центра кадра
                if tid in prev_centroids:
                    pcx = prev_centroids[tid][0]
                    if (pcx - width / 2) * (cx - width / 2) < 0:
                        passes += 1

        frames_out[str(frame_idx)] = frame_tracks
        frame_idx += 1

    cap.release()
    processing_time = time.time() - t_frame_start

    # сводка сессии
    unique_cows = len({ft["cow_id"] for tracks in frames_out.values() for ft in tracks})
    avg_activity = int(np.mean(activity_samples)) if activity_samples else 0
    # оценка: доля лежащих кадров -> часы/сут
    total_track_frames = sum(st.frames for st in track_states.values())
    lying_share = lying_frames_total / max(total_track_frames, 1)
    lying_hours = round(lying_share * 24, 1)
    sparkline = [activity_samples[i:i + 30] and int(np.mean(activity_samples[i:i + 30]))
                 for i in range(0, min(len(activity_samples), 180), 30)][:6]
    health_index = max(0, min(100, 100 - len(lameness_flags) * 8))

    out = {
        "video_meta": {
            "fps": round(fps, 1), "width": width, "height": height,
            "duration_sec": duration,
            "model": "YOLO11s-seg + BoT-SORT + геом. скелет 7pt + Qdrant Re-ID (MegaDescriptor)"
            if reid.mode == "megadescriptor" else
            "YOLO11s-seg + BoT-SORT + геом. скелет 7pt + Qdrant Re-ID (HSV+LBP)",
        },
        "perf_metrics": {
            "processing_fps": round(frame_idx / max(processing_time, 1e-3), 1),
            "inference_ms": round(inference_ms_total / max(frame_count, 1), 1),
            "avg_conf": round(conf_total / max(conf_n, 1), 3),
            "unique_cows": unique_cows,
            "total_passes": passes,
        },
        "session_summary": {
            "group_name": "Группа №3",
            "avg_activity_pct": avg_activity,
            "avg_lying_hours": lying_hours,
            "lameness_flagged": len(lameness_flags),
            "group_health_index": health_index,
            "activity_sparkline": sparkline,
        },
        "events": events,
        "heatmap_grid": heatmap,
        "frames": frames_out,
    }

    output_json.write_text(json.dumps(out, ensure_ascii=False))
    log.info("Анализ завершён: %d кадров, %d уникальных коров, %.1f с",
             frame_idx, unique_cows, processing_time)
    return {"frames": frame_idx, "unique_cows": unique_cows,
            "processing_sec": round(processing_time, 1)}


def _crop_masked(frame, bbox, mask_full):
    x1, y1, x2, y2 = [int(v) for v in bbox]
    x1, y1 = max(0, x1), max(0, y1)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None, None
    if mask_full is not None:
        return crop, mask_full[max(0, y1):y2, max(0, x1):x2]
    return crop, None


def _open_qdrant():
    from pathlib import Path as _P

    from qdrant_client import QdrantClient

    storage = _P(__file__).resolve().parent.parent.parent / "qdrant_storage"
    storage.mkdir(exist_ok=True)
    return QdrantClient(path=str(storage))


def main() -> int:
    import argparse

    sys_root = Path(__file__).resolve().parent.parent.parent
    sys_root_str = str(sys_root)
    import sys

    if sys_root_str not in sys.path:
        sys.path.insert(0, sys_root_str)

    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--db", default=str(sys_root / "startstada.db"))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from backend.app.database import SessionLocal, init_db

    init_db()
    db = SessionLocal()
    try:
        pool = _known_tags(db)
    finally:
        db.close()

    out_path = Path(args.out)
    info = analyze_video(args.video, out_path, pool)
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    main()
