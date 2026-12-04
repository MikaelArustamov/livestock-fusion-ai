"""СтартСтада — инференс YOLOv8n + ByteTrack.

Использование:
    python cv-worker/inference.py --video path/to/file.mp4 --db startstada.db --video-id 1

Результат пишет напрямую в SQLite (VideoDetectionTrack), статус видео обновляет
вызывающий процесс (backend). Координаты рамок — проценты 0..100, дискретизация ~5 FPS.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import cv2

SAMPLE_INTERVAL_SEC = 1 / 5      # ~5 FPS для плавных рамок и компактного JSON
CONF_THRESHOLD = 0.35
COW_CLASS_ID = 19                # COCO: cow
MIN_TRACK_SEC_FOR_CONFIRM = 2.0  # трек короче — метка не подтверждена

# Две виртуальные зоны по горизонтали кадра (в процентах ширины)
ZONE_A = (0.0, 40.0)
ZONE_B = (60.0, 100.0)


def pick_device() -> str:
    try:
        import torch

        if torch.backends.mps.is_available():
            return "mps"
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


def zone_of(center_x_pct: float) -> str | None:
    if ZONE_A[0] <= center_x_pct <= ZONE_A[1]:
        return "A"
    if ZONE_B[0] <= center_x_pct <= ZONE_B[1]:
        return "B"
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--video-id", type=int, required=True)
    parser.add_argument("--sample-fps", type=float, default=5.0)
    args = parser.parse_args()

    video_path = Path(args.video)
    if not video_path.exists():
        print(f"Видеофайл не найден: {video_path}", file=sys.stderr)
        return 2

    from ultralytics import YOLO

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backend.app.database import SessionLocal  # noqa: E402
    from backend.app.models import FarmEvent, VideoDetectionTrack  # noqa: E402

    device = pick_device()
    print(f"[cv-worker] device={device}", file=sys.stderr)

    model = YOLO("yolov8n.pt")

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print("Не удалось открыть видео", file=sys.stderr)
        return 3
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = frame_count / fps if fps > 0 else 0.0
    cap.release()

    sample_interval = 1.0 / args.sample_fps if args.sample_fps > 0 else SAMPLE_INTERVAL_SEC

    # track_id -> данные трека
    tracks: dict[int, dict] = {}
    order: list[int] = []

    results = model.track(
        source=str(video_path),
        persist=True,
        classes=[COW_CLASS_ID],
        conf=CONF_THRESHOLD,
        stream=True,
        verbose=False,
        device=device,
    )
    frame_no = 0
    for result in results:
        t = frame_no / fps if fps > 0 else 0.0
        frame_no += 1

        boxes = result.boxes
        if boxes is None or boxes.id is None:
            continue
        h, w = result.orig_shape
        ids = boxes.id.int().tolist()
        confs = boxes.conf.float().tolist()
        xyxyn = boxes.xyxyn.float().tolist()  # нормализовано 0..1

        for tid, conf, (x1n, y1n, x2n, y2n) in zip(ids, confs, xyxyn):
            if tid not in tracks:
                tracks[tid] = {
                    "first": t, "last": t, "frames": [], "last_saved": -1.0,
                    "max_conf": conf, "zone": None, "zone_crossing": "none",
                    "confs": [],
                }
                order.append(tid)
            tr = tracks[tid]
            tr["last"] = t
            tr["max_conf"] = max(tr["max_conf"], conf)
            tr["confs"].append(conf)

            cx_pct = ((x1n + x2n) / 2) * 100
            z = zone_of(cx_pct)
            if z and tr["zone"] and z != tr["zone"]:
                tr["zone_crossing"] = "in" if (tr["zone"], z) == ("B", "A") else "out"
            if z:
                tr["zone"] = z

            if t - tr["last_saved"] >= sample_interval:
                tr["last_saved"] = t
                tr["frames"].append({
                    "t": round(t, 2),
                    "boxes": [[
                        round(x1n * 100, 2), round(y1n * 100, 2),
                        round(x2n * 100, 2), round(y2n * 100, 2),
                    ]],
                })

    db = SessionLocal()
    try:
        for idx, tid in enumerate(order, start=1):
            tr = tracks[tid]
            duration_seen = tr["last"] - tr["first"]
            confirmed = duration_seen >= MIN_TRACK_SEC_FOR_CONFIRM and tr["max_conf"] >= 0.5
            db.add(VideoDetectionTrack(
                video_id=args.video_id,
                local_label=f"Корова {idx:02d}",
                first_seen_sec=round(tr["first"], 2),
                last_seen_sec=round(tr["last"], 2),
                frames_json=json.dumps(tr["frames"], ensure_ascii=False),
                zone_crossing=tr["zone_crossing"],
                visual_tag_confirmed=confirmed,
                cow_id=None,
            ))
            if tr["zone_crossing"] != "none":
                db.add(FarmEvent(
                    timestamp=datetime.now(timezone.utc).replace(tzinfo=None),
                    event_type="passage_confirmed" if confirmed else "passage_unconfirmed",
                    description=(
                        f"{f'Корова {idx:02d}'}: проход "
                        f"{'Zone B → Zone A' if tr['zone_crossing'] == 'in' else 'Zone A → Zone B'} "
                        f"в видео «{video_path.name}»"
                    ),
                ))
        db.commit()
    finally:
        db.close()

    print(f"[cv-worker] OK: tracks={len(order)}, duration={duration:.1f}s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
