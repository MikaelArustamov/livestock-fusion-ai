"""Конфигурация ML-пайплайна «СтартСтада» (.env из корня проекта)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _bool(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    redis_url: str = field(default_factory=lambda: os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"))
    demo_mode: bool = field(default_factory=lambda: _bool("DEMO_MODE", "true"))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("LLM_API_KEY", "").strip())
    llm_base_url: str = field(default_factory=lambda: os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1"))
    llm_model: str = field(default_factory=lambda: os.environ.get("LLM_MODEL", "llama-3.3-70b-versatile"))
    telegram_bot_token: str = field(default_factory=lambda: os.environ.get("TELEGRAM_BOT_TOKEN", "").strip())
    telegram_chat_id: str = field(default_factory=lambda: os.environ.get("TELEGRAM_CHAT_ID", "").strip())
    backend_internal_url: str = field(default_factory=lambda: os.environ.get("BACKEND_INTERNAL_URL", "http://127.0.0.1:8000"))

    @property
    def window_sec(self) -> int:
        """Скользящее окно агрегации сенсоров."""
        return 12 if self.demo_mode else 1800

    @property
    def cooldown_sec(self) -> int:
        """Cooldown повторных алертов на пару (cow_id, anomaly_type)."""
        return 25 if self.demo_mode else 900

    @property
    def stale_after_sec(self) -> int:
        """Порог 'нет пакетов от датчика' для device_offline_stale."""
        return 30 if self.demo_mode else 1800


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
