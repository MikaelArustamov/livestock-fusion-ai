# Changelog

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/),
версионирование — [Semantic Versioning](https://semver.org/lang/ru/).

## [1.2.0] — 2026-12-13

### Added
- Оценка качества детекции `scripts/eval_pr.py`: Precision / Recall / F1 / AP50
  против pseudo-GT (teacher–student, YOLO11x-seg как эталон), экспорт PR-кривой.
- PR-кривая в README (`docs/assets/pr-curve.png`).
- `Makefile`: `setup`, `dev`, `test`, `build-frontend`, `bench`, `eval`, `docker`, `clean`.
- Бенчмарк CV `scripts/bench_cv.py`: FPS + стабильность треков.

### Changed
- Реструктуризация репозитория в `src/`-layout: `src/backend`, `src/ml_pipeline`,
  `src/cv_worker`; Docker-файлы в `infra/`.
- README: бейджи, таблицы (стек, метрики, API, ENV), ASCII-архитектура,
  замеры производительности CV на демо-роликах.
- Конфигурация LLM по умолчанию — локальная Ollama (llama3.1:8b).

### Removed
- BLE-мост пульсометра (`iot-bridge/`) — физического датчика нет, телеметрия — виртуальная.

## [1.1.0] — 2026-12-06

### Added
- Frontier CV: YOLO11s-seg + BoT-SORT с каскадной стабилизацией ID
  (наследование трека, coast 0.5 c, Re-ID через Qdrant с 6-го кадра).
- Локомоционный скоринг хромоты по эпизодам ходьбы (≥ 1.2 c): детренд bob головы + прогиб хребта.
- SMS-отчёт ветеринару (`sms_service.py`, SMS Aero / SMSC).
- Дизайн-система FusionAI, переключатель «Фермер / Тех. CV», логотип.
- БД: 252 коровы, 6 групп × 42, теги #1–#252.

[1.2.0]: https://github.com/MikaelArustamov/livestock-fusion-ai/compare/67e054b...c589f56
