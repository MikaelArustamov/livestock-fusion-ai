"""Anti-Slop Audit редизайна: плотность, hairlines, 0 эмодзи, 0 брендов, 0 тяжёлых теней."""
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5173"
SHOTS = Path("/Users/Mika/PycharmProjects/Prototype_CV/screenshots")
SHOTS.mkdir(exist_ok=True)

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(f"{name}{(' — ' + extra) if extra else ''}")
    print(("  ✓ " if cond else "  ✗ ") + name + (f" ({extra})" if extra else ""))


EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U00002B00-\U00002BFF\U0001F1E6-\U0001F1FF]"
)
FORBIDDEN = re.compile(r"coospo|macbook|telegram", re.IGNORECASE)
BAD_SHADOW = ("shadow-sm", "shadow-md", "shadow-lg", "shadow-xl", "shadow-2xl")


def audit_dom(page, tag):
    body = page.locator("body").inner_text()
    emojis = EMOJI_RE.findall(body)
    check(f"[{tag}] 0 эмодзи в DOM", len(emojis) == 0, f"найдено: {emojis[:5]}" if emojis else "")
    brands = FORBIDDEN.findall(body)
    check(f"[{tag}] 0 брендов (Coospo/MacBook/Telegram)", len(brands) == 0, f"{brands[:3]}" if brands else "")
    shadow_els = page.evaluate(
        """() => [...document.querySelectorAll('*')].filter(el =>
            ['shadow-sm','shadow-md','shadow-lg','shadow-xl','shadow-2xl'].some(c => el.classList.contains(c))
        ).length"""
    )
    check(f"[{tag}] 0 запрещённых теней", shadow_els == 0, f"{shadow_els} элементов")
    gradients = page.evaluate(
        """() => [...document.querySelectorAll('*')].filter(el =>
            [...el.classList].some(c => c.startsWith('bg-gradient'))
        ).length"""
    )
    check(f"[{tag}] 0 градиентов", gradients == 0, f"{gradients} элементов")


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for w, h in [(1440, 900), (1280, 800)]:
            tag = f"{w}x{h}"
            print(f"== {tag} ==")
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()

            # Обзор
            page.goto(BASE, wait_until="load")
            page.wait_for_selector("text=Очередь алертов")
            page.wait_for_timeout(1500)
            check(f"[{tag}] обзор: нет горизонтальной прокрутки", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
            audit_dom(page, f"{tag} обзор")
            page.screenshot(path=str(SHOTS / f"redesign-overview-{tag}.png"), full_page=True)

            # Карточка коровы
            page.locator("button", has_text="Стадо").first.click()
            page.wait_for_selector("td.mono")
            page.locator("tbody tr").first.click()
            page.wait_for_selector("text=Биометрия пульса", timeout=10000)
            page.wait_for_timeout(2000)
            check(f"[{tag}] карточка: нет горизонтальной прокрутки", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
            audit_dom(page, f"{tag} карточка")
            body = page.locator("main").inner_text()
            check(f"[{tag}] инспектор ИИ-ветеринара присутствует", "ИИ-Ветеринар" in body.upper() or "ИИ-ВЕТЕРИНАР" in body)
            page.screenshot(path=str(SHOTS / f"redesign-cow-detail-{tag}.png"), full_page=True)

            # Устройства
            page.locator("button", has_text="Устройства").first.click()
            page.wait_for_selector("text=Тестирование ML-пайплайна", timeout=8000)
            page.wait_for_timeout(800)
            check(f"[{tag}] устройства: нет горизонтальной прокрутки", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
            audit_dom(page, f"{tag} устройства")
            page.screenshot(path=str(SHOTS / f"redesign-devices-{tag}.png"), full_page=True)

            ctx.close()
        browser.close()

    print(f"\n==== ANTI-SLOP AUDIT: {len(PASS)} passed, {len(FAIL)} failed ====")
    for f in FAIL:
        print("  FAIL:", f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(run())
