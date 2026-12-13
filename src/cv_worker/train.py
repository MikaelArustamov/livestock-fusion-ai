"""СтартСтада — воспроизводимое дообучение YOLOv8n на кадрах фермы.

Пайплайн:
1. Подготовьте датасет в формате YOLO:
       dataset/
         images/{train,val}/  *.jpg
         labels/{train,val}/  *.txt   (class 0 = cow; пустые кадры — пустые .txt)
   Рекомендация: 10–15 коротких роликов фермы, разные смены и освещение,
   пустые кадры и пересечения животных; проходы отметить временем и направлением.
2. Запуск:
       python cv-worker/train.py --data dataset/data.yaml --epochs 50 --imgsz 640

data.yaml:
    path: dataset
    train: images/train
    val: images/val
    names:
      0: cow
"""
import argparse
from pathlib import Path

BASE = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=str(BASE / "dataset" / "data.yaml"))
    parser.add_argument("--base-model", default="yolov8n.pt")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--name", default="startstada-finetune")
    args = parser.parse_args()

    from ultralytics import YOLO

    model = YOLO(args.base_model)
    results = model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        name=args.name,
        seed=42,
        deterministic=True,
        patience=10,
        device=pick_device(),
    )
    print("Обучение завершено. Лучшая модель:", model.trainer.best)
    return 0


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


if __name__ == "__main__":
    raise SystemExit(main())
