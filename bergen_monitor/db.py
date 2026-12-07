"""SQLite-lagring for leieannonser, prishistorikk, markedsstatistikk og SSB-tall."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,                  -- 'finn' | 'hybel'
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    address TEXT,
    district TEXT NOT NULL,
    price_nok INTEGER,
    sqm INTEGER,
    price_per_sqm REAL,
    bedrooms INTEGER,
    rooms INTEGER,
    property_type TEXT,
    landlord TEXT,
    image_url TEXT,
    is_shared INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    price_change_nok INTEGER NOT NULL DEFAULT 0,
    initial_price_nok INTEGER,
    raw_json TEXT,
    UNIQUE(source, external_id)
);

CREATE INDEX IF NOT EXISTS idx_listings_active ON listings(is_active);
CREATE INDEX IF NOT EXISTS idx_listings_district ON listings(district);
CREATE INDEX IF NOT EXISTS idx_listings_first_seen ON listings(first_seen_at);

CREATE TABLE IF NOT EXISTS listing_price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    observed_date TEXT NOT NULL,           -- YYYY-MM-DD
    price_nok INTEGER,
    UNIQUE(listing_id, observed_date)
);

CREATE TABLE IF NOT EXISTS market_daily_stats (
    stat_date TEXT PRIMARY KEY,            -- YYYY-MM-DD
    active_listings INTEGER NOT NULL,
    new_listings INTEGER NOT NULL,
    removed_listings INTEGER NOT NULL,
    median_price INTEGER,
    avg_price INTEGER,
    median_price_per_sqm REAL,
    avg_sqm REAL,
    shared_count INTEGER NOT NULL DEFAULT 0,
    by_source_json TEXT,
    by_district_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ssb_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_id TEXT NOT NULL,
    category TEXT NOT NULL,                -- 'boligko' | 'kommunale_boliger' | 'midlertidig' | 'husbanken' | 'leiemarked'
    metric_code TEXT NOT NULL,
    metric_label TEXT NOT NULL,
    region_code TEXT NOT NULL,
    region_label TEXT NOT NULL,
    dimension_extra TEXT NOT NULL DEFAULT '',
    year INTEGER NOT NULL,
    value REAL,
    unit TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE(table_id, metric_code, region_code, dimension_extra, year)
);

CREATE INDEX IF NOT EXISTS idx_ssb_category_year ON ssb_observations(category, year);

CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,                  -- 'running' | 'ok' | 'partial' | 'error'
    finn_count INTEGER NOT NULL DEFAULT 0,
    hybel_count INTEGER NOT NULL DEFAULT 0,
    new_listings INTEGER NOT NULL DEFAULT 0,
    removed_listings INTEGER NOT NULL DEFAULT 0,
    price_changes INTEGER NOT NULL DEFAULT 0,
    ssb_rows INTEGER NOT NULL DEFAULT 0,
    news_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS news_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    publisher TEXT NOT NULL,
    category TEXT NOT NULL,                -- 'leiemarked' | 'kommunal_bolig' | 'boligmarked'
    published_at TEXT,
    summary TEXT,
    fetched_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_news_published ON news_items(published_at DESC);
"""


@dataclass
class ScrapedListing:
    source: str
    external_id: str
    url: str
    title: str
    address: str | None
    district: str
    price_nok: int | None
    sqm: int | None
    bedrooms: int | None
    rooms: int | None
    property_type: str | None
    landlord: str | None
    image_url: str | None = None
    is_shared: bool = False
    raw: dict[str, Any] | None = None


@dataclass
class SSBObservation:
    table_id: str
    category: str
    metric_code: str
    metric_label: str
    region_code: str
    region_label: str
    year: int
    value: float | None
    dimension_extra: str = ""
    unit: str = ""


