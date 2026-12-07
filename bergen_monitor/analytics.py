"""Analyse og aggregering for Bergens leiemarked og offentlig boligstatistikk."""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import Database


def _safe_median(values: list[float | int]) -> float | None:
    clean = [v for v in values if v is not None]
    return float(statistics.median(clean)) if clean else None


def _safe_mean(values: list[float | int]) -> float | None:
    clean = [v for v in values if v is not None]
    return float(statistics.mean(clean)) if clean else None


def compute_current_market_metrics(db: Database) -> dict[str, Any]:
    """Beregner nøkkeltall for dagens aktive annonser i Bergen."""
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, source, external_id, title, address, district,
                       price_nok, sqm, price_per_sqm, bedrooms, rooms,
                       property_type, landlord, is_shared, first_seen_at,
                       last_seen_at, price_change_nok
                FROM listings
                WHERE is_active = 1
                """
            ).fetchall()
        ]

    now = datetime.now(timezone.utc)
    cutoff_24h = (now - timedelta(hours=24)).isoformat()

    all_prices = [r["price_nok"] for r in rows if r["price_nok"]]
    non_shared = [r for r in rows if not r["is_shared"]]
    shared = [r for r in rows if r["is_shared"]]

    whole_prices = [r["price_nok"] for r in non_shared if r["price_nok"]]
    shared_prices = [r["price_nok"] for r in shared if r["price_nok"]]
    ppsqm_vals = [r["price_per_sqm"] for r in non_shared if r["price_per_sqm"]]
    sqm_vals = [r["sqm"] for r in non_shared if r["sqm"]]
    new_24h = sum(1 for r in rows if (r["first_seen_at"] or "") >= cutoff_24h)
    price_drops = [r for r in rows if (r["price_change_nok"] or 0) < 0]

    # Per kilde
    by_source: dict[str, dict[str, Any]] = {}
    for src in ("finn", "hybel"):
        src_rows = [r for r in rows if r["source"] == src]
        src_prices = [r["price_nok"] for r in src_rows if r["price_nok"]]
        by_source[src] = {
            "count": len(src_rows),
            "median_price": round(_safe_median(src_prices)) if src_prices else None,
            "avg_price": round(_safe_mean(src_prices)) if src_prices else None,
        }

    # Per bydel (hele boliger ekskl. kollektivrom for rettferdig prissammenligning, + totalantall)
    district_groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        district_groups.setdefault(r["district"], []).append(r)

    by_district: list[dict[str, Any]] = []
    for district, items in district_groups.items():
        whole_items = [i for i in items if not i["is_shared"]]
        d_prices = [i["price_nok"] for i in whole_items if i["price_nok"]]
        d_all_prices = [i["price_nok"] for i in items if i["price_nok"]]
        d_ppsqm = [i["price_per_sqm"] for i in whole_items if i["price_per_sqm"]]
        d_sqm = [i["sqm"] for i in whole_items if i["sqm"]]
        use_prices = d_prices or d_all_prices
        by_district.append(
            {
                "district": district,
                "count": len(items),
                "whole_count": len(whole_items),
                "shared_count": len(items) - len(whole_items),
                "median_price": round(_safe_median(use_prices)) if use_prices else None,
                "avg_price": round(_safe_mean(use_prices)) if use_prices else None,
                "median_price_per_sqm": round(_safe_median(d_ppsqm), 1) if d_ppsqm else None,
                "avg_sqm": round(_safe_mean(d_sqm), 1) if d_sqm else None,
            }
        )
    by_district.sort(key=lambda d: (-d["count"], d["district"]))

    # Prisdistribusjon (bøtter for histogram)
    buckets = [
        ("< 8 000", 0, 7999),
        ("8–11 999", 8000, 11999),
        ("12–14 999", 12000, 14999),
        ("15–17 999", 15000, 17999),
        ("18–20 999", 18000, 20999),
        ("21–24 999", 21000, 24999),
        ("25–29 999", 25000, 29999),
        ("30 000+", 30000, 999999),
    ]
    price_histogram = [
        {
            "label": label,
            "whole_count": sum(1 for p in whole_prices if lo <= p <= hi),
            "shared_count": sum(1 for p in shared_prices if lo <= p <= hi),
        }
        for label, lo, hi in buckets
    ]

    # Per antall soverom (hele boliger)
    bedroom_stats: list[dict[str, Any]] = []
    for label, pred in [
        ("Kollektiv / rom", lambda r: bool(r["is_shared"])),
        ("0 / Hybel", lambda r: not r["is_shared"] and r["bedrooms"] == 0),
        ("1 soverom", lambda r: not r["is_shared"] and r["bedrooms"] == 1),
        ("2 soverom", lambda r: not r["is_shared"] and r["bedrooms"] == 2),
        ("3 soverom", lambda r: not r["is_shared"] and r["bedrooms"] == 3),
        ("4+ soverom", lambda r: not r["is_shared"] and (r["bedrooms"] or 0) >= 4),
    ]:
        matched = [r for r in rows if pred(r)]
        pr = [r["price_nok"] for r in matched if r["price_nok"]]
        sq = [r["sqm"] for r in matched if r["sqm"]]
        if matched:
            bedroom_stats.append(
                {
                    "segment": label,
                    "count": len(matched),
                    "median_price": round(_safe_median(pr)) if pr else None,
                    "avg_price": round(_safe_mean(pr)) if pr else None,
                    "avg_sqm": round(_safe_mean(sq), 1) if sq else None,
                }
            )

    return {
        "active_listings": len(rows),
        "whole_listings": len(non_shared),
        "shared_listings": len(shared),
        "new_last_24h": new_24h,
        "price_drops_count": len(price_drops),
        "median_price_all": round(_safe_median(all_prices)) if all_prices else None,
        "median_price_whole": round(_safe_median(whole_prices)) if whole_prices else None,
        "avg_price_whole": round(_safe_mean(whole_prices)) if whole_prices else None,
        "median_price_shared": round(_safe_median(shared_prices)) if shared_prices else None,
        "median_price_per_sqm": round(_safe_median(ppsqm_vals), 1) if ppsqm_vals else None,
        "avg_sqm_whole": round(_safe_mean(sqm_vals), 1) if sqm_vals else None,
        "by_source": by_source,
        "by_district": by_district,
        "price_histogram": price_histogram,
        "by_segment": bedroom_stats,
    }


def get_daily_history(db: Database, limit: int = 90) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT stat_date, active_listings, new_listings, removed_listings,
                   median_price, avg_price, median_price_per_sqm, avg_sqm, shared_count
            FROM market_daily_stats
            ORDER BY stat_date DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def get_ssb_structured(db: Database) -> dict[str, Any]:
    """Strukturerer lagrede SSB-tall for grafer og nøkkeltall i dashboardet."""
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT table_id, category, metric_code, metric_label,
                       region_code, region_label, dimension_extra, year, value, unit
                FROM ssb_observations
                ORDER BY year ASC
                """
            ).fetchall()
        ]

    # Hjelpefunksjon for å hente årsserie per metric_code
    def series_by_code(code: str, table_id: str | None = None) -> dict[int, float]:
        out: dict[int, float] = {}
        for r in rows:
            if r["metric_code"] == code and (table_id is None or r["table_id"] == table_id):
                if r["value"] is not None:
                    out[int(r["year"])] = float(r["value"])
        return out

    def latest_point(s: dict[int, float]) -> dict[str, Any] | None:
        if not s:
            return None
        yr = max(s.keys())
        prev_yr = yr - 1
        val = s[yr]
        prev = s.get(prev_yr)
        delta = round(val - prev, 1) if prev is not None else None
        return {"year": yr, "value": val, "prev_year": prev_yr if prev is not None else None, "delta": delta}

    kostra_years = sorted(
        {int(r["year"]) for r in rows if r["category"] in ("boligko", "kommunale_boliger", "midlertidig")}
    )
    husbanken_years = sorted({int(r["year"]) for r in rows if r["category"] == "husbanken"})

    def align(years: list[int], code: str, table_id: str | None = None) -> list[float | None]:
        s = series_by_code(code, table_id)
        return [s.get(y) for y in years]

    # Leiemarkedsundersøkelsen 09895 (Bergen kommune per antall rom)
    lmu_years = sorted({int(r["year"]) for r in rows if r["table_id"] == "09895"})
    lmu_monthly: dict[str, list[float | None]] = {}
    lmu_sqm_yearly: dict[str, list[float | None]] = {}
    rom_order = ["1 rom", "2 rom", "3 rom", "4 rom", "5 rom eller flere"]
    for rom in rom_order:
        m_map = {
            int(r["year"]): float(r["value"])
            for r in rows
            if r["table_id"] == "09895" and r["metric_code"] == "Husleie" and r["dimension_extra"] == rom
        }
        s_map = {
            int(r["year"]): float(r["value"])
            for r in rows
            if r["table_id"] == "09895" and r["metric_code"] == "Husleiear" and r["dimension_extra"] == rom
        }
        if m_map:
            lmu_monthly[rom] = [m_map.get(y) for y in lmu_years]
        if s_map:
            lmu_sqm_yearly[rom] = [s_map.get(y) for y in lmu_years]

    # Predikert leie per prissone 09897 (Bergenhus vs øvrige bydeler)
    zone_years = sorted({int(r["year"]) for r in rows if r["table_id"] == "09897"})
    zone_latest_year = max(zone_years) if zone_years else None
    zone_comparison: list[dict[str, Any]] = []
    if zone_latest_year is not None:
        sizes = sorted(
            {r["dimension_extra"] for r in rows if r["table_id"] == "09897" and int(r["year"]) == zone_latest_year}
        )
        for sz in sizes:
            bh = next(
                (
                    r["value"]
                    for r in rows
                    if r["table_id"] == "09897"
                    and r["region_code"] == "03.01"
                    and r["dimension_extra"] == sz
                    and int(r["year"]) == zone_latest_year
                ),
                None,
            )
            ov = next(
                (
                    r["value"]
                    for r in rows
                    if r["table_id"] == "09897"
                    and r["region_code"] == "03.02"
                    and r["dimension_extra"] == sz
                    and int(r["year"]) == zone_latest_year
                ),
                None,
            )
            zone_comparison.append(
                {
                    "size_label": sz,
                    "bergenhus": bh,
                    "ovrige_bydeler": ov,
                    "diff_nok": round(bh - ov) if (bh is not None and ov is not None) else None,
                }
            )

    # Bergenhus vs øvrige tidsserie for 2-roms 50 kvm
    zone_trend_2roms = {
        "years": zone_years,
        "bergenhus_2roms_50": [
            next(
                (
                    r["value"]
                    for r in rows
                    if r["table_id"] == "09897"
                    and r["region_code"] == "03.01"
                    and r["dimension_extra"] == "2-roms 50 kvm"
                    and int(r["year"]) == y
                ),
                None,
            )
            for y in zone_years
        ],
        "ovrige_2roms_50": [
            next(
                (
                    r["value"]
                    for r in rows
                    if r["table_id"] == "09897"
                    and r["region_code"] == "03.02"
                    and r["dimension_extra"] == "2-roms 50 kvm"
                    and int(r["year"]) == y
                ),
                None,
            )
            for y in zone_years
        ],
    }

    latest_kpis = {
        "venteliste_nye": latest_point(series_by_code("KOSnyehustventel0000", "13142")),
        "soknader_totalt": latest_point(series_by_code("KOSantallsoknade0000", "12012")),
        "avslagsprosent": latest_point(series_by_code("KOSandelavslag0000", "12012")),
        "tildelinger": latest_point(series_by_code("KOStildeltbolig0000", "13140")),
        "kommunale_boliger_totalt": latest_point(series_by_code("KOSboligersamlet0000", "12008")),
        "kommunale_boliger_per_1000": latest_point(series_by_code("KOSboligSper10000000", "12008")),
        "midlertidig_botilbud": latest_point(series_by_code("KOStotmidlbo0000", "12015")),
        "midlertidig_over_3mnd": latest_point(series_by_code("KOSmidlbo3m0000", "12015")),
        "midlertidig_med_barn": latest_point(series_by_code("KOSmidlbobarn0000", "12015")),
        "bostotte_husstander": latest_point(series_by_code("KOShustbosthusb0000", "13277")),
        "bostotte_kr_mnd": latest_point(series_by_code("KOSbeloppmbostpr0000", "13277")),
        "startlan_boliger": latest_point(series_by_code("KOSafinansiering0000", "13277")),
        "ssb_leie_2roms": latest_point(
            {
                int(r["year"]): float(r["value"])
                for r in rows
                if r["table_id"] == "09895" and r["metric_code"] == "Husleie" and r["dimension_extra"] == "2 rom"
            }
        ),
    }

    return {
        "latest_kpis": latest_kpis,
        "kostra": {
            "years": kostra_years,
            "venteliste_nye": align(kostra_years, "KOSnyehustventel0000", "13142"),
            "venteliste_psy_rus": align(kostra_years, "KOSventelistepsy0001", "13142"),
            "venteliste_flyktninger": align(kostra_years, "KOSventelistefly0000", "13142"),
            "venteliste_tilrettelagt": align(kostra_years, "KOSventelistetil0000", "13142"),
            "venteliste_andre": align(kostra_years, "KOSventelisteand0000", "13142"),
            "soknader_totalt": align(kostra_years, "KOSantallsoknade0000", "12012"),
            "soknader_nye": align(kostra_years, "KOSnyesoknader0000", "12012"),
            "avslag_antall": align(kostra_years, "KOSantallavslag0000", "12012"),
            "avslag_prosent": align(kostra_years, "KOSandelavslag0000", "12012"),
            "tildelinger_totalt": align(kostra_years, "KOStildeltbolig0000", "13140"),
            "nyinnflyttede": align(kostra_years, "KOSantnyinnflytt0000", "13140"),
            "kommunale_boliger_totalt": align(kostra_years, "KOSboligersamlet0000", "12008"),
            "kommunale_boliger_eide": align(kostra_years, "KOSboligeid0000", "12008"),
            "kommunale_boliger_innleide": align(kostra_years, "KOSboliginnleid0000", "12008"),
            "kommunale_boliger_utleide": align(kostra_years, "KOSboligutleid0000", "12008"),
            "kommunale_boliger_per_1000": align(kostra_years, "KOSboligSper10000000", "12008"),
            "rullestol_prosent": align(kostra_years, "KOSAndeltilgjeng0000", "12008"),
            "midlertidig_totalt": align(kostra_years, "KOStotmidlbo0000", "12015"),
            "midlertidig_over_3mnd": align(kostra_years, "KOSmidlbo3m0000", "12015"),
            "midlertidig_barn": align(kostra_years, "KOSmidlbobarn0000", "12015"),
            "midlertidig_unge": align(kostra_years, "KOSmidlbounge0000", "12015"),
            "natthjem": align(kostra_years, "KOStotnatt0000", "12015"),
        },
        "husbanken": {
            "years": husbanken_years,
            "bostotte_husstander": align(husbanken_years, "KOShustbosthusb0000", "13277"),
            "bostotte_per_1000": align(husbanken_years, "KOShustbosthusbp0000", "13277"),
            "bostotte_kr_mnd": align(husbanken_years, "KOSbeloppmbostpr0000", "13277"),
            "startlan_boliger": align(husbanken_years, "KOSafinansiering0000", "13277"),
            "startlan_belop_1000kr": align(husbanken_years, "KOSbelopstartlan0000", "13277"),
            "startlan_snitt_1000kr": align(husbanken_years, "KOSgjennstartlan0000", "13277"),
        },
        "leiemarkedsundersokelsen": {
            "years": lmu_years,
            "monthly_by_rooms": lmu_monthly,
            "yearly_per_sqm_by_rooms": lmu_sqm_yearly,
            "zone_latest_year": zone_latest_year,
            "zone_comparison": zone_comparison,
            "zone_trend_2roms": zone_trend_2roms,
        },
    }


