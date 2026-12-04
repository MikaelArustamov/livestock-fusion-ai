import json
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import cv2
from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import BASE_DIR, UPLOADS_DIR, get_db
from ..models import FarmEvent, Video, VideoDetectionTrack
from ..schemas import VideoDetailOut, VideoOut, VideoUploadedOut

router = APIRouter(prefix="/api/videos", tags=["videos"])

CV_WORKER = BASE_DIR / "cv-worker" / "inference.py"

# video_id -> запущен ли процесс анализа (внутрипроцессная защита от дублей)
_analyzing: set[int] = set()
_analyzing_lock = threading.Lock()


def _probe(path: Path) -> tuple[float, int, int]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise HTTPException(status_code=400, detail="Не удалось прочитать MP4-файл (проверьте кодек H.264)")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = frames / fps if fps > 0 else 0.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    return round(duration, 2), width, height


def _run_worker(video_id: int, video_path: str, db_path: Path) -> None:
    from ..database import SessionLocal

    proc = subprocess.Popen(
        [sys.executable, str(CV_WORKER), "--video", video_path, "--db", str(db_path), "--video-id", str(video_id)],
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    _, stderr = proc.communicate()

    db = SessionLocal()
    try:
        video = db.get(Video, video_id)
        if video is None:
            return
        if proc.returncode == 0:
            db.expire(video, ["tracks"])
            tracks = db.scalars(select(VideoDetectionTrack).where(VideoDetectionTrack.video_id == video_id)).all()
            video.status = "done"
            video.found_any = len(tracks) > 0
            video.error_message = None
            db.add(FarmEvent(event_type="video_analyzed",
                             description=f"Видео «{video.original_name}» проанализировано: найдено коров — {len(tracks)}"))
            db.commit()

            # Публикуем события CV в шину: сводка + проходы через зоны
            from ..telemetry_service import publish_event_async

            publish_event_async(
                "stream:cv_events",
                source="cv-worker",
                payload={
                    "video_id": video_id,
                    "video_name": video.original_name,
                    "tracks_count": len(tracks),
                    "zone_crossings": [
                        {"local_label": t.local_label, "zone_crossing": t.zone_crossing,
                         "visual_tag_confirmed": t.visual_tag_confirmed}
                        for t in tracks if t.zone_crossing != "none"
                    ],
                },
            )
        else:
            video.status = "error"
            video.found_any = False
            video.error_message = (stderr or "Ошибка анализа").strip().splitlines()[-1][:500]
        db.commit()
    finally:
        db.close()
        with _analyzing_lock:
            _analyzing.discard(video_id)



MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 МБ


@router.post("/upload", response_model=VideoUploadedOut)
async def upload_video(file: UploadFile, db: Session = Depends(get_db)):
    if not (file.filename or "").lower().endswith(".mp4"):
        raise HTTPException(status_code=400, detail="Принимаются только MP4-файлы")

    filename = f"{uuid.uuid4().hex}.mp4"
    dest = UPLOADS_DIR / filename
    size = 0
    with dest.open("wb") as f:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                f.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Файл слишком большой (лимит 500 МБ)")
            f.write(chunk)
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Пустой файл")

    try:
        duration, width, height = _probe(dest)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    video = Video(
        filename=filename,
        original_name=file.filename,
        file_path=str(dest),
        duration_sec=duration,
        width=width,
        height=height,
        status="uploading",
    )
    db.add(video)
    db.commit()
    db.refresh(video)
    return video


@router.delete("/{video_id}")
def delete_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Видео не найдено")
    with _analyzing_lock:
        if video_id in _analyzing:
            raise HTTPException(status_code=409, detail="Нельзя удалить видео во время анализа")
    db.query(VideoDetectionTrack).filter(VideoDetectionTrack.video_id == video_id).delete()
    db.delete(video)
    db.commit()
    Path(video.file_path).unlink(missing_ok=True)
    return {"status": "deleted"}


@router.post("/{video_id}/analyze", response_model=VideoOut)
def analyze_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Видео не найдено")
    path = Path(video.file_path)
    if not path.exists():
        video.status = "error"
        video.error_message = "Файл не найден на диске"
        db.commit()
        raise HTTPException(status_code=409, detail=video.error_message)

    with _analyzing_lock:
        if video_id in _analyzing:
            return video
        _analyzing.add(video_id)

    # Сброс прошлого результата
    db.query(VideoDetectionTrack).filter(VideoDetectionTrack.video_id == video_id).delete()
    video.status = "analyzing"
    video.error_message = None
    video.found_any = False
    db.commit()

    threading.Thread(target=_run_worker, args=(video_id, str(path), BASE_DIR / "startstada.db"), daemon=True).start()
    return video


def _track_to_out(track: VideoDetectionTrack) -> dict:
    from ..schemas import DetectionTrackOut

    out = DetectionTrackOut.model_validate(track)
    out.frames = json.loads(track.frames_json or "[]")
    return out


@router.get("", response_model=list[VideoOut])
def list_videos(db: Session = Depends(get_db)):
    return db.scalars(select(Video).order_by(Video.created_at.desc())).all()


@router.get("/{video_id}", response_model=VideoDetailOut)
def get_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Видео не найдено")
    tracks = db.scalars(
        select(VideoDetectionTrack)
        .where(VideoDetectionTrack.video_id == video_id)
        .order_by(VideoDetectionTrack.first_seen_sec)
    ).all()
    out = VideoDetailOut.model_validate(video)
    out.events = [_track_to_out(t) for t in tracks]
    return out
