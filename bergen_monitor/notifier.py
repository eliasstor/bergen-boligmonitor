"""Varsling (Discord, Telegram, e-post) for nye annonser og prisendringer."""

from __future__ import annotations

import json
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Any

from .config import MonitorConfig, SearchAlertFilter


def matches_filter(listing: dict[str, Any], flt: SearchAlertFilter) -> bool:
    """Sjekker om en annonse treffer et brukerdefinert søkefilter."""
    price = listing.get("price_nok")
    if flt.max_price is not None and (price is None or price > flt.max_price):
        return False
    if flt.min_price is not None and (price is None or price < flt.min_price):
        return False
    if flt.min_bedrooms is not None:
        beds = listing.get("bedrooms")
        if beds is None or beds < flt.min_bedrooms:
            return False
    if flt.min_sqm is not None:
        sqm = listing.get("sqm")
        if sqm is None or sqm < flt.min_sqm:
            return False
    if flt.exclude_shared and listing.get("is_shared"):
        return False
    if flt.districts:
        allowed = {d.lower() for d in flt.districts}
        if (listing.get("district") or "").lower() not in allowed:
            return False
    if flt.property_types:
        allowed_types = {t.lower() for t in flt.property_types}
        if (listing.get("property_type") or "").lower() not in allowed_types:
            return False
    if flt.keywords:
        haystack = f"{listing.get('title', '')} {listing.get('address', '')}".lower()
        if not any(kw.lower() in haystack for kw in flt.keywords):
            return False
    return True


def format_notification_message(
    matched_by_filter: dict[str, list[dict[str, Any]]],
    price_changes: list[dict[str, Any]],
    market_summary: dict[str, Any],
) -> str:
    lines: list[str] = ["Bergen Boligmonitor – Daglig oppdatering"]
    med = market_summary.get("median_price_whole")
    active = market_summary.get("active_listings", 0)
    lines.append(
        f"Aktive annonser: {active} | Median leie (hele boliger): "
        f"{f'{med:,} kr'.replace(',', ' ') if med else '–'}"
    )
    lines.append("")

    for filter_name, items in matched_by_filter.items():
        if not items:
            continue
        lines.append(f"Nye treff ({filter_name}) – {len(items)} stk:")
        for item in items[:10]:
            price_str = f"{item['price_nok']:,} kr".replace(",", " ") if item.get("price_nok") else "Pris ikke oppgitt"
            sqm_str = f"{item['sqm']} m²" if item.get("sqm") else ""
            meta = " · ".join(p for p in [item.get("district"), price_str, sqm_str] if p)
            lines.append(f"- {item['title']} ({meta})\n  {item['url']}")
        if len(items) > 10:
            lines.append(f"  ... og {len(items) - 10} flere.")
        lines.append("")

    drops = [p for p in price_changes if p.get("delta", 0) < 0]
    if drops:
        lines.append(f"Prisnedsettelser ({len(drops)} stk):")
        for d in drops[:5]:
            lines.append(
                f"- {d['title']} ({d['district']}): "
                f"{d['old_price']:,} -> {d['new_price']:,} kr\n  {d['url']}".replace(",", " ")
            )

    return "\n".join(lines).strip()


def send_notifications(
    config: MonitorConfig,
    new_listings: list[dict[str, Any]],
    price_changes: list[dict[str, Any]],
    market_summary: dict[str, Any],
) -> dict[str, Any]:
    """Sender varsler til konfigurerte kanaler dersom det finnes relevante treff."""
    if config.alert_filters:
        matched = {
            flt.name: [item for item in new_listings if matches_filter(item, flt)]
            for flt in config.alert_filters
        }
    else:
        matched = {"Alle nye i Bergen": new_listings}

    total_matched = sum(len(v) for v in matched.values())
    drops = [p for p in price_changes if p.get("delta", 0) < 0]
    if total_matched == 0 and not drops:
        return {"sent": False, "reason": "Ingen nye treff eller prisnedsettelser"}

    message = format_notification_message(matched, price_changes, market_summary)
    results: dict[str, Any] = {"sent": False, "channels": {}}

    # Discord Webhook
    if config.discord_webhook_url:
        try:
            payload = json.dumps({"content": message[:1950]}).encode("utf-8")
            req = urllib.request.Request(
                config.discord_webhook_url,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "BergenBoligMonitor/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15):
                results["channels"]["discord"] = "ok"
                results["sent"] = True
        except urllib.error.URLError as exc:
            results["channels"]["discord"] = f"error: {exc}"

    # Telegram Bot API
    if config.telegram_bot_token and config.telegram_chat_id:
        try:
            tg_url = f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
            payload = json.dumps(
                {
                    "chat_id": config.telegram_chat_id,
                    "text": message[:4000],
                    "disable_web_page_preview": True,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                tg_url,
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=15):
                results["channels"]["telegram"] = "ok"
                results["sent"] = True
        except urllib.error.URLError as exc:
            results["channels"]["telegram"] = f"error: {exc}"

    # E-post (SMTP)
    if config.smtp_host and config.email_to:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"Bergen Boligmonitor: {total_matched} nye treff"
            msg["From"] = config.email_from or config.smtp_user or "bergen-boligmonitor@localhost"
            msg["To"] = config.email_to
            msg.set_content(message)
            with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=15) as server:
                server.starttls()
                if config.smtp_user and config.smtp_password:
                    server.login(config.smtp_user, config.smtp_password)
                server.send_message(msg)
            results["channels"]["email"] = "ok"
            results["sent"] = True
        except Exception as exc:
            results["channels"]["email"] = f"error: {exc}"

    return results
