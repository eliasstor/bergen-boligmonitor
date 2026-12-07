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

    # Hjelpefunksjon for å hente årsserie per metric_code (filtrert på Bergen 4601 som standard)
    def series_by_code(
        code: str,
        table_id: str | None = None,
        region_code: str | None = "4601",
    ) -> dict[int, float]:
        out: dict[int, float] = {}
        for r in rows:
            if (
                r["metric_code"] == code
                and (table_id is None or r["table_id"] == table_id)
                and (region_code is None or r["region_code"] == region_code)
            ):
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
        {
            int(r["year"])
            for r in rows
            if r["category"] in ("boligko", "kommunale_boliger", "midlertidig") and r["region_code"] == "4601"
        }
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
        "midlertidig_over_3mnd_pct": latest_point(series_by_code("KOSandmidlbo3m0000", "12015")),
        "midlertidig_under_14d": latest_point(series_by_code("KOSmidlbo14d0000", "12015")),
        "midlertidig_under_14d_pct": latest_point(series_by_code("KOSandmidlbo14d0000", "12015")),
        "midlertidig_med_barn": latest_point(series_by_code("KOSmidlbobarn0000", "12015")),
        "midlertidig_barn_over_3mnd": latest_point(series_by_code("KOSbarn3m0000", "12015")),
        "midlertidig_barn_over_3mnd_pct": latest_point(series_by_code("KOSandbarn3m0000", "12015")),
        "midlertidig_unge": latest_point(series_by_code("KOSmidlbounge0000", "12015")),
        "midlertidig_unge_over_3mnd": latest_point(series_by_code("KOSmidlbounge3m0000", "12015")),
        "midlertidig_unge_over_3mnd_pct": latest_point(series_by_code("KOSandmidlbounge0000", "12015")),
        "natthjem": latest_point(series_by_code("KOStotnatt0000", "12015")),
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
        "igangsatte_boliger": latest_point(series_by_code("Igangsatte", "05940")),
        "fullforte_boliger": latest_point(series_by_code("Fullforte", "05940")),
        "folkemengde": latest_point(series_by_code("Folkemengde", "06913")),
        "folketilvekst": latest_point(series_by_code("Folketilvekst", "06913")),
        "nettoinnflytting": latest_point(series_by_code("Nettoinnflytting", "06913")),
        "median_inntekt_alene": latest_point(series_by_code("InntSkatt_0001", "06944")),
        "median_inntekt_alle": latest_point(series_by_code("InntSkatt_0000", "06944")),
    }

    # Storby-sammenligning for midlertidige botilbud (SSB 12015 + befolkning 06913)
    storby_meta = [
        ("4601", "Bergen"),
        ("0301", "Oslo"),
        ("5001", "Trondheim"),
        ("1103", "Stavanger"),
    ]
    midl_years_all = sorted(
        {int(r["year"]) for r in rows if r["table_id"] == "12015" and r["region_code"] == "4601"}
    )
    midl_latest_year = max(midl_years_all) if midl_years_all else None

    def _latest_pop(reg_code: str) -> float | None:
        s = series_by_code("Folkemengde", "06913", region_code=reg_code)
        return s[max(s.keys())] if s else None

    midlertidig_storby: list[dict[str, Any]] = []
    if midl_latest_year is not None:
        for reg_code, city_name in storby_meta:
            def _v(mcode: str) -> float | None:
                return series_by_code(mcode, "12015", region_code=reg_code).get(midl_latest_year)

            tot = _v("KOStotmidlbo0000")
            pop = _latest_pop(reg_code)
            if tot is None:
                continue
            midlertidig_storby.append(
                {
                    "region_code": reg_code,
                    "city": city_name,
                    "year": midl_latest_year,
                    "population": round(pop) if pop else None,
                    "totalt": round(tot),
                    "per_1000": round((tot / pop) * 1000.0, 2) if pop else None,
                    "over_3mnd": round(_v("KOSmidlbo3m0000")) if _v("KOSmidlbo3m0000") is not None else None,
                    "over_3mnd_pct": _v("KOSandmidlbo3m0000"),
                    "under_14d": round(_v("KOSmidlbo14d0000")) if _v("KOSmidlbo14d0000") is not None else None,
                    "under_14d_pct": _v("KOSandmidlbo14d0000"),
                    "barn": round(_v("KOSmidlbobarn0000")) if _v("KOSmidlbobarn0000") is not None else None,
                    "barn_over_3mnd": round(_v("KOSbarn3m0000")) if _v("KOSbarn3m0000") is not None else None,
                    "barn_over_3mnd_pct": _v("KOSandbarn3m0000"),
                    "unge": round(_v("KOSmidlbounge0000")) if _v("KOSmidlbounge0000") is not None else None,
                    "unge_over_3mnd": round(_v("KOSmidlbounge3m0000")) if _v("KOSmidlbounge3m0000") is not None else None,
                    "natthjem": round(_v("KOStotnatt0000")) if _v("KOStotnatt0000") is not None else None,
                }
            )

    # Nasjonal bostedsløshetsstatistikk (NIBR / OsloMet på oppdrag fra Husbanken, uke 48)
    # Kombinert med live SSB-befolkningstall for nøyaktig per 1 000 innbyggere
    pop_fallbacks = {"4601": 293700, "0301": 724000, "1103": 150000, "5001": 216500}
    homeless_cities_raw = [
        ("4601", "Bergen", 402, 640, 59.2),
        ("0301", "Oslo", 821, 1099, 33.9),
        ("1103", "Stavanger", 104, 185, 77.9),
        ("5001", "Trondheim", 113, 114, 0.9),
    ]
    homeless_storbyer: list[dict[str, Any]] = []
    for reg_code, city_name, y2020, y2025, chg_pct in homeless_cities_raw:
        pop = _latest_pop(reg_code) or pop_fallbacks[reg_code]
        homeless_storbyer.append(
            {
                "region_code": reg_code,
                "city": city_name,
                "count_2020": y2020,
                "count_2025": y2025,
                "change_abs": y2025 - y2020,
                "change_pct": chg_pct,
                "per_1000_2025": round((y2025 / pop) * 1000.0, 2),
                "population": round(pop),
            }
        )
    homeless_storbyer.sort(key=lambda c: -c["per_1000_2025"])

    bergen_homeless_per_1000 = next(
        (c["per_1000_2025"] for c in homeless_storbyer if c["region_code"] == "4601"),
        2.18,
    )
    bostedslose = {
        "source": "By- og regionforskningsinstituttet NIBR (OsloMet) & Husbanken · Kartlegging uke 48 (2025-rapport publisert 2026) + Bergen kommune",
        "latest_year": 2025,
        "bergen_latest": 640,
        "bergen_prev_2020": 402,
        "bergen_change_abs": 238,
        "bergen_change_pct": 59.2,
        "bergen_per_1000": bergen_homeless_per_1000,
        "norway_latest": 4197,
        "norway_prev_2020": 3325,
        "norway_change_pct": 26.2,
        "norway_per_1000": 0.75,
        "norway_children_2025": 499,
        "norway_children_2020": 142,
        "norway_adults_with_children_2025": 244,
        "norway_under_25_pct_2025": 11,
        "norway_men_pct": 70,
        "norway_women_pct": 30,
        "timeline": [
            {"year": 1996, "bergen": 754, "norway": 6200},
            {"year": 2016, "bergen": 486, "norway": 3909},
            {"year": 2020, "bergen": 402, "norway": 3325},
            {"year": 2025, "bergen": 640, "norway": 4197},
        ],
        "storbyer": homeless_storbyer,
        "links": {
            "bergen_kommune_bostedslose": "https://www.bergen.kommune.no/omkommunen/bergen-i-tall/barnevern-sosial-og-mangfold/bostedslose-i-bergen",
            "bergen_kommune_midlertidig": "https://www.bergen.kommune.no/innbyggerhjelpen/bolig-og-sosiale-tjenester/botilbud/midlertidig-botilbud/midlertidig-botilbud",
            "bergen_kommune_akutt": "https://www.bergen.kommune.no/innbyggerhjelpen/bolig-og-sosiale-tjenester/botilbud/akuttovernatting/akuttovernatting-for-bostedslose-rusavhengige",
            "oslomet_nibr": "https://www.oslomet.no/forskning/forskningsnyheter/dobling-barn-bostedslose/",
        },
    }

    # Boligbygging vs. befolkningsvekst (2012–siste år)
    build_years = sorted(
        {
            int(r["year"])
            for r in rows
            if r["table_id"] in ("05940", "06913") and r["region_code"] == "4601" and int(r["year"]) >= 2012
        }
    )
    boligbygging = {
        "years": build_years,
        "igangsatte": align(build_years, "Igangsatte", "05940"),
        "fullforte": align(build_years, "Fullforte", "05940"),
        "studentboliger_fullfort": align(build_years, "Student_Fullforte", "05940"),
        "folkemengde": align(build_years, "Folkemengde", "06913"),
        "folketilvekst": align(build_years, "Folketilvekst", "06913"),
        "nettoinnflytting": align(build_years, "Nettoinnflytting", "06913"),
    }

    # Leie-til-inntekt (årlig leie for 2-roms / median inntekt etter skatt i Bergen)
    inntekt_alene = series_by_code("InntSkatt_0001", "06944")
    inntekt_alle = series_by_code("InntSkatt_0000", "06944")
    leie_2roms = {
        int(r["year"]): float(r["value"])
        for r in rows
        if r["table_id"] == "09895" and r["metric_code"] == "Husleie" and r["dimension_extra"] == "2 rom"
    }
    leie_1roms = {
        int(r["year"]): float(r["value"])
        for r in rows
        if r["table_id"] == "09895" and r["metric_code"] == "Husleie" and r["dimension_extra"] == "1 rom"
    }
    aff_years = sorted(set(inntekt_alene.keys()) & set(leie_2roms.keys()))
    affordability = {
        "years": aff_years,
        "median_inntekt_alene": [inntekt_alene.get(y) for y in aff_years],
        "median_inntekt_alle": [inntekt_alle.get(y) for y in aff_years],
        "rent_2roms_pct_alene": [
            round((leie_2roms[y] * 12 / inntekt_alene[y]) * 100, 1) if inntekt_alene.get(y) else None
            for y in aff_years
        ],
        "rent_1roms_pct_alene": [
            round((leie_1roms[y] * 12 / inntekt_alene[y]) * 100, 1)
            if (inntekt_alene.get(y) and leie_1roms.get(y))
            else None
            for y in aff_years
        ],
        "rent_2roms_pct_alle": [
            round((leie_2roms[y] * 12 / inntekt_alle[y]) * 100, 1) if inntekt_alle.get(y) else None
            for y in aff_years
        ],
        # Referansetall: Lånekassen basisstøtte 2025/2026 (~15 169 kr/mnd fordelt over 11 mnd)
        "student_monthly_grant_nok": 15169,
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
            "midlertidig_over_3mnd_pct": align(kostra_years, "KOSandmidlbo3m0000", "12015"),
            "midlertidig_under_14d": align(kostra_years, "KOSmidlbo14d0000", "12015"),
            "midlertidig_under_14d_pct": align(kostra_years, "KOSandmidlbo14d0000", "12015"),
            "midlertidig_barn": align(kostra_years, "KOSmidlbobarn0000", "12015"),
            "midlertidig_barn_pct": align(kostra_years, "KOSandmidlbobarn0000", "12015"),
            "midlertidig_barn_over_3mnd": align(kostra_years, "KOSbarn3m0000", "12015"),
            "midlertidig_barn_over_3mnd_pct": align(kostra_years, "KOSandbarn3m0000", "12015"),
            "midlertidig_unge": align(kostra_years, "KOSmidlbounge0000", "12015"),
            "midlertidig_unge_pct": align(kostra_years, "KOSandmidlbounge0001", "12015"),
            "midlertidig_unge_over_3mnd": align(kostra_years, "KOSmidlbounge3m0000", "12015"),
            "midlertidig_unge_over_3mnd_pct": align(kostra_years, "KOSandmidlbounge0000", "12015"),
            "natthjem": align(kostra_years, "KOStotnatt0000", "12015"),
        },
        "midlertidig_storby": midlertidig_storby,
        "bostedslose": bostedslose,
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
        "boligbygging": boligbygging,
        "affordability": affordability,
    }


