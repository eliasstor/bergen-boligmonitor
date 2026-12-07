"""Kjører komplett datainnsamling for leiemarkedet i Bergen og SSB-statistikk."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .analytics import compute_current_market_metrics
from .collectors import (
    collect_bergen_housing_news,
    collect_finn_bergen,
    collect_hybel_bergen,
    collect_ssb_bergen,
)
from .config import MonitorConfig
from .db import Database
from .notifier import send_notifications


def run_collection(
    config: MonitorConfig,
    *,
    include_finn: bool = True,
    include_hybel: bool = True,
    include_ssb: bool = True,
    include_news: bool = True,
    notify: bool = False,
) -> dict[str, Any]:
    """Henter ferske data, oppdaterer SQLite-databasen og lagrer dagens markedsbilde."""
    db = Database(config.db_path)
    run_id = db.start_run()

    finn_count = 0
    hybel_count = 0
    ssb_rows = 0
    news_count = 0
    all_new: list[dict[str, Any]] = []
    all_price_changes: list[dict[str, Any]] = []
    total_removed = 0
    notes: list[str] = []
    had_errors = False

    if include_finn:
        listings, meta = collect_finn_bergen(
            max_pages=config.finn_max_pages,
            delay_sec=config.request_delay_sec,
            user_agent=config.user_agent,
        )
        if meta["errors"]:
            had_errors = True
            notes.extend([f"Finn: {e}" for e in meta["errors"]])
        if listings:
            res = db.upsert_listings_for_source("finn", listings)
            finn_count = res["total_seen"]
            all_new.extend(res["new_items"])
            all_price_changes.extend(res["price_changes"])
            total_removed += res["removed_count"]
        else:
            notes.append("Finn: ingen annonser hentet")

    if include_hybel:
        listings, meta = collect_hybel_bergen(
            max_pages=config.hybel_max_pages,
            delay_sec=config.request_delay_sec,
            user_agent=config.user_agent,
        )
        if meta["errors"]:
            had_errors = True
            notes.extend([f"Hybel: {e}" for e in meta["errors"]])
        if listings:
            res = db.upsert_listings_for_source("hybel", listings)
            hybel_count = res["total_seen"]
            all_new.extend(res["new_items"])
            all_price_changes.extend(res["price_changes"])
            total_removed += res["removed_count"]
        else:
            notes.append("Hybel: ingen annonser hentet")

    if include_ssb:
        ssb_obs, meta = collect_ssb_bergen()
        if meta["errors"]:
            had_errors = True
            notes.extend(meta["errors"])
        if ssb_obs:
            ssb_rows = db.upsert_ssb_observations(ssb_obs)

    if include_news:
        news_articles, meta = collect_bergen_housing_news()
        if meta["errors"]:
            notes.extend([f"Nyheter: {e}" for e in meta["errors"]])
        if news_articles:
            news_count = db.upsert_news_items(news_articles)

    # Lagre dagens markedsstatistikk i market_daily_stats
    market = compute_current_market_metrics(db)
    today = datetime.now(timezone.utc).date().isoformat()
    db.save_daily_market_snapshot(
        today,
        active_listings=market["active_listings"],
        new_listings=len(all_new),
        removed_listings=total_removed,
        median_price=market["median_price_whole"],
        avg_price=market["avg_price_whole"],
        median_price_per_sqm=market["median_price_per_sqm"],
        avg_sqm=market["avg_sqm_whole"],
        shared_count=market["shared_listings"],
        by_source=market["by_source"],
        by_district=market["by_district"],
    )

    status = "partial" if had_errors else "ok"
    if (include_finn or include_hybel) and finn_count == 0 and hybel_count == 0 and ssb_rows == 0:
        status = "error"

    db.finish_run(
        run_id,
        status,
        finn_count=finn_count,
        hybel_count=hybel_count,
        new_listings=len(all_new),
        removed_listings=total_removed,
        price_changes=len(all_price_changes),
        ssb_rows=ssb_rows,
        news_count=news_count,
        notes="; ".join(notes) if notes else None,
    )

    notif_result = None
    if notify:
        notif_result = send_notifications(config, all_new, all_price_changes, market)

    return {
        "run_id": run_id,
        "status": status,
        "finn_count": finn_count,
        "hybel_count": hybel_count,
        "new_listings": len(all_new),
        "removed_listings": total_removed,
        "price_changes": len(all_price_changes),
        "ssb_rows": ssb_rows,
        "news_count": news_count,
        "notes": notes,
        "notifications": notif_result,
        "market": market,
    }
