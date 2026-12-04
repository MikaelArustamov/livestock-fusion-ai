"""E2E Фазы 9: симуляция тахикардии → ML → RAG → SSE-тост → карточка коровы → ассистент.

Запуск (платформа должна работать: ./start-platform.sh):
    .venv/bin/python backend/tests/e2e_phase9.py
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5173"
PROJECT = Path(__file__).resolve().parent.parent.parent
SHOTS = PROJECT / "screenshots"
SHOTS.mkdir(exist_ok=True)

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(f"{name}{(' — ' + extra) if extra else ''}")
    print(("  ✓ " if cond else "  ✗ ") + name + (f" ({extra})" if extra else ""))


def no_h_scroll(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for w, h in [(1440, 900), (1280, 800)]:
            tag = f"{w}x{h}"
            print(f"== {tag} ==")
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()

            # ---------- Обзор: статус пайплайна ----------
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_selector("text=Активные алерты ИИ-ветеринара")
            page.wait_for_selector("text=Шина:")
            check(f"[{tag}] статус пайплайна виден", "Redis" in page.locator("main").inner_text() or "SQLite" in page.locator("main").inner_text())
            check(f"[{tag}] нет горизонтальной прокрутки (обзор)", no_h_scroll(page))

            # ---------- Устройства: симуляция тахикардии ----------
            page.locator("button", has_text="Устройства").first.click()
            page.wait_for_selector("text=Симуляция сценариев для защиты")
            coospo_visible = False
            try:
                page.wait_for_selector("text=COOSPO-H6-01", timeout=8000)
                coospo_visible = True
            except Exception:  # noqa: BLE001
                pass
            check(f"[{tag}] COOSPO-H6-01 в списке", coospo_visible)
            page.screenshot(path=str(SHOTS / f"p9-devices-{tag}.png"), full_page=True)

            print("  … запускаю симуляцию тахикардии 122 bpm")
            page.locator("button", has_text="тахикардию 122 bpm").click()
            pause = 0
            toast_seen = False
            retried = False
            while pause < 60:
                if page.locator("text=ахикардия").count() > 0:
                    toast_seen = True
                    break
                # однократный ретрай (cooldown воркера/бэклог шины)
                if pause in (16, 17) and not retried:
                    retried = True
                    page.locator("button", has_text="тахикардию 122 bpm").click()
                time.sleep(1)
                pause += 1
            check(f"[{tag}] SSE-тост алерта всплыл за {pause + 3} сек", toast_seen)
            time.sleep(1.5)
            page.screenshot(path=str(SHOTS / f"p9-alert-toast-{tag}.png"), full_page=True)

            # ---------- Карточка коровы #1042: рекомендации и график ----------
            toast_card = page.locator("button", has_text="Открыть карточку")
            if toast_card.count():
                toast_card.first.click()
            else:
                page.locator("button", has_text="Животные").first.click()
                page.wait_for_selector("input[placeholder*='Поиск по номеру']")
            time.sleep(2.5)
            body = page.locator("main").inner_text()
            check(f"[{tag}] блок «Рекомендации ИИ-ветеринара»", "Рекомендации ИИ-ветеринара" in body)
            check(f"[{tag}] рекомендация с источником протокола", "протокол:" in body)
            check(f"[{tag}] живой пульс виден", "Пульс в реальном времени" in body and "уд/мин" in body)
            check(f"[{tag}] чат ИИ-ветеринара виден", "Спросить ИИ-ветеринара" in body)
            check(f"[{tag}] бейдж режима (Groq RAG / Qdrant Offline)",
                  "Groq RAG" in body or "Qdrant Offline" in body)
            check(f"[{tag}] нет горизонтальной прокрутки (карточка)", no_h_scroll(page))
            page.screenshot(path=str(SHOTS / f"p9-cow-card-hr-{tag}.png"), full_page=True)

            # ---------- Вопрос ассистенту ----------
            page.locator("button", has_text="Оцени текущий риск").first.click()
            answered = False
            for _ in range(30):
                time.sleep(1)
                # ответ появляется как карточка с «протокол:» после первой (алертной) — считаем по количеству блоков summary
                blocks = page.locator("text=протокол:").count()
                if blocks >= 2:
                    answered = True
                    break
            check(f"[{tag}] ассистент ответил осмысленно", answered)
            page.screenshot(path=str(SHOTS / f"p9-assistant-{tag}.png"), full_page=True)

            ctx.close()
        browser.close()

    print("\n==== ИТОГИ E2E Фазы 9 ====")
    print(f"Пройдено: {len(PASS)}, провалено: {len(FAIL)}")
    for f in FAIL:
        print("  FAIL:", f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(run())