def compute_deals_and_dom(db: Database) -> dict[str, Any]:
    """Beregner liggetid (Days on Market), prisdropp og boliger langt under bydelens kr/m²-median."""
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        all_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, source, url, title, address, district, price_nok, sqm,
                       price_per_sqm, bedrooms, property_type, is_shared,
                       first_seen_at, last_seen_at, is_active, price_change_nok, initial_price_nok
                FROM listings
                """
            ).fetchall()
        ]

    active_days: list[float] = []
    removed_days: list[float] = []
    active_whole: list[dict[str, Any]] = []
    price_drops: list[dict[str, Any]] = []

    for r in all_rows:
        try:
            fs = datetime.fromisoformat(r["first_seen_at"])
            ls = datetime.fromisoformat(r["last_seen_at"])
            if fs.tzinfo is None:
                fs = fs.replace(tzinfo=timezone.utc)
            if ls.tzinfo is None:
                ls = ls.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue

        if r["is_active"]:
            days = max(0.0, (now - fs).total_seconds() / 86400.0)
            active_days.append(days)
            if not r["is_shared"]:
                active_whole.append({**r, "days_listed": round(days, 1)})
            if (r["price_change_nok"] or 0) < 0:
                price_drops.append({**r, "days_listed": round(days, 1)})
        else:
            days = max(0.0, (ls - fs).total_seconds() / 86400.0)
            removed_days.append(days)

    price_drops.sort(key=lambda x: x["price_change_nok"])

    # Beregn bydelsmedian kr/m² for hele boliger (minst 20 m²)
    by_dist_ppsqm: dict[str, list[float]] = {}
    all_ppsqm: list[float] = []
    for r in active_whole:
        if r["price_per_sqm"] and (r["sqm"] or 0) >= 20:
            by_dist_ppsqm.setdefault(r["district"], []).append(float(r["price_per_sqm"]))
            all_ppsqm.append(float(r["price_per_sqm"]))

    global_med_ppsqm = _safe_median(all_ppsqm) or 320.0
    dist_medians = {
        d: (_safe_median(vals) if len(vals) >= 4 else global_med_ppsqm)
        for d, vals in by_dist_ppsqm.items()
    }

    undervalued: list[dict[str, Any]] = []
    for r in active_whole:
        ppsqm = r["price_per_sqm"]
        sqm = r["sqm"] or 0
        price = r["price_nok"] or 0
        if not ppsqm or sqm < 25 or price < 6000:
            continue
        ref = dist_medians.get(r["district"], global_med_ppsqm) or global_med_ppsqm
        if ppsqm < ref * 0.85:
            discount_pct = round((1.0 - (ppsqm / ref)) * 100.0, 1)
            undervalued.append(
                {
                    "id": r["id"],
                    "source": r["source"],
                    "url": r["url"],
                    "title": r["title"],
                    "address": r["address"],
                    "district": r["district"],
                    "price_nok": r["price_nok"],
                    "sqm": r["sqm"],
                    "price_per_sqm": r["price_per_sqm"],
                    "district_median_ppsqm": round(ref, 1),
                    "discount_pct": discount_pct,
                    "bedrooms": r["bedrooms"],
                    "days_listed": r["days_listed"],
                }
            )
    undervalued.sort(key=lambda x: (-x["discount_pct"], x["price_per_sqm"]))

    return {
        "days_on_market": {
            "avg_active_days": round(_safe_mean(active_days), 1) if active_days else 0.0,
            "median_active_days": round(_safe_median(active_days), 1) if active_days else 0.0,
            "avg_removed_days": round(_safe_mean(removed_days), 1) if removed_days else None,
            "median_removed_days": round(_safe_median(removed_days), 1) if removed_days else None,
            "removed_count": len(removed_days),
        },
        "price_drops": price_drops[:20],
        "undervalued": undervalued[:15],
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


def get_news_items(
    db: Database,
    *,
    category: str | None = None,
    search: str | None = None,
    limit: int = 80,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if category:
        clauses.append("category = ?")
        params.append(category)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(title LIKE ? OR publisher LIKE ? OR summary LIKE ?)")
        params.extend([like, like, like])
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT id, url, title, publisher, category, published_at, summary, fetched_at
        FROM news_items
        {where_sql}
        ORDER BY COALESCE(published_at, fetched_at) DESC, id DESC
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
                   new_listings, removed_listings, price_changes, ssb_rows, news_count, notes
            FROM collection_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def build_dashboard_payload(db: Database) -> dict[str, Any]:
    """Samler hele datagrunnlaget for dashboardet (brukes av både API og statisk HTML)."""
    all_news = get_news_items(db, limit=120)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "market": compute_current_market_metrics(db),
        "daily_history": get_daily_history(db),
        "deals": compute_deals_and_dom(db),
        "ssb": get_ssb_structured(db),
        "listings": query_listings(db, active_only=True, limit=600),
        "news": all_news,
        "political_cases": [n for n in all_news if n.get("category") == "politikk"][:25],
        "runs": get_recent_runs(db, limit=10),
    }
