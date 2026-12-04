FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY cv-worker ./cv-worker
COPY frontend ./frontend
COPY demo-videos ./demo-videos
COPY startstada.db* ./

RUN cd frontend && npm install --no-audit --no-fund && npm run build

ENV STARTSTADA_DB=/data/startstada.db
ENV STARTSTADA_UPLOADS=/data/uploads
RUN mkdir -p /data/uploads

EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
