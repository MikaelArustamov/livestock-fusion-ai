.PHONY: setup dev test build-frontend bench eval docker clean

PY := .venv/bin/python

setup:            ## установить зависимости (uv + npm)
	uv sync --group ml
	cd frontend && npm install --no-audit --no-fund

dev:              ## поднять всю платформу (backend :8000, frontend :5173)
	./start-platform.sh

test:             ## pytest (backend + ML-пайплайн)
	$(PY) -m pytest -q

build-frontend:   ## типы + production-сборка
	cd frontend && npm run build

bench:            ## бенчмарк CV: FPS + стабильность треков
	$(PY) scripts/bench_cv.py --video demo-videos/01_barn_feeding.mp4 --max-frames 300

eval:             ## P/R/F1/AP50 против pseudo-GT (YOLO11x-seg)
	$(PY) scripts/eval_pr.py --video demo-videos/01_barn_feeding.mp4 demo-videos/05_rotary_parlor.mp4 \
		--frames 150 --curve-out docs/assets/pr-curve.json

docker:           ## сборка и запуск контейнера
	docker compose -f infra/docker-compose.yml up --build

clean:            ## удалить кэши и артефакты сборки
	rm -rf .pytest_cache .ruff_cache frontend/dist frontend/node_modules/.vite
	find . -name "__pycache__" -not -path "./frontend/node_modules/*" -exec rm -rf {} + 2>/dev/null || true
