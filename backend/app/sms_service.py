"""Отправка SMS ветеринару через российские шлюзы (SMS Aero / SMSC.ru).

Конфигурация через .env:
  SMS_PROVIDER=smsaero|smsc        — выбор шлюза (по умолчанию определяется по ключам)
  SMSAERO_EMAIL, SMSAERO_API_KEY, SMSAERO_SIGN  — SMS Aero (gate.smsaero.ru)
  SMSC_LOGIN, SMSC_PASSWORD, SMSC_SENDER        — SMSC.ru
  VET_PHONE                        — телефон ветеринара по умолчанию (+7...)

Если шлюз не настроен, send_sms возвращает status="not_configured" и текст —
фронтенд покажет отчёт и предложит отправить через sms:-ссылку с телефона.
"""
import logging
import os

import httpx

log = logging.getLogger("sms")


def _provider() -> str | None:
    explicit = os.getenv("SMS_PROVIDER", "").strip().lower()
    if explicit in ("smsaero", "smsc"):
        return explicit
    if os.getenv("SMSAERO_EMAIL") and os.getenv("SMSAERO_API_KEY"):
        return "smsaero"
    if os.getenv("SMSC_LOGIN") and os.getenv("SMSC_PASSWORD"):
        return "smsc"
    return None


def vet_phone() -> str | None:
    return os.getenv("VET_PHONE") or None


def send_sms(phone: str, text: str) -> dict:
    """Отправляет SMS. Возвращает {status: sent|error|not_configured, provider?, detail?}."""
    provider = _provider()
    if provider is None:
        log.info("SMS-шлюз не настроен — текст отчёта возвращён без отправки")
        return {"status": "not_configured"}

    try:
        if provider == "smsaero":
            resp = httpx.post(
                "https://gate.smsaero.ru/v2/sms/send",
                auth=(os.environ["SMSAERO_EMAIL"], os.environ["SMSAERO_API_KEY"]),
                json={"number": phone, "text": text, "sign": os.getenv("SMSAERO_SIGN", "SMS Aero")},
                timeout=15,
            )
            ok = resp.status_code == 200 and resp.json().get("success", False)
            return {"status": "sent" if ok else "error", "provider": "smsaero",
                    "detail": None if ok else resp.text[:300]}

        # smsc.ru
        resp = httpx.get(
            "https://smsc.ru/sys/send.php",
            params={
                "login": os.environ["SMSC_LOGIN"],
                "psw": os.environ["SMSC_PASSWORD"],
                "phones": phone,
                "mes": text,
                "sender": os.getenv("SMSC_SENDER", ""),
                "charset": "utf-8",
                "fmt": 3,
            },
            timeout=15,
        )
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        ok = resp.status_code == 200 and "id" in data
        return {"status": "sent" if ok else "error", "provider": "smsc",
                "detail": None if ok else resp.text[:300]}
    except Exception as exc:  # noqa: BLE001
        log.warning("SMS send failed: %s", exc)
        return {"status": "error", "provider": provider, "detail": str(exc)[:300]}
