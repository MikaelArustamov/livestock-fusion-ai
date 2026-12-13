"""Бенчмарк CV-пайплайна: FPS детекции/сегментации + стабильность трекинга.

Пример:
    python scripts/bench_cv.py --video demo-videos/05_rotary_parlor.mp4 --max-frames 300
"""
import argparse
import json
import time
from pathlib import Path

import cv2


def pick_device() -> str:
    try:
        import torch

        if torch.backends.mps.is_available():
            return "mps"
        if torch.cuda.is_available():
            return "cuda"
    except Exception:  # noqa: BLE001
        pass
    return "cpu"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--max-frames", type=int, default=300)
    ap.add_argument("--tracker", default=str(Path(__file__).resolve().parent.parent / "src/backend/app/botsort_farm.yaml"))
    ap.add_argument("--weights", default="yolo11s-seg.pt")
    args = ap.parse_args()

    from ultralytics import YOLO

    device = pick_device()
    model = YOLO(args.weights)
    cap = cv2.VideoCapture(args.video)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or args.max_frames
    n = min(args.max_frames, total)

    track_lengths: dict[int, int] = {}
    cows_per_frame = []
    t0 = time.perf_counter()
    for i in range(n):
        ok, frame = cap.read()
        if not ok:
            break
        res = model.track(frame, persist=True, tracker=args.tracker, verbose=False, device=device)[0]
        ids = res.boxes.id.int().tolist() if res.boxes is not None and res.boxes.id is not None else []
        cows_per_frame.append(len(ids))
        for tid in ids:
            track_lengths[tid] = track_lengths.get(tid, 0) + 1
    elapsed = time.perf_counter() - t0
    cap.release()

    lens = sorted(track_lengths.values(), reverse=True)
    report = {
        "video": Path(args.video).name,
        "weights": args.weights,
        "device": device,
        "frames_processed": n,
        "fps": round(n / elapsed, 1),
        "unique_track_ids": len(track_lengths),
        "median_cows_per_frame": sorted(cows_per_frame)[len(cows_per_frame) // 2] if cows_per_frame else 0,
        "mean_track_length_frames": round(sum(lens) / len(lens), 1) if lens else 0,
        "longest_track_frames": lens[0] if lens else 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
