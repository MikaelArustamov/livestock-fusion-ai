import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.responses import StreamingResponse

from .database import BASE_DIR, UPLOADS_DIR, init_db
from .routers import agent, alerts, devices, farm, groups, telemetry, videos
from .seed import seed_if_empty

app = FastAPI(title="СтартСтада API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(videos.router)
app.include_router(farm.router)
app.include_router(devices.router)
app.include_router(telemetry.router)
app.include_router(alerts.router)
app.include_router(groups.router)
app.include_router(agent.router)


@app.on_event("startup")
def startup():
    init_db()
    from .database import SessionLocal

    db = SessionLocal()
    try:
        seed_if_empty(db)
        from .seed_groups import seed_groups
        seed_groups(db)
    finally:
        db.close()


RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


@app.get("/api/uploads/{filename}")
def serve_upload(filename: str, request: Request):
    if "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Некорректное имя файла")
    path = UPLOADS_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Файл не найден")

    file_size = path.stat().st_size
    range_header = request.headers.get("range")
    if range_header:
        m = RANGE_RE.match(range_header.strip())
        if m:
            start = int(m.group(1)) if m.group(1) else 0
            end = int(m.group(2)) if m.group(2) else file_size - 1
            end = min(end, file_size - 1)
            if start > end or start >= file_size:
                from starlette.responses import Response

                return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})

            def iterator():
                with path.open("rb") as f:
                    f.seek(start)
                    remaining = end - start + 1
                    while remaining > 0:
                        chunk = f.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                        yield chunk

            return StreamingResponse(
                iterator(),
                status_code=206,
                media_type="video/mp4",
                headers={
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(end - start + 1),
                },
            )

    return FileResponse(path, media_type="video/mp4", headers={"Accept-Ranges": "bytes"})


@app.get("/api/health")
def health():
    return {"status": "ok"}


# Раздача собранного фронтенда (для Docker/прода), если каталог dist существует
_dist = BASE_DIR / "frontend" / "dist"
if _dist.exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="static")
