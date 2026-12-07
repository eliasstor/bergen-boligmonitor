"""Automatisk ukentlig oppsummering for Bergen Boligmonitor (Markdown + varsling)."""

from __future__ import annotations

import json
import smtplib
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from .analytics import build_dashboard_payload
from .config import MonitorConfig
from .db import Database


def _fmt(val: float | int | None, suffix: str = "") -> str:
    if val is None:
        return "–"
    if float(val).is_integer():
        return f"{int(round(val)):,}".replace(",", " ") + suffix
    return f"{val:,.1f}".replace(",", " ") + suffix


def generate_weekly_digest(db: Database) -> dict[str, Any]:
    """Bygger ukentlig oppsummering (tekst + Markdown) fra siste 7 dager i databasen."""
    payload = build_dashboard_payload(db)
    market = payload["market"]
    history = payload["daily_history"]
    ssb_kpis = payload["ssb"]["latest_kpis"]
    deals = payload["deals"]
    news = payload["news"]
    politikk = payload["political_cases"]

    now = datetime.now(timezone.utc)
    week_ago = (now - timedelta(days=7)).isoformat()
    with db.connect() as conn:
        new_7d = conn.execute(
            "SELECT COUNT(*) FROM listings WHERE first_seen_at >= ?", (week_ago,)
        ).fetchone()[0]
        new_by_district = [
            (r["district"], r["cnt"])
            for r in conn.execute(
                """
                SELECT district, COUNT(*) AS cnt
                FROM listings
                WHERE first_seen_at >= ?
                GROUP BY district
                ORDER BY cnt DESC
                LIMIT 5
                """,
                (week_ago,),
            ).fetchall()
        ]

    # 7-dagers prisendring hvis historikk finnes
    price_delta_7d: int | None = None
    if len(history) >= 2:
        newest_med = history[-1].get("median_price")
        ref_idx = max(0, len(history) - 7)
        older_med = history[ref_idx].get("median_price")
        if newest_med is not None and older_med is not None:
            price_delta_7d = int(newest_med - older_med)

    date_str = now.date().isoformat()
    delta_str = (
        f" ({'+' if price_delta_7d >= 0 else ''}{_fmt(price_delta_7d, ' kr')} siste 7 d.)"
        if price_delta_7d is not None
        else ""
    )

    md_lines: list[str] = [
        f"# Bergen Boligmonitor – Ukerapport ({date_str})",
        "",
        "## 1. Leiemarkedet i Bergen akkurat nå",
        f"- **Aktive annonser:** {_fmt(market['active_listings'])} (Finn: {market['by_source']['finn']['count']} · Hybel: {market['by_source']['hybel']['count']})",
        f"- **Nye annonser siste 7 dager:** {_fmt(new_7d)}",
        f"- **Median månedsleie (hele boliger):** {_fmt(market['median_price_whole'], ' kr/mnd')}{delta_str}",
        f"- **Median kvadratmeterpris:** {_fmt(market['median_price_per_sqm'], ' kr/m²')}",
        f"- **Gjennomsnittlig liggetid (aktive):** {_fmt(deals['days_on_market']['avg_active_days'], ' dager')}",
        "",
    ]

    if new_by_district:
        md_lines.append("### Mest aktive bydeler (nye annonser siste 7 dager)")
        for dist, cnt in new_by_district:
            md_lines.append(f"- **{dist}:** {cnt} nye annonser")
        md_lines.append("")

    if deals["price_drops"]:
        md_lines.append("## 2. Prisdropp (satt ned i pris)")
        for item in deals["price_drops"][:5]:
            md_lines.append(
                f"- [{item['title']}]({item['url']}) ({item['district']}) — **{_fmt(item['price_nok'], ' kr')}** "
                f"({_fmt(item['price_change_nok'], ' kr')})"
            )
        md_lines.append("")

    if deals["undervalued"]:
        md_lines.append("## 3. Lavest kr/m² i forhold til bydelsmedian")
        for item in deals["undervalued"][:5]:
            md_lines.append(
                f"- [{item['title']}]({item['url']}) ({item['district']}) — {_fmt(item['price_nok'], ' kr')} · "
                f"{_fmt(item['sqm'], ' m²')} ({_fmt(item['price_per_sqm'], ' kr/m²')}, **{item['discount_pct']}%** under bydelsmedian)"
            )
        md_lines.append("")

    md_lines.extend(
        [
            "## 4. Offentlige nøkkeltall (Bergen kommune / SSB)",
            f"- **Boligkø (nye på venteliste):** {_fmt(ssb_kpis['venteliste_nye']['value'] if ssb_kpis.get('venteliste_nye') else None, ' husstander')}",
            f"- **Kommunale boliger i alt:** {_fmt(ssb_kpis['kommunale_boliger_totalt']['value'] if ssb_kpis.get('kommunale_boliger_totalt') else None)}",
            f"- **Midlertidige botilbud:** {_fmt(ssb_kpis['midlertidig_botilbud']['value'] if ssb_kpis.get('midlertidig_botilbud') else None, ' husstander')}",
            f"- **Fullførte boliger (siste år):** {_fmt(ssb_kpis['fullforte_boliger']['value'] if ssb_kpis.get('fullforte_boliger') else None)}",
            f"- **Folketilvekst (siste år):** {_fmt(ssb_kpis['folketilvekst']['value'] if ssb_kpis.get('folketilvekst') else None, ' personer')}",
            "",
        ]
    )

    if news:
        md_lines.append("## 5. Ukens viktigste nyhetssaker")
        for art in [n for n in news if n.get("category") != "politikk"][:5]:
            md_lines.append(f"- [{art['title']}]({art['url']}) *({art['publisher']})*")
        md_lines.append("")

    if politikk:
        md_lines.append("## 6. Politiske saker fra Bergen kommune")
        for art in politikk[:5]:
            md_lines.append(f"- [{art['title']}]({art['url']})")
        md_lines.append("")

    markdown = "\n".join(md_lines).strip() + "\n"

    # Kompakt ren tekst for Discord / Telegram / e-post
    plain_lines = [
        f"Bergen Boligmonitor – Ukerapport ({date_str})",
        f"Aktive annonser: {_fmt(market['active_listings'])} | Nye (7 d): {_fmt(new_7d)}",
        f"Median leie (hele boliger): {_fmt(market['median_price_whole'], ' kr/mnd')}{delta_str} | {_fmt(market['median_price_per_sqm'], ' kr/m²')}",
        "",
    ]
    if deals["undervalued"]:
        plain_lines.append("Topp 3 lavest kr/m² mot bydelsmedian:")
        for item in deals["undervalued"][:3]:
            plain_lines.append(
                f"- {item['title']} ({item['district']}): {_fmt(item['price_nok'], ' kr')}, {item['discount_pct']}% under snitt\n  {item['url']}"
            )
        plain_lines.append("")
    if news:
        plain_lines.append("Topp 3 bolignyheter i Bergen:")
        for art in [n for n in news if n.get("category") != "politikk"][:3]:
            plain_lines.append(f"- {art['title']} ({art['publisher']})\n  {art['url']}")

    return {
        "date": date_str,
        "markdown": markdown,
        "plain_text": "\n".join(plain_lines).strip(),
    }


def send_weekly_digest(config: MonitorConfig, digest: dict[str, Any]) -> dict[str, Any]:
    """Sender ukerapporten til konfigurerte varslingskanaler (Discord, Telegram, e-post)."""
    text = digest["plain_text"]
    results: dict[str, Any] = {"sent": False, "channels": {}}

    if config.discord_webhook_url:
        try:
            payload = json.dumps({"content": text[:1950]}).encode("utf-8")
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

    if config.telegram_bot_token and config.telegram_chat_id:
        try:
            tg_url = f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
            payload = json.dumps(
                {
                    "chat_id": config.telegram_chat_id,
                    "text": text[:4000],
                    "disable_web_page_preview": True,
                }
            ).encode("utf-8")
            req = urllib.request.Request(tg_url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=15):
                results["channels"]["telegram"] = "ok"
                results["sent"] = True
        except urllib.error.URLError as exc:
            results["channels"]["telegram"] = f"error: {exc}"

    if config.smtp_host and config.email_to:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"Bergen Boligmonitor – Ukerapport ({digest['date']})"
            msg["From"] = config.email_from or config.smtp_user or "bergen-boligmonitor@localhost"
            msg["To"] = config.email_to
            msg.set_content(digest["markdown"])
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
