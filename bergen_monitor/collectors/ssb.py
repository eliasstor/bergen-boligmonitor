"""Innsamler for offentlig boligstatistikk fra SSB (KOSTRA og Leiemarkedsundersøkelsen)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from ..db import SSBObservation

SSB_API_BASE = "https://data.ssb.no/api/v0/no/table"

# KOSTRA-tabeller for Bergen kommune (4601 fra 2020, 1201 for 2015–2019)
KOSTRA_QUERIES: list[dict[str, Any]] = [
    {
        "table_id": "13142",
        "category": "boligko",
        "regions": ["4601", "1201"],
        "contents": [
            ("KOSnyehustventel0000", "antall"),
            ("KOSventelistefly0000", "antall"),
            ("KOSventelistepsy0001", "antall"),
            ("KOSventelistetil0000", "antall"),
            ("KOSventelisteand0000", "antall"),
        ],
    },
    {
        "table_id": "12012",
        "category": "boligko",
        "regions": ["4601", "1201"],
        "contents": [
            ("KOSantallsoknade0000", "antall"),
            ("KOSnyesoknader0000", "antall"),
            ("KOSantallavslag0000", "antall"),
            ("KOSandelavslag0000", "prosent"),
            ("KOSandelnyavslag0000", "prosent"),
            ("KOSsoknper10000000", "per 1000 innb."),
        ],
    },
    {
        "table_id": "13140",
        "category": "kommunale_boliger",
        "regions": ["4601", "1201"],
        "contents": [
            ("KOStildeltbolig0000", "antall"),
            ("KOSantnyinnflytt0000", "antall"),
            ("KOSnyinnflyttfly0000", "antall"),
            ("KOSnyinnflyttpsy0001", "antall"),
            ("KOSnyinnflytttil0000", "antall"),
            ("KOSnyinnflyttand0000", "antall"),
        ],
    },
    {
        "table_id": "12008",
        "category": "kommunale_boliger",
        "regions": ["4601", "1201"],
        "contents": [
            ("KOSboligersamlet0000", "antall"),
            ("KOSboligSper10000000", "per 1000 innb."),
            ("KOSboligeid0000", "antall"),
            ("KOSboliginnleid0000", "antall"),
            ("KOSboligutleid0000", "antall"),
            ("KOSAndeltilgjeng0000", "prosent"),
        ],
    },
    {
        "table_id": "12015",
        "category": "midlertidig",
        "regions": ["4601", "1201"],
        "contents": [
            ("KOStotmidlbo0000", "antall"),
            ("KOSmidlbo3m0000", "antall"),
            ("KOSandmidlbo3m0000", "prosent"),
            ("KOSmidlbobarn0000", "antall"),
            ("KOSmidlbounge0000", "antall"),
            ("KOStotnatt0000", "antall"),
        ],
    },
    {
        "table_id": "13277",
        "category": "husbanken",
        "regions": ["4601"],
        "contents": [
            ("KOShustbosthusb0000", "antall"),
            ("KOShustbosthusbp0000", "per 1000 innb."),
            ("KOSbeloppmbostpr0000", "kr/mnd"),
            ("KOSafinansiering0000", "antall"),
            ("KOSbelopstartlan0000", "1000 kr"),
            ("KOSgjennstartlan0000", "1000 kr"),
            ("KOSvanskeligutle0002", "antall"),
        ],
    },
]


def _post_ssb_query(table_id: str, query_payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{SSB_API_BASE}/{table_id}"
    body = json.dumps(query_payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "BergenBoligMonitor/1.0 (offentlig-statistikk)",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_jsonstat2_flat(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Pakker ut et json-stat2-svar fra SSB til flate rader med dimensjonskoder og etiketter."""
    dim_ids: list[str] = data["id"]
    sizes: list[int] = data["size"]
    values: list[float | None] = data["value"]

    dim_keys: list[list[str]] = []
    dim_labels: list[dict[str, str]] = []
    for dim_id in dim_ids:
        cat = data["dimension"][dim_id]["category"]
        idx_map = cat["index"]
        if isinstance(idx_map, dict):
            ordered = sorted(idx_map.keys(), key=lambda k: idx_map[k])
        else:
            ordered = list(idx_map)
        dim_keys.append(ordered)
        dim_labels.append(cat.get("label", {}))

    rows: list[dict[str, Any]] = []
    total = len(values)
    for flat_idx in range(total):
        val = values[flat_idx]
        if val is None:
            continue
        rem = flat_idx
        coords: list[int] = [0] * len(sizes)
        for d in range(len(sizes) - 1, -1, -1):
            coords[d] = rem % sizes[d]
            rem //= sizes[d]
        row: dict[str, Any] = {"value": val}
        for d, dim_id in enumerate(dim_ids):
            code = dim_keys[d][coords[d]]
            row[dim_id] = code
            row[f"{dim_id}_label"] = dim_labels[d].get(code, code)
        rows.append(row)
    return rows


