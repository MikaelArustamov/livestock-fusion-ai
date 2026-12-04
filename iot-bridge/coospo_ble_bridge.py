"""BLE-мост «СтартСтада»: нагрудный пульсометр Coospo H6 → FastAPI.

Подключается к пульсометру по Bluetooth LE (Heart Rate Service),
парсит BPM из характеристики 2A37 и раз в секунду отправляет показания
в POST /api/telemetry с идемпотентным ключом (SHA-256).

Запуск:
    python iot-bridge/coospo_ble_bridge.py                 # автопоиск и подключение
    python iot-bridge/coospo_ble_bridge.py --scan          # только сканировать и выйти
    python iot-bridge/coospo_ble_bridge.py --name "H6M"    # фильтр по имени
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

log = logging.getLogger("coospo_bridge")

HRS_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
NAME_HINTS = ("coospo", "h6", "hw", "heart rate")
DEVICE_CODE = "COOSPO-H6-01"
SEND_INTERVAL_SEC = 1.0

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from ml_pipeline.config import get_settings  # noqa: E402


def parse_heart_rate(data: bytearray) -> int | None:
    """Спецификация Heart Rate Measurement (0x2A37): flags(1) + bpm."""
    if len(data) < 2:
        return None
    flags = data[0]
    if flags & 0x01:  # формат uint16 LE
        if len(data) < 3:
            return None
        return int.from_bytes(data[1:3], byteorder="little")
    return data[1]


def idempotency_key(ts_epoch: int) -> str:
    # Ключ стабильный в пределах секунды: повтор сети не создаст дубль
    raw = f"{DEVICE_CODE}|heart_rate|{ts_epoch}"
    return hashlib.sha256(raw.encode()).hexdigest()


class CoospoBridge:
    def __init__(self, backend_url: str, name_filter: str | None = None):
        self.backend_url = backend_url.rstrip("/")
        self.name_filter = (name_filter or "").lower() or None
        self.latest_bpm: int | None = None
        self.last_sent_epoch = 0
        self.sent_count = 0

    # ---------- discovery ----------

    async def find_device(self):
        from bleak import BleakScanner

        log.info("Сканирую BLE (5 сек), ищу Heart Rate Service / имя coospo|h6|hw ...")
        devices = await BleakScanner.discover(timeout=5.0, return_adv=False)
        candidates = []
        for d in devices:
            name = (d.name or "").lower()
            uuids = [u.lower() for u in (d.metadata.get("uuids") or [])]
            if HRS_SERVICE_UUID in uuids or any(h in name for h in NAME_HINTS):
                candidates.append(d)
        if self.name_filter:
            candidates = [d for d in candidates if self.name_filter in (d.name or "").lower()]
        if not candidates:
            log.warning("Пульсометр не найден. Убедитесь, что ремень надет и смочены электроды.")
            for d in devices:
                if d.name:
                    log.info("Найдено устройство: %s [%s]", d.name, d.address)
            return None
        best = candidates[0]
        log.info("Найден пульсометр: %s [%s]", best.name, best.address)
        return best

    # ---------- sending ----------

    def send_once(self) -> None:
        if self.latest_bpm is None:
            return
        now = int(time.time())
        if now - self.last_sent_epoch < SEND_INTERVAL_SEC:
            return
        self.last_sent_epoch = now
        ts = datetime.fromtimestamp(now, tz=timezone.utc)
        payload = {
            "device_code": DEVICE_CODE,
            "metric_type": "heart_rate",
            "value": float(self.latest_bpm),
            "unit": "bpm",
            "source": "ble_coospo_h6",
            "timestamp": ts.isoformat(),
            "quality_status": "ok",
            "is_test": False,
            "idempotency_key": idempotency_key(now),
        }
        try:
            resp = httpx.post(f"{self.backend_url}/api/telemetry", json=payload, timeout=3.0)
            if resp.status_code == 200:
                self.sent_count += 1
                status = resp.json().get("status", "?")
                log.info("%s bpm → %s (всего отправлено: %d)", self.latest_bpm, status, self.sent_count)
            else:
                log.warning("Backend ответил %s: %s", resp.status_code, resp.text[:120])
        except Exception as exc:  # noqa: BLE001
            log.error("Backend недоступен: %s", exc)

    # ---------- connection ----------

    async def run_once(self, address: str) -> float:
        """Подключается и слушает, пока соединение живо. Возвращает длительность сессии."""
        from bleak import BleakClient

        def on_data(_char, data: bytearray):
            bpm = parse_heart_rate(data)
            if bpm is not None and 25 <= bpm <= 250:
                self.latest_bpm = bpm
                self.send_once()

        started = time.time()
        async with BleakClient(address, timeout=10.0) as client:
            log.info("Подключено к %s, подписка на %s", address, HR_MEASUREMENT_UUID)
            await client.start_notify(HR_MEASUREMENT_UUID, on_data)
            while client.is_connected:
                # страховочная отправка, если уведомления редкие
                self.send_once()
                await asyncio.sleep(0.5)
        return time.time() - started

    async def run_forever(self, address: str | None):
        retry = 0
        while True:
            try:
                if address is None:
                    device = await self.find_device()
                    if device is None:
                        log.info("Повтор поиска через 10 сек (Ctrl+C — выход)")
                        await asyncio.sleep(10)
                        continue
                    address = device.address
                session = await self.run_once(address)
                log.warning("Соединение потеряно после %.0f сек, переподключение...", session)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                retry += 1
                wait = min(30.0, 2.0 * retry)
                log.error("Ошибка: %s — повтор через %.0f сек", exc, wait)
                await asyncio.sleep(wait)
            finally:
                address = None  # после обрыва — пересканировать
                self.latest_bpm = None


async def cmd_scan(name_filter: str | None):
    from bleak import BleakScanner

    devices = await BleakScanner.discover(timeout=6.0, return_adv=True)
    found = False
    for d, adv in devices.values():
        name = d.name or ""
        uuids = [u.lower() for u in (adv.uuids or [])]
        if HRS_SERVICE_UUID in uuids or any(h in name.lower() for h in NAME_HINTS):
            log.info("ПУЛЬСОМЕТР: %r [%s] services=%s", name, d.address, uuids)
            found = True
        elif name:
            log.info("Устройство: %r [%s]", name, d.address)
    if not found:
        log.warning("Пульсометр не найден. Наденьте ремень, смочите электроды и повторите.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Coospo H6 BLE → СтартСтада")
    parser.add_argument("--scan", action="store_true", help="только сканировать BLE и выйти")
    parser.add_argument("--address", default=None, help="MAC/UUID устройства (иначе автопоиск)")
    parser.add_argument("--name", default=None, help="фильтр по имени устройства")
    parser.add_argument("--backend", default=get_settings().backend_internal_url)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.scan:
        asyncio.run(cmd_scan(args.name))
        return 0

    bridge = CoospoBridge(args.backend, args.name)
    log.info("Backend: %s; устройство: %s", args.backend, DEVICE_CODE)
    try:
        asyncio.run(bridge.run_forever(args.address))
    except KeyboardInterrupt:
        log.info("Остановлено. Отправлено показаний за сессию: %d", bridge.sent_count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
