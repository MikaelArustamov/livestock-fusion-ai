"""E2E-приёмка «СтартСтада» в headless Chrome через Playwright.
Проверки по ТЗ: 1440x900 и 1280x800 без горизонтальной прокрутки,
полный сценарий загрузки/анализа видео, пустое состояние, дубли телеметрии.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5173"
PROJECT = Path(__file__).resolve().parent.parent.parent
SHOTS = PROJECT / "screenshots"
DEMO = PROJECT / "demo-videos"

PASS = []
FAIL = []


def check(name: str, cond: bool, extra: str = ""):
    (PASS if cond else FAIL).append(f"{name}{(' — ' + extra) if extra else ''}")
    print(("  ✓ " if cond else "  ✗ ") + name + (f" ({extra})" if extra else ""))


def no_h_scroll(page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for w, h in [(1440, 900), (1280, 800)]:
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            tag = f"{w}x{h}"
            print(f"== Разрешение {tag} ==")

            # ---------- Обзор ----------
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_selector("text=Обзор")
            check(f"[{tag}] нет горизонтальной прокрутки (обзор)", no_h_scroll(page))
            check(f"[{tag}] KPI видны на первом экране", page.locator("text=Животных в стаде").first.is_visible())
            page.screenshot(path=str(SHOTS / f"overview-{tag}.png"), full_page=True)

            # ---------- Анализ видео: загрузка ferma_test.mp4 ----------
            page.locator("button", has_text="Анализ видео").first.click()
            page.wait_for_selector("text=Анализ видео")
            page.set_input_files("input[type=file]", str(DEMO / "ferma_test.mp4"))
            # Сначала ждём, что заголовок сменился на новый файл (не пилюля прошлого ролика)
            page.wait_for_selector("p:has-text('ferma_test.mp4')", timeout=60000)
            print("  … загрузка и анализ ferma_test.mp4")
            # Ждём статуса «Готово» (pill) до 6 минут
            ok_done = False
            for _ in range(180):
                pills = page.locator('[data-testid="status-pill"]')
                if pills.count() and "Готово" in pills.first.inner_text():
                    ok_done = True
                    break
                time.sleep(2)
            check(f"[{tag}] анализ ferma_test.mp4 завершён («Готово»)", ok_done)

            # Список событий
            page.wait_for_selector("h2:has-text('События')")
            time.sleep(1.5)
            events = page.locator("ul li button", has_text="Корова")
            n_events = events.count()
            check(f"[{tag}] события появились", n_events > 0, f"событий: {n_events}")

            # Клик по событию → перемотка
            if n_events > 0:
                before = page.evaluate(
                    "parseFloat(document.querySelector('video')?.currentTime ?? '0')"
                )
                events.first.click()
                time.sleep(1.2)
                after = page.evaluate(
                    "parseFloat(document.querySelector('video')?.currentTime ?? '0')"
                )
                check(f"[{tag}] клик по событию перематывает видео", after > before, f"{before:.1f}→{after:.1f}")

            # Рамки вкл/выкл
            toggle = page.locator("button", has_text="Рамки")
            toggle.click()
            time.sleep(0.4)
            check(f"[{tag}] тумблер: рамки скрыты", page.locator("button", has_text="Рамки скрыты").count() > 0)
            toggle.click()
            time.sleep(0.4)
            check(f"[{tag}] тумблер: рамки включены", page.locator("button", has_text="Рамки включены").count() > 0)

            # F5 — результат сохраняется
            page.reload(wait_until="networkidle")
            time.sleep(1.5)
            check(f"[{tag}] после F5 ролик и результат на экране",
                  page.locator('[data-testid="status-pill"]:has-text("Готово")').count() > 0 and page.get_by_role("heading", name="События").is_visible())
            check(f"[{tag}] нет горизонтальной прокрутки (анализ видео)", no_h_scroll(page))
            page.screenshot(path=str(SHOTS / f"video-analysis-{tag}.png"), full_page=True)

            # ---------- Пустое состояние ----------
            page.set_input_files("input[type=file]", str(DEMO / "empty_no_cows.mp4"))
            page.wait_for_selector("p:has-text('empty_no_cows.mp4')", timeout=60000)
            ok_empty = False
            for _ in range(120):
                if page.locator("text=За весь ролик коровы не обнаружены").count() > 0:
                    ok_empty = True
                    break
                time.sleep(2)
            check(f"[{tag}] пустое состояние (empty_no_cows.mp4)", ok_empty)
            page.screenshot(path=str(SHOTS / f"video-empty-{tag}.png"), full_page=True)

            # ---------- Удаление видео ----------
            n_select_before = page.locator("select option").count()
            page.locator("button[title='Удалить ролик и результат']").click()
            time.sleep(1.5)
            n_select_after = page.locator("select option").count()
            check(f"[{tag}] удаление пустого ролика работает", n_select_after == n_select_before - 1,
                  f"{n_select_before}→{n_select_after}")

            # ---------- Устройства: тест на дубли + перепривязка ----------
            page.locator("button", has_text="Устройства").first.click()
            page.wait_for_selector("text=Привязка датчика")
            test_btn = page.locator("button", has_text="тестовое показание")
            test_btn.click()
            time.sleep(1.2)
            first_result = page.locator("text=Последний результат:").locator("..").inner_text()
            test_btn.click()
            time.sleep(1.2)
            check(f"[{tag}] двойная отправка: дубль обнаружен",
                  "Дубль проигнорирован" in page.locator("text=Последний результат:").locator("..").inner_text(),
                  first_result.splitlines()[1] if "\n" in first_result else first_result)

            # Перепривязка через UI: SIM-0001 → #1204, затем обратно на #1042
            assign_btn = page.locator("button", has_text="На #1204").first
            assign_btn.click()
            time.sleep(1.5)
            check(f"[{tag}] перепривязка через UI выполнена",
                  "назначен #1204" in page.locator("main").inner_text())
            # Возвращаем на #1042 через поле ввода
            tag_input = page.locator("input[placeholder='#1042']")
            tag_input.fill("#1042")
            page.locator("button", has_text="На #1042").first.click()
            time.sleep(1.5)
            check(f"[{tag}] возврат датчика на #1042",
                  "назначен #1042" in page.locator("main").inner_text())
            page.screenshot(path=str(SHOTS / f"devices-{tag}.png"), full_page=True)

            # ---------- Животные: карточка коровы с ТЕСТ ----------
            page.locator("button", has_text="Животные").first.click()
            page.wait_for_selector("input[placeholder*='Поиск по номеру']")
            time.sleep(2)
            check(f"[{tag}] таблица стада видна", page.locator("text=#1042").first.is_visible())
            body_text = page.locator("main").inner_text()
            check(f"[{tag}] бейдж ТЕСТ в карточке коровы", "ТЕСТ" in body_text)
            check(f"[{tag}] статусы качества отображаются", "Норма" in body_text)
            check(f"[{tag}] нет горизонтальной прокрутки (животные)", no_h_scroll(page))
            page.screenshot(path=str(SHOTS / f"cow-card-{tag}.png"), full_page=True)

            # ---------- Камера: зоны и симуляция потери потока ----------
            page.locator("button", has_text="Камера").first.click()
            page.wait_for_selector("text=виртуальные зоны прохода")
            check(f"[{tag}] зоны A и B отображаются",
                  page.locator("text=Zone A").count() > 0 and page.locator("text=Zone B").count() > 0)
            page.locator("button", has_text="потерю потока").click()
            time.sleep(0.5)
            check(f"[{tag}] потеря потока: сообщение показано", page.locator("text=Видеопоток потерян").count() > 0)
            page.locator("button", has_text="Восстановить поток").click()
            time.sleep(0.5)
            check(f"[{tag}] восстановление потока работает",
                  page.locator("text=восстановлен").count() > 0 or page.locator("text=Поток активен").count() > 0)
            check(f"[{tag}] карточка дообучения видна", page.locator("text=Дообучение модели").is_visible())
            page.screenshot(path=str(SHOTS / f"camera-{tag}.png"), full_page=True)

            ctx.close()
        browser.close()

    print("\n==== ИТОГИ E2E ====")
    print(f"Пройдено: {len(PASS)}, провалено: {len(FAIL)}")
    for f in FAIL:
        print("  FAIL:", f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(run())