def collect_ssb_bergen(delay_sec: float = 0.35) -> tuple[list[SSBObservation], dict[str, Any]]:
    """Henter alle relevante SSB-tabeller for Bergen (KOSTRA + Leiemarkedsundersøkelsen)."""
    observations: list[SSBObservation] = []
    errors: list[str] = []
    tables_ok: list[str] = []

    # 1. KOSTRA-tabeller (boligkø, kommunale boliger, midlertidig botilbud, Husbanken)
    for spec in KOSTRA_QUERIES:
        table_id = spec["table_id"]
        unit_map = dict(spec["contents"])
        payload = {
            "query": [
                {
                    "code": "KOKkommuneregion0000",
                    "selection": {"filter": "item", "values": spec["regions"]},
                },
                {
                    "code": "ContentsCode",
                    "selection": {"filter": "item", "values": list(unit_map.keys())},
                },
                {"code": "Tid", "selection": {"filter": "all", "values": ["*"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        try:
            data = _post_ssb_query(table_id, payload)
            flat = parse_jsonstat2_flat(data)
            # Slå sammen 1201 (Bergen t.o.m. 2019) og 4601 (Bergen f.o.m. 2020) til samlet Bergen-serie
            for row in flat:
                year = int(row["Tid"])
                raw_region = row["KOKkommuneregion0000"]
                if raw_region == "1201" and year >= 2020:
                    continue
                if raw_region == "4601" and year < 2020:
                    continue
                metric_code = row["ContentsCode"]
                observations.append(
                    SSBObservation(
                        table_id=table_id,
                        category=spec["category"],
                        metric_code=metric_code,
                        metric_label=row["ContentsCode_label"],
                        region_code="4601",
                        region_label="Bergen",
                        year=year,
                        value=float(row["value"]),
                        unit=unit_map.get(metric_code, ""),
                    )
                )
            tables_ok.append(table_id)
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
            errors.append(f"SSB {table_id}: {exc}")
        if delay_sec > 0:
            time.sleep(delay_sec)

    # 2. SSB 09895 — Leiemarkedsundersøkelsen for Bergen kommune (1–5+ rom)
    try:
        payload_09895 = {
            "query": [
                {"code": "Soner2", "selection": {"filter": "item", "values": ["03"]}},
                {"code": "AntRom", "selection": {"filter": "all", "values": ["*"]}},
                {"code": "ContentsCode", "selection": {"filter": "item", "values": ["Husleie", "Husleiear"]}},
                {"code": "Tid", "selection": {"filter": "all", "values": ["*"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("09895", payload_09895)
        for row in parse_jsonstat2_flat(data):
            mc = row["ContentsCode"]
            observations.append(
                SSBObservation(
                    table_id="09895",
                    category="leiemarked",
                    metric_code=mc,
                    metric_label=row["ContentsCode_label"],
                    region_code="03",
                    region_label=row["Soner2_label"],
                    dimension_extra=row["AntRom_label"],
                    year=int(row["Tid"]),
                    value=float(row["value"]),
                    unit="kr/mnd" if mc == "Husleie" else "kr/kvm/år",
                )
            )
        tables_ok.append("09895")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 09895: {exc}")

    if delay_sec > 0:
        time.sleep(delay_sec)

    # 3. SSB 09897 — Predikert månedlig leie: Bergenhus (03.01) vs øvrige bydeler (03.02)
    try:
        payload_09897 = {
            "query": [
                {"code": "Soner2", "selection": {"filter": "item", "values": ["03.01", "03.02"]}},
                {
                    "code": "AntRomBRA",
                    "selection": {
                        "filter": "item",
                        "values": ["1.030", "2.050", "3.070", "4.100"],
                    },
                },
                {"code": "ContentsCode", "selection": {"filter": "item", "values": ["Husleie"]}},
                {"code": "Tid", "selection": {"filter": "all", "values": ["*"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("09897", payload_09897)
        for row in parse_jsonstat2_flat(data):
            observations.append(
                SSBObservation(
                    table_id="09897",
                    category="leiemarked_soner",
                    metric_code="PredikertHusleie",
                    metric_label=row["ContentsCode_label"],
                    region_code=row["Soner2"],
                    region_label=row["Soner2_label"],
                    dimension_extra=row["AntRomBRA_label"],
                    year=int(row["Tid"]),
                    value=float(row["value"]),
                    unit="kr/mnd",
                )
            )
        tables_ok.append("09897")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 09897: {exc}")

    meta = {
        "source": "ssb",
        "tables_ok": tables_ok,
        "count": len(observations),
        "errors": errors,
    }
    return observations, meta
