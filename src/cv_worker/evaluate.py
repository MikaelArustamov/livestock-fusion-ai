"""СтартСтада — сравнение метрик модели до и после дообучения.

Сравнивает базовую (yolov8n.pt) и дообученную модель на контрольной записи смены:
  - mAP50, Precision, Recall (по валидационному датасету);
  - точность подсчёта проходов (число детекций/треков против ручной разметки).

Запуск:
    python cv-worker/evaluate.py --data dataset/data.yaml \
        --tuned runs/detect/startstada-finetune/weights/best.pt \
        --control-video path/to/control_shift.mp4 --expected-cows 6
"""
import argparse
import json
from pathlib import Path


def validate(model, data: str, imgsz: int) -> dict:
    metrics = model.val(data=data, imgsz=imgsz, verbose=False)
    box = metrics.box
    return {
        "mAP50": round(float(box.map50), 4),
        "precision": round(float(box.mp), 4),
        "recall": round(float(box.mr), 4),
    }


def count_tracks(model, video: str, conf: float = 0.35) -> int:
    """Число уникальных треков коров на контрольной записи."""
    ids = set()
    for r in model.track(source=video, persist=True, classes=[19], conf=conf,
                         stream=True, verbose=False):
        if r.boxes is not None and r.boxes.id is not None:
            ids.update(r.boxes.id.int().tolist())
    return len(ids)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--base-model", default="yolov8n.pt")
    parser.add_argument("--tuned", default=None, help="weights/best.pt после train.py")
    parser.add_argument("--control-video", default=None)
    parser.add_argument("--expected-cows", type=int, default=None,
                        help="ручная разметка числа коров на контрольной записи")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--out", default="evaluate_report.json")
    args = parser.parse_args()

    from ultralytics import YOLO

    report = {}
    for label, weights in (("base", args.base_model), ("tuned", args.tuned)):
        if not weights:
            continue
        model = YOLO(weights)
        entry = validate(model, args.data, args.imgsz)
        if args.control_video:
            n = count_tracks(model, args.control_video)
            entry["tracks_on_control"] = n
            if args.expected_cows:
                entry["count_accuracy"] = round(
                    1 - abs(n - args.expected_cows) / args.expected_cows, 4
                )
        report[label] = entry

    if "base" in report and "tuned" in report:
        report["delta"] = {
            k: round(report["tuned"][k] - report["base"][k], 4)
            for k in report["base"] if isinstance(report["base"][k], float)
        }

    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