def query_listings(
    db: Database,
    *,
    active_only: bool = True,
    source: str | None = None,
    district: str | None = None,
    max_price: int | None = None,
    min_price: int | None = None,
    min_bedrooms: int | None = None,
    exclude_shared: bool = False,
    only_new_hours: int | None = None,
    search: str | None = None,
    sort: str = "newest",
    limit: int = 500,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if active_only:
        clauses.append("is_active = 1")
    if source:
        clauses.append("source = ?")
        params.append(source)
    if district:
        clauses.append("district = ?")
        params.append(district)
    if max_price is not None:
        clauses.append("price_nok IS NOT NULL AND price_nok <= ?")
        params.append(max_price)
    if min_price is not None:
        clauses.append("price_nok IS NOT NULL AND price_nok >= ?")
        params.append(min_price)
    if min_bedrooms is not None:
        clauses.append("bedrooms IS NOT NULL AND bedrooms >= ?")
        params.append(min_bedrooms)
    if exclude_shared:
        clauses.append("is_shared = 0")
    if only_new_hours is not None:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=only_new_hours)).isoformat()
        clauses.append("first_seen_at >= ?")
        params.append(cutoff)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(title LIKE ? OR address LIKE ? OR district LIKE ? OR landlord LIKE ?)")
        params.extend([like, like, like, like])

    order_map = {
        "newest": "first_seen_at DESC, id DESC",
        "price_asc": "CASE WHEN price_nok IS NULL THEN 1 ELSE 0 END, price_nok ASC",
        "price_desc": "CASE WHEN price_nok IS NULL THEN 1 ELSE 0 END, price_nok DESC",
        "ppsqm_asc": "CASE WHEN price_per_sqm IS NULL THEN 1 ELSE 0 END, price_per_sqm ASC",
        "sqm_desc": "CASE WHEN sqm IS NULL THEN 1 ELSE 0 END, sqm DESC",
    }
    order_sql = order_map.get(sort, order_map["newest"])
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    sql = f"""
        SELECT id, source, external_id, url, title, address, district,
               price_nok, sqm, price_per_sqm, bedrooms, rooms,
               property_type, landlord, image_url, is_shared,
               first_seen_at, last_seen_at, is_active, price_change_nok, initial_price_nok
        FROM listings
        {where_sql}
        ORDER BY {order_sql}
        LIMIT ?
    """
    params.append(limit)
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_recent_runs(db: Database, limit: int = 10) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, started_at, finished_at, status, finn_count, hybel_count,
                   new_listings, removed_listings, price_changes, ssb_rows, notes
            FROM collection_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def build_dashboard_payload(db: Database) -> dict[str, Any]:
    """Samler hele datagrunnlaget for dashboardet (brukes av både API og statisk HTML)."""
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "market": compute_current_market_metrics(db),
        "daily_history": get_daily_history(db),
        "ssb": get_ssb_structured(db),
        "listings": query_listings(db, active_only=True, limit=600),
        "runs": get_recent_runs(db, limit=10),
    }
