"""Konfigurasjon for Bergen Boligmonitor."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "bergen_boligmonitor.db"
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"


@dataclass
class SearchAlertFilter:
    """Valgfritt filter for hvilke nye annonser som utløser varsel."""

    name: str = "Standard Bergen"
    max_price: int | None = None
    min_price: int | None = None
    min_bedrooms: int | None = None
    min_sqm: int | None = None
    districts: list[str] = field(default_factory=list)
    property_types: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    exclude_shared: bool = False


@dataclass
class MonitorConfig:
    """Samlet konfigurasjon lastet fra config.json og miljøvariabler."""

    db_path: Path = DEFAULT_DB_PATH
    finn_max_pages: int = 10
    hybel_max_pages: int = 10
    request_delay_sec: float = 0.6
    user_agent: str = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )
    alert_filters: list[SearchAlertFilter] = field(default_factory=list)
    discord_webhook_url: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    email_from: str | None = None
    email_to: str | None = None

    @classmethod
    def load(cls, config_path: Path | None = None) -> "MonitorConfig":
        path = config_path or DEFAULT_CONFIG_PATH
        raw: dict[str, Any] = {}
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))

        db_override = os.environ.get("BERGEN_MONITOR_DB") or raw.get("db_path")
        db_path = Path(db_override) if db_override else DEFAULT_DB_PATH
        if not db_path.is_absolute():
            db_path = PROJECT_ROOT / db_path

        filters: list[SearchAlertFilter] = []
        for item in raw.get("alert_filters", []):
            filters.append(
                SearchAlertFilter(
                    name=item.get("name", "Uten navn"),
                    max_price=item.get("max_price"),
                    min_price=item.get("min_price"),
                    min_bedrooms=item.get("min_bedrooms"),
                    min_sqm=item.get("min_sqm"),
                    districts=list(item.get("districts", [])),
                    property_types=list(item.get("property_types", [])),
                    keywords=list(item.get("keywords", [])),
                    exclude_shared=bool(item.get("exclude_shared", False)),
                )
            )

        notif = raw.get("notifications", {})
        return cls(
            db_path=db_path,
            finn_max_pages=int(raw.get("finn_max_pages", 8)),
            hybel_max_pages=int(raw.get("hybel_max_pages", 5)),
            request_delay_sec=float(raw.get("request_delay_sec", 0.8)),
            alert_filters=filters,
            discord_webhook_url=os.environ.get("DISCORD_WEBHOOK_URL") or notif.get("discord_webhook_url"),
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN") or notif.get("telegram_bot_token"),
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID") or notif.get("telegram_chat_id"),
            smtp_host=os.environ.get("SMTP_HOST") or notif.get("smtp_host"),
            smtp_port=int(os.environ.get("SMTP_PORT") or notif.get("smtp_port", 587)),
            smtp_user=os.environ.get("SMTP_USER") or notif.get("smtp_user"),
            smtp_password=os.environ.get("SMTP_PASSWORD") or notif.get("smtp_password"),
            email_from=os.environ.get("EMAIL_FROM") or notif.get("email_from"),
            email_to=os.environ.get("EMAIL_TO") or notif.get("email_to"),
        )
