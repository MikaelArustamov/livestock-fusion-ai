"""Запись демонстрационных скринкастов «СтартСтада» через Playwright.

Создаёт три видео (webm → конвертируются в MP4 отдельно):
  1. screencast-1-video-analysis — загрузка ролика, анализ, рамки на коровах, события, F5
  2. screencast-2-overview-camera — обзор фермы, датчики, камера: зоны и потеря потока
  3. screencast-3-animals-devices — карточка коровы с графиком, датчики, дубли, перепривязка

Запуск (платформа должна работать на :5173):
    .venv/bin/python scripts/make_screencasts.py
"""
import logging
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

log = logging.getLogger("screencasts")

BASE = "http://localhost:5173"
PROJECT = Path(__file__).resolve().parent.parent
DEMO = PROJECT / "demo-videos"
OUT = PROJECT / "screencasts"
OUT.mkdir(exist_ok=True)
VIEWPORT = {"width": 1440, "height": 900}


def wait_pill(page, text: str, timeout_s: int = 360):
    for _ in range(timeout_s // 2):
        pills = page.locator('[data-testid="status-pill"]')
        if pills.count() and text in pills.first.inner_text():
            return True
        time.sleep(2)
    return False


def pause(page, sec: float):
    time.sleep(sec)


def cast1_video_analysis(ctx):
    """Загрузка → анализ → рамки следуют за коровами → события → F5."""
    page = ctx.new_page()
    page.goto(BASE + "/#video", wait_until="networkidle")
    pause(page, 2)

    log.info("• загружаем ferma_test.mp4")
    page.set_input_files("input[type=file]", str(DEMO / "ferma_test.mp4"))
    page.wait_for_selector("p:has-text('ferma_test.mp4')", timeout=60000)
    pause(page, 3)  # видно пилюлю «Анализ…» и трекер этапов

    log.info("  • ждём завершения анализа")
    wait_pill(page, "Готово")
    pause(page, 2)

    log.info("  • проигрываем ролик: рамки следуют за коровами")
    page.evaluate("document.querySelector('video').play()")
    pause(page, 9)  # живые рамки в движении

    log.info("  • клик по событию — перемотка")
    page.locator("ul li button", has_text="Корова").nth(1).click()
    pause(page, 5)

    log.info("  • тумблер рамок: скрыть/показать")
    page.locator("button", has_text="Рамки включены").click()
    pause(page, 3)
    page.locator("button", has_text="Рамки скрыты").click()
    pause(page, 3)

    log.info("  • перезагрузка страницы — результат сохраняется")
    page.reload(wait_until="networkidle")
    pause(page, 4)
    page.close()


def cast2_overview_camera(ctx):
    page = ctx.new_page()
    page.goto(BASE + "/#overview", wait_until="networkidle")
    pause(page, 3)
    page.mouse.wheel(0, 500)
    pause(page, 3)

    page.locator("button", has_text="Камера").first.click()
    pause(page, 2)
    page.locator("button", has_text="потерю потока").click()
    pause(page, 4)
    page.locator("button", has_text="Восстановить поток").click()
    pause(page, 4)
    page.close()


def cast3_animals_devices(ctx):
    page = ctx.new_page()
    page.goto(BASE + "/#animals", wait_until="networkidle")
    pause(page, 3)

    log.info("  • поиск по номеру")
    page.locator("input[placeholder*='Поиск по номеру']").fill("1087")
    pause(page, 3)
    page.locator("input[placeholder*='Поиск по номеру']").fill("")
    pause(page, 3)
    page.locator("table tbody tr", has_text="#1156").click()
    pause(page, 4)
    page.mouse.wheel(0, 400)
    pause(page, 3)

    page.locator("button", has_text="Устройства").first.click()
    pause(page, 2)
    log.info("  • фейковые показания")
    page.locator("button", has_text="фейковые показания").click()
    pause(page, 3)
    log.info("  • тестовое показание дважды — защита от дублей")
    page.locator("button", has_text="тестовое показание").click()
    pause(page, 3)
    page.locator("button", has_text="тестовое показание").click()
    pause(page, 4)
    log.info("  • перепривязка датчика на #1204")
    page.locator("button", has_text="На #1204").first.click()
    pause(page, 4)
    page.close()


def record(name: str, scenario):
    log.info("== {name} ==")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(OUT / "raw"),
            record_video_size=VIEWPORT,
        )
        scenario(ctx)
        video = ctx.pages[-1].video if ctx.pages else None
        ctx.close()  # финализирует запись
        browser.close()
        if video:
            path = video.path()
            final = OUT / f"{name}.webm"
            path.rename(final)
            log.info("  → {final}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    record("screencast-1-video-analysis", cast1_video_analysis)
    record("screencast-2-overview-camera", cast2_overview_camera)
    record("screencast-3-animals-devices", cast3_animals_devices)
    log.info("Готово, исходники в screencasts/raw-webm")
