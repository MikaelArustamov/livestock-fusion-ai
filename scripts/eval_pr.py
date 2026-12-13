"""Оценка качества детекции: Precision / Recall / F1 / AP50 + экспорт PR-кривой.

Методология (pseudo-GT, teacher–student): самая тяжёлая модель семейства
(YOLO11x-seg) размечает кадры эталоном, против неё меряется рабочая YOLO11s-seg
жадным матчингом по IoU ≥ 0.5. AP50 — 101-точечная интерполяция по кривой PR
(знаменатель recall — все эталонные объекты, включая полностью пропущенные).

Пример:
    python scripts/eval_pr.py --video demo-videos/05_rotary_parlor.mp4 --frames 200 \
        --curve-out docs/assets/pr-curve.json
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

COW_CLASS = 19  # COCO: cow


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


def iou_row(box: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    """IoU одного бокса (4,) с массивом (M,4), xyxy."""
    if len(boxes) == 0:
        return np.zeros(0)
    lt = np.maximum(boxes[:, :2], box[:2])
    rb = np.minimum(boxes[:, 2:], box[2:])
    wh = np.clip(rb - lt, 0, None)
    inter = wh[:, 0] * wh[:, 1]
    area_b = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    area_a = (box[2] - box[0]) * (box[3] - box[1])
    return inter / np.clip(area_a + area_b - inter, 1e-9, None)


def detect(model, frame, device, conf):
    r = model.predict(frame, conf=conf, classes=[COW_CLASS], verbose=False, device=device)[0]
    if r.boxes is None or len(r.boxes) == 0:
        return np.zeros((0, 4)), np.zeros(0)
    return r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()


def pr_curve(pairs: list[tuple[float, bool]], n_gt: int):
    """Возвращает (recall, precision) по точкам кривой и AP50 (COCO 101-pt)."""
    pairs = sorted(pairs, key=lambda p: -p[0])
    tps = np.cumsum([1 if ok else 0 for _, ok in pairs])
    fps = np.cumsum([0 if ok else 1 for _, ok in pairs])
    recall = tps / max(n_gt, 1)
    precision = tps / np.clip(tps + fps, 1, None)
    ap = float(sum((precision[recall >= t].max() if (recall >= t).any() else 0.0) for t in np.linspace(0, 1, 101)) / 101)
    return recall.tolist(), precision.tolist(), ap


def evaluate(video: str, frames: int, teacher, student, device: str, iou_thr: float = 0.5):
    cap = cv2.VideoCapture(video)
    step = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or frames * 2) // frames)
    pairs: list[tuple[float, bool]] = []
    n_gt = 0
    frames_used = 0

    frame_idx = -1
    while True:
        ok, frame = cap.read()
        frame_idx += 1
        if not ok:
            break
        if frame_idx % step:
            continue
        frames_used += 1
        gt_boxes, _ = detect(teacher, frame, device, conf=0.5)
        st_boxes, st_conf = detect(student, frame, device, conf=0.05)
        n_gt += len(gt_boxes)
        matched: set[int] = set()
        for i in np.argsort(-st_conf):
            is_tp = False
            if len(gt_boxes):
                ious = iou_row(st_boxes[i], gt_boxes)
                j = int(np.argmax(ious))
                if ious[j] >= iou_thr and j not in matched:
                    matched.add(j)
                    is_tp = True
            pairs.append((float(st_conf[i]), is_tp))
    cap.release()

    recall, precision, ap = pr_curve(pairs, n_gt)

    def at(thr: float):
        tp = sum(1 for c, okp in pairs if c >= thr and okp)
        fp = sum(1 for c, okp in pairs if c >= thr and not okp)
        fn = n_gt - tp
        p, r = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
        return p, r, 2 * p * r / max(p + r, 1e-9), tp, fp, fn

    p25, r25, f125, tp25, fp25, fn25 = at(0.25)
    grid = sorted({round(c, 2) for c, _ in pairs})
    best = max((at(t) + (t,) for t in grid), key=lambda x: x[2])
    best_f1, best_f1_conf = best[2], best[6]

    return {
        "video": Path(video).name,
        "frames_evaluated": frames_used,
        "gt_boxes": n_gt,
        "detections": len(pairs),
        "precision@0.25": round(p25, 4),
        "recall@0.25": round(r25, 4),
        "f1@0.25": round(f125, 4),
        "tp@0.25": tp25,
        "fp@0.25": fp25,
        "fn@0.25": fn25,
        "best_f1": round(best_f1, 4),
        "best_f1_conf": best_f1_conf,
        "ap50": round(ap, 4),
        "_curve": {"recall": recall, "precision": precision},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True, nargs="+")
    ap.add_argument("--frames", type=int, default=200)
    ap.add_argument("--teacher", default="yolo11x-seg.pt")
    ap.add_argument("--student", default="yolo11s-seg.pt")
    ap.add_argument("--iou", type=float, default=0.5)
    ap.add_argument("--curve-out", help="сохранить PR-кривую (JSON) для построения графика")
    args = ap.parse_args()

    from ultralytics import YOLO

    device = pick_device()
    teacher, student = YOLO(args.teacher), YOLO(args.student)
    curves = {}
    for video in args.video:
        rep = evaluate(video, args.frames, teacher, student, device, args.iou)
        curves[rep["video"]] = rep.pop("_curve")
        rep.update({"device": device, "teacher": args.teacher, "student": args.student})
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    if args.curve_out:
        out = Path(args.curve_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(curves, ensure_ascii=False))


if __name__ == "__main__":
    main()
