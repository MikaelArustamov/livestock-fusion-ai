"""Скриншоты и гифки интерфейса для README.

Пример:
    python scripts/make_readme_assets.py
"""
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5173"
OUT = Path(__file__).resolve().parent.parent / "docs" / "assets"
OUT.mkdir(parents=True, exist_ok=True)
VIEWPORT = {"width": 1440, "height": 900}


def shoot(page, name: str):
    page.screenshot(path=str(OUT / name))
    print("saved", name)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=2)
        page = ctx.new_page()
        page.goto(BASE, wait_until="networkidle")
        time.sleep(1.5)
        shoot(page, "ui-overview.png")

        # видеоаналитика: выбрать проанализированное видео и включить плеер
        page.click('button:visible:has-text("Видеоаналитика")')
        time.sleep(1.5)
        page.select_option("select", index=0)
        time.sleep(1)
        play = page.locator("video")
        if play.count():
            page.evaluate("document.querySelectorAll('video').forEach(v => {v.muted = true; v.play().catch(()=>{})})")
        time.sleep(2.5)
        shoot(page, "ui-video-farmer.png")

        # переключатель «Тех. CV»
        page.click('button:visible:has-text("Тех. CV")')
        time.sleep(2.5)
        shoot(page, "ui-video-tech.png")

        # ИИ-ветеринар
        page.click('button:visible:has-text("Тех. CV")')  # вернуться не обязательно
        agent_btn = page.locator('button:visible:has-text("ИИ")').first
        if agent_btn.count():
            agent_btn.click()
            time.sleep(1)
        shoot(page, "ui-agent.png")
        ctx.close()

        # --- гифка: живой плеер в режиме Тех. CV ---
        ctx = browser.new_context(viewport=VIEWPORT, record_video_dir=str(OUT / "_rec"),
                                  record_video_size={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.goto(BASE, wait_until="networkidle")
        page.click('button:visible:has-text("Видеоаналитика")')
        time.sleep(1.5)
        page.select_option("select", index=0)
        time.sleep(1)
        page.click('button:visible:has-text("Тех. CV")')
        page.evaluate("document.querySelectorAll('video').forEach(v => {v.muted = true; v.play().catch(()=>{})})")
        time.sleep(6)
        video = page.video
        path = video.path()
        ctx.close()
        browser.close()
        (OUT / "ui-demo.webm").write_bytes(Path(path).read_bytes())
        print("saved ui-demo.webm")


if __name__ == "__main__":
    main()
