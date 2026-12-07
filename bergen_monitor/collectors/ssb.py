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
            ("KOSmidlbo14d0000", "antall"),
            ("KOSandmidlbo14d0000", "prosent"),
            ("KOSmidlbobarn0000", "antall"),
            ("KOSandmidlbobarn0000", "prosent"),
            ("KOSbarn3m0000", "antall"),
            ("KOSandbarn3m0000", "prosent"),
            ("KOSmidlbounge0000", "antall"),
            ("KOSandmidlbounge0001", "prosent"),
            ("KOSmidlbounge3m0000", "antall"),
            ("KOSandmidlbounge0000", "prosent"),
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

    if delay_sec > 0:
        time.sleep(delay_sec)

    # 4. SSB 05940 — Boligbygging i Bergen (igangsatte og fullførte boliger, 2012–siste år)
    try:
        payload_05940 = {
            "query": [
                {"code": "Region", "selection": {"filter": "item", "values": ["4601", "1201"]}},
                {"code": "Byggeareal", "selection": {"filter": "all", "values": ["*"]}},
                {"code": "ContentsCode", "selection": {"filter": "item", "values": ["Igangsatte", "Fullforte"]}},
                {"code": "Tid", "selection": {"filter": "top", "values": ["15"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("05940", payload_05940)
        totals: dict[tuple[str, int], float] = {}
        student_totals: dict[tuple[str, int], float] = {}
        for row in parse_jsonstat2_flat(data):
            yr = int(row["Tid"])
            reg = row["Region"]
            if (reg == "1201" and yr >= 2020) or (reg == "4601" and yr < 2020):
                continue
            mc = row["ContentsCode"]
            val = float(row["value"])
            totals[(mc, yr)] = totals.get((mc, yr), 0.0) + val
            if row["Byggeareal"] == "152":
                student_totals[(mc, yr)] = student_totals.get((mc, yr), 0.0) + val

        for (mc, yr), val in sorted(totals.items()):
            label = "Igangsatte boliger" if mc == "Igangsatte" else "Fullførte boliger"
            observations.append(
                SSBObservation(
                    table_id="05940",
                    category="boligbygging",
                    metric_code=mc,
                    metric_label=label,
                    region_code="4601",
                    region_label="Bergen",
                    year=yr,
                    value=val,
                    unit="boliger",
                )
            )
        for (mc, yr), val in sorted(student_totals.items()):
            observations.append(
                SSBObservation(
                    table_id="05940",
                    category="boligbygging",
                    metric_code=f"Student_{mc}",
                    metric_label=f"Studentboliger ({mc.lower()})",
                    region_code="4601",
                    region_label="Bergen",
                    year=yr,
                    value=val,
                    unit="boliger",
                )
            )
        tables_ok.append("05940")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 05940: {exc}")

    if delay_sec > 0:
        time.sleep(delay_sec)

    # 5. SSB 06913 — Befolkning, folketilvekst og nettoinnflytting i Bergen
    try:
        payload_06913 = {
            "query": [
                {"code": "Region", "selection": {"filter": "item", "values": ["4601", "1201"]}},
                {
                    "code": "ContentsCode",
                    "selection": {"filter": "item", "values": ["Folkemengde", "Folketilvekst", "Nettoinnflytting"]},
                },
                {"code": "Tid", "selection": {"filter": "top", "values": ["16"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("06913", payload_06913)
        for row in parse_jsonstat2_flat(data):
            yr = int(row["Tid"])
            reg = row["Region"]
            if (reg == "1201" and yr >= 2020) or (reg == "4601" and yr < 2020):
                continue
            observations.append(
                SSBObservation(
                    table_id="06913",
                    category="befolkning",
                    metric_code=row["ContentsCode"],
                    metric_label=row["ContentsCode_label"],
                    region_code="4601",
                    region_label="Bergen",
                    year=yr,
                    value=float(row["value"]),
                    unit="personer",
                )
            )
        tables_ok.append("06913")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 06913: {exc}")

    if delay_sec > 0:
        time.sleep(delay_sec)

    # 6. SSB 06944 — Median husholdningsinntekt etter skatt i Bergen (Alle og Aleneboende)
    try:
        payload_06944 = {
            "query": [
                {"code": "Region", "selection": {"filter": "item", "values": ["4601", "1201"]}},
                {"code": "HusholdType", "selection": {"filter": "item", "values": ["0000", "0001"]}},
                {"code": "ContentsCode", "selection": {"filter": "item", "values": ["InntSkatt"]}},
                {"code": "Tid", "selection": {"filter": "top", "values": ["15"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("06944", payload_06944)
        for row in parse_jsonstat2_flat(data):
            yr = int(row["Tid"])
            reg = row["Region"]
            if (reg == "1201" and yr >= 2020) or (reg == "4601" and yr < 2020):
                continue
            htype = row["HusholdType"]
            observations.append(
                SSBObservation(
                    table_id="06944",
                    category="inntekt",
                    metric_code=f"InntSkatt_{htype}",
                    metric_label=f"Median inntekt etter skatt ({row['HusholdType_label']})",
                    region_code="4601",
                    region_label="Bergen",
                    dimension_extra=row["HusholdType_label"],
                    year=yr,
                    value=float(row["value"]),
                    unit="kr/år",
                )
            )
        tables_ok.append("06944")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 06944: {exc}")

    if delay_sec > 0:
        time.sleep(delay_sec)

    # 7. SSB 12015 & 06913 — Storby-sammenligning for midlertidige botilbud (Oslo, Trondheim, Stavanger)
    storby_labels = {"0301": "Oslo", "5001": "Trondheim", "1103": "Stavanger"}
    storby_codes = list(storby_labels.keys())
    storby_12015_units = {
        "KOStotmidlbo0000": "antall",
        "KOSmidlbo3m0000": "antall",
        "KOSandmidlbo3m0000": "prosent",
        "KOSmidlbo14d0000": "antall",
        "KOSandmidlbo14d0000": "prosent",
        "KOSmidlbobarn0000": "antall",
        "KOSbarn3m0000": "antall",
        "KOSandbarn3m0000": "prosent",
        "KOSmidlbounge0000": "antall",
        "KOSmidlbounge3m0000": "antall",
        "KOStotnatt0000": "antall",
    }
    try:
        payload_storby_12015 = {
            "query": [
                {"code": "KOKkommuneregion0000", "selection": {"filter": "item", "values": storby_codes}},
                {"code": "ContentsCode", "selection": {"filter": "item", "values": list(storby_12015_units.keys())}},
                {"code": "Tid", "selection": {"filter": "top", "values": ["3"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("12015", payload_storby_12015)
        for row in parse_jsonstat2_flat(data):
            reg = row["KOKkommuneregion0000"]
            mc = row["ContentsCode"]
            observations.append(
                SSBObservation(
                    table_id="12015",
                    category="midlertidig_storby",
                    metric_code=mc,
                    metric_label=row["ContentsCode_label"],
                    region_code=reg,
                    region_label=storby_labels.get(reg, row["KOKkommuneregion0000_label"]),
                    year=int(row["Tid"]),
                    value=float(row["value"]),
                    unit=storby_12015_units.get(mc, ""),
                )
            )
        tables_ok.append("12015_storby")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 12015 storby: {exc}")

    if delay_sec > 0:
        time.sleep(delay_sec)

    try:
        payload_storby_pop = {
            "query": [
                {"code": "Region", "selection": {"filter": "item", "values": storby_codes}},
                {"code": "ContentsCode", "selection": {"filter": "item", "values": ["Folkemengde"]}},
                {"code": "Tid", "selection": {"filter": "top", "values": ["3"]}},
            ],
            "response": {"format": "json-stat2"},
        }
        data = _post_ssb_query("06913", payload_storby_pop)
        for row in parse_jsonstat2_flat(data):
            reg = row["Region"]
            observations.append(
                SSBObservation(
                    table_id="06913",
                    category="befolkning_storby",
                    metric_code="Folkemengde",
                    metric_label=row["ContentsCode_label"],
                    region_code=reg,
                    region_label=storby_labels.get(reg, row["Region_label"]),
                    year=int(row["Tid"]),
                    value=float(row["value"]),
                    unit="personer",
                )
            )
        tables_ok.append("06913_storby")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        errors.append(f"SSB 06913 storby: {exc}")

    meta = {
        "source": "ssb",
        "tables_ok": tables_ok,
        "count": len(observations),
        "errors": errors,
    }
    return observations, meta