class Database:
    """Enkel og sikker SQLite-abstraksjon."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(collection_runs)").fetchall()}
            if "news_count" not in cols:
                conn.execute("ALTER TABLE collection_runs ADD COLUMN news_count INTEGER NOT NULL DEFAULT 0")

    def start_run(self) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO collection_runs (started_at, status) VALUES (?, 'running')",
                (now,),
            )
            return int(cur.lastrowid)

    def finish_run(
        self,
        run_id: int,
        status: str,
        *,
        finn_count: int = 0,
        hybel_count: int = 0,
        new_listings: int = 0,
        removed_listings: int = 0,
        price_changes: int = 0,
        ssb_rows: int = 0,
        news_count: int = 0,
        notes: str | None = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE collection_runs
                SET finished_at = ?, status = ?, finn_count = ?, hybel_count = ?,
                    new_listings = ?, removed_listings = ?, price_changes = ?,
                    ssb_rows = ?, news_count = ?, notes = ?
                WHERE id = ?
                """,
                (
                    now,
                    status,
                    finn_count,
                    hybel_count,
                    new_listings,
                    removed_listings,
                    price_changes,
                    ssb_rows,
                    news_count,
                    notes,
                    run_id,
                ),
            )

    def upsert_listings_for_source(
        self,
        source: str,
        listings: list[ScrapedListing],
        observed_at: datetime | None = None,
    ) -> dict[str, Any]:
        """Lagrer alle hentede annonser for en kilde og sporer nye, fjernede og prisendringer."""
        now_dt = observed_at or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        today = now_dt.date().isoformat()

        new_items: list[dict[str, Any]] = []
        price_change_items: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        with self.connect() as conn:
            for item in listings:
                seen_ids.add(item.external_id)
                price_per_sqm = (
                    round(item.price_nok / item.sqm, 1)
                    if item.price_nok and item.sqm and item.sqm > 0
                    else None
                )
                existing = conn.execute(
                    "SELECT id, price_nok, initial_price_nok, is_active FROM listings WHERE source = ? AND external_id = ?",
                    (item.source, item.external_id),
                ).fetchone()

                raw_json = json.dumps(item.raw, ensure_ascii=False) if item.raw else None

                if existing is None:
                    cur = conn.execute(
                        """
                        INSERT INTO listings (
                            source, external_id, url, title, address, district,
                            price_nok, sqm, price_per_sqm, bedrooms, rooms,
                            property_type, landlord, image_url, is_shared,
                            first_seen_at, last_seen_at, is_active,
                            price_change_nok, initial_price_nok, raw_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
                        """,
                        (
                            item.source,
                            item.external_id,
                            item.url,
                            item.title,
                            item.address,
                            item.district,
                            item.price_nok,
                            item.sqm,
                            price_per_sqm,
                            item.bedrooms,
                            item.rooms,
                            item.property_type,
                            item.landlord,
                            item.image_url,
                            1 if item.is_shared else 0,
                            now_iso,
                            now_iso,
                            item.price_nok,
                            raw_json,
                        ),
                    )
                    listing_id = int(cur.lastrowid)
                    new_items.append(
                        {
                            "id": listing_id,
                            "source": item.source,
                            "external_id": item.external_id,
                            "url": item.url,
                            "title": item.title,
                            "address": item.address,
                            "district": item.district,
                            "price_nok": item.price_nok,
                            "sqm": item.sqm,
                            "bedrooms": item.bedrooms,
                            "property_type": item.property_type,
                            "is_shared": item.is_shared,
                        }
                    )
                else:
                    listing_id = int(existing["id"])
                    old_price = existing["price_nok"]
                    initial_price = existing["initial_price_nok"] or old_price or item.price_nok
                    price_change = (
                        (item.price_nok - initial_price)
                        if (item.price_nok is not None and initial_price is not None)
                        else 0
                    )
                    if (
                        old_price is not None
                        and item.price_nok is not None
                        and old_price != item.price_nok
                    ):
                        price_change_items.append(
                            {
                                "id": listing_id,
                                "source": item.source,
                                "title": item.title,
                                "url": item.url,
                                "district": item.district,
                                "old_price": old_price,
                                "new_price": item.price_nok,
                                "delta": item.price_nok - old_price,
                            }
                        )
                    conn.execute(
                        """
                        UPDATE listings
                        SET url = ?, title = ?, address = ?, district = ?,
                            price_nok = ?, sqm = ?, price_per_sqm = ?,
                            bedrooms = COALESCE(?, bedrooms),
                            rooms = COALESCE(?, rooms),
                            property_type = COALESCE(?, property_type),
                            landlord = COALESCE(?, landlord),
                            image_url = COALESCE(?, image_url),
                            is_shared = ?,
                            last_seen_at = ?, is_active = 1,
                            price_change_nok = ?, initial_price_nok = ?,
                            raw_json = COALESCE(?, raw_json)
                        WHERE id = ?
                        """,
                        (
                            item.url,
                            item.title,
                            item.address,
                            item.district,
                            item.price_nok,
                            item.sqm,
                            price_per_sqm,
                            item.bedrooms,
                            item.rooms,
                            item.property_type,
                            item.landlord,
                            item.image_url,
                            1 if item.is_shared else 0,
                            now_iso,
                            price_change,
                            initial_price,
                            raw_json,
                            listing_id,
                        ),
                    )

                if item.price_nok is not None:
                    conn.execute(
                        """
                        INSERT INTO listing_price_history (listing_id, observed_date, price_nok)
                        VALUES (?, ?, ?)
                        ON CONFLICT(listing_id, observed_date) DO UPDATE SET price_nok = excluded.price_nok
                        """,
                        (listing_id, today, item.price_nok),
                    )

            # Marker annonser som ikke lenger finnes i dette søket som inaktive
            removed_count = 0
            if seen_ids:
                active_rows = conn.execute(
                    "SELECT id, external_id FROM listings WHERE source = ? AND is_active = 1",
                    (source,),
                ).fetchall()
                missing_ids = [int(r["id"]) for r in active_rows if r["external_id"] not in seen_ids]
                if missing_ids:
                    placeholders = ",".join("?" for _ in missing_ids)
                    conn.execute(
                        f"UPDATE listings SET is_active = 0 WHERE id IN ({placeholders})",
                        missing_ids,
                    )
                    removed_count = len(missing_ids)

        return {
            "total_seen": len(seen_ids),
            "new_items": new_items,
            "removed_count": removed_count,
            "price_changes": price_change_items,
        }

    def upsert_ssb_observations(self, observations: list[SSBObservation]) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO ssb_observations (
                    table_id, category, metric_code, metric_label,
                    region_code, region_label, dimension_extra, year,
                    value, unit, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(table_id, metric_code, region_code, dimension_extra, year)
                DO UPDATE SET
                    metric_label = excluded.metric_label,
                    region_label = excluded.region_label,
                    value = excluded.value,
                    unit = excluded.unit,
                    fetched_at = excluded.fetched_at
                """,
                [
                    (
                        o.table_id,
                        o.category,
                        o.metric_code,
                        o.metric_label,
                        o.region_code,
                        o.region_label,
                        o.dimension_extra,
                        o.year,
                        o.value,
                        o.unit,
                        now_iso,
                    )
                    for o in observations
                ],
            )
        return len(observations)

    def save_daily_market_snapshot(
        self,
        stat_date: str,
        *,
        active_listings: int,
        new_listings: int,
        removed_listings: int,
        median_price: int | None,
        avg_price: int | None,
        median_price_per_sqm: float | None,
        avg_sqm: float | None,
        shared_count: int,
        by_source: dict[str, Any],
        by_district: dict[str, Any],
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO market_daily_stats (
                    stat_date, active_listings, new_listings, removed_listings,
                    median_price, avg_price, median_price_per_sqm, avg_sqm,
                    shared_count, by_source_json, by_district_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(stat_date) DO UPDATE SET
                    active_listings = excluded.active_listings,
                    new_listings = excluded.new_listings,
                    removed_listings = excluded.removed_listings,
                    median_price = excluded.median_price,
                    avg_price = excluded.avg_price,
                    median_price_per_sqm = excluded.median_price_per_sqm,
                    avg_sqm = excluded.avg_sqm,
                    shared_count = excluded.shared_count,
                    by_source_json = excluded.by_source_json,
                    by_district_json = excluded.by_district_json,
                    updated_at = excluded.updated_at
                """,
                (
                    stat_date,
                    active_listings,
                    new_listings,
                    removed_listings,
                    median_price,
                    avg_price,
                    median_price_per_sqm,
                    avg_sqm,
                    shared_count,
                    json.dumps(by_source, ensure_ascii=False),
                    json.dumps(by_district, ensure_ascii=False),
                    now_iso,
                ),
            )

    def upsert_news_items(self, articles: list[Any]) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO news_items (
                    url, title, publisher, category, published_at, summary, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    title = excluded.title,
                    publisher = excluded.publisher,
                    category = excluded.category,
                    published_at = COALESCE(excluded.published_at, news_items.published_at),
                    summary = COALESCE(excluded.summary, news_items.summary),
                    fetched_at = excluded.fetched_at
                """,
                [
                    (
                        a.url,
                        a.title,
                        a.publisher,
                        a.category,
                        a.published_at,
                        a.summary,
                        now_iso,
                    )
                    for a in articles
                ],
            )
        return len(articles)
