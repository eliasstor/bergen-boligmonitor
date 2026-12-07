"""Innsamler for leieboliger i Bergen på Finn.no."""

from __future__ import annotations

import html
import re
import time
import urllib.error
import urllib.request
from typing import Any

from ..db import ScrapedListing
from ..districts import infer_district

FINN_BERGEN_BASE_URL = (
    "https://www.finn.no/realestate/lettings/search.html"
    "?location=0.22046&location=1.22046.20220"
)

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def _clean_text(fragment: str) -> str:
    text = _TAG_RE.sub(" ", fragment)
    text = html.unescape(text).replace("\xa0", " ")
    return _SPACE_RE.sub(" ", text).strip()


def _parse_int(text: str | None) -> int | None:
    if not text:
        return None
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else None


def parse_finn_search_html(page_html: str) -> tuple[list[ScrapedListing], int]:
    """Parser annonsekort og maks sidenummer fra en Finn.no-søkeside."""
    listings: list[ScrapedListing] = []
    seen_ids: set[str] = set()

    for match in re.finditer(r"<article\b[^>]*>(.*?)</article>", page_html, re.S | re.I):
        art = match.group(1)

        link_m = re.search(
            r'href="(/realestate/lettings(?:external)?/ad\.html\?finnkode=(\d+)[^"]*)"',
            art,
        )
        if not link_m:
            continue
        rel_url, finnkode = link_m.group(1), link_m.group(2)
        if finnkode in seen_ids:
            continue
        seen_ids.add(finnkode)

        full_url = f"https://www.finn.no{html.unescape(rel_url)}"

        # Tittel
        heading_m = re.search(r"<h2\b[^>]*>(.*?)</h2>", art, re.S | re.I)
        title = _clean_text(heading_m.group(1)) if heading_m else f"Finn-annonse {finnkode}"

        # Adresse / sted
        loc_m = re.search(
            r'class="[^"]*sf-realestate-location[^"]*"[^>]*>(.*?)</div>',
            art,
            re.S | re.I,
        )
        address = _clean_text(loc_m.group(1)) if loc_m else None

        # Areal og månedlig pris (f.eks. <span>65 m²</span><span>22 000 kr</span>)
        sqm: int | None = None
        price_nok: int | None = None
        sqm_m = re.search(r"(\d[\d\s\xa0]*)\s*m(?:²|&sup2;|2)", art, re.I)
        if sqm_m:
            val = _parse_int(sqm_m.group(1))
            if val and 5 <= val <= 1000:
                sqm = val

        price_m = re.search(r"(\d[\d\s\xa0]{2,9})\s*kr\b", html.unescape(art), re.I)
        if price_m:
            val = _parse_int(price_m.group(1))
            if val and 1000 <= val <= 200000:
                price_nok = val

        # Boligtype og soverom (f.eks. "Leilighet ∙ 2 soverom" eller "Rom i bofellesskap")
        property_type: str | None = None
        bedrooms: int | None = None
        rooms: int | None = None
        details_m = re.search(
            r"<span>([^<]*(?:Leilighet|Hybel|Rom i bofellesskap|Enebolig|Tomannsbolig|Rekkehus|Garasje|Annet)[^<]*)</span>",
            art,
            re.I,
        )
        if details_m:
            detail_txt = _clean_text(details_m.group(1))
            parts = [p.strip() for p in re.split(r"[∙•·|]", detail_txt) if p.strip()]
            if parts:
                property_type = parts[0]
            bed_m = re.search(r"(\d+)\s*soverom", detail_txt, re.I)
            if bed_m:
                bedrooms = int(bed_m.group(1))

        # Sjekk også tittel for antall rom (f.eks. "3-roms") eller soverom
        rooms_m = re.search(r"\b(\d+)\s*-?\s*roms\b", title, re.I)
        if rooms_m:
            rooms = int(rooms_m.group(1))
        if bedrooms is None:
            bed_title = re.search(r"\b(\d+)\s*soverom\b", title, re.I)
            if bed_title:
                bedrooms = int(bed_title.group(1))

        # Utleier / megler
        landlord: str | None = None
        landlord_m = re.search(
            r'class="text-xs s-text-subtle whitespace-normal"[^>]*>(.*?)</span>',
            art,
            re.S | re.I,
        )
        if landlord_m:
            landlord = _clean_text(landlord_m.group(1)) or None

        # Bilde
        img_m = re.search(
            r'alt="Bilde 1 av annonsen"[^>]*src="([^"]+)"|src="([^"]+)"[^>]*alt="Bilde 1 av annonsen"',
            art,
            re.I,
        )
        image_url = (img_m.group(1) or img_m.group(2)) if img_m else None

        combined_lower = f"{property_type or ''} {title}".lower()
        is_shared = any(
            kw in combined_lower
            for kw in ("bofellesskap", "kollektiv", "rom i leilig", "rom i hus", "rom til leie")
        )

        # Hopp over rene parkeringsplasser/garasjer hvis de sniker seg inn
        if property_type and "garasje" in property_type.lower():
            continue

        district = infer_district(address, title)
        listings.append(
            ScrapedListing(
                source="finn",
                external_id=finnkode,
                url=full_url,
                title=title,
                address=address,
                district=district,
                price_nok=price_nok,
                sqm=sqm,
                bedrooms=bedrooms,
                rooms=rooms,
                property_type=property_type or ("Rom i bofellesskap" if is_shared else "Leilighet"),
                landlord=landlord,
                image_url=image_url,
                is_shared=is_shared,
                raw={"finnkode": finnkode, "property_type": property_type, "landlord": landlord},
            )
        )

    page_nums = [int(p) for p in re.findall(r"[?&]page=(\d+)", html.unescape(page_html))]
    max_page_seen = max(page_nums) if page_nums else 1
    return listings, max_page_seen


def collect_finn_bergen(
    *,
    max_pages: int = 8,
    delay_sec: float = 0.8,
    user_agent: str = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36",
) -> tuple[list[ScrapedListing], dict[str, Any]]:
    """Henter aktive utleieannonser i Bergen fra Finn.no over flere sider."""
    all_listings: dict[str, ScrapedListing] = {}
    pages_fetched = 0
    errors: list[str] = []
    detected_last_page = max_pages

    for page in range(1, max_pages + 1):
        if page > detected_last_page:
            break
        url = FINN_BERGEN_BASE_URL if page == 1 else f"{FINN_BERGEN_BASE_URL}&page={page}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "nb-NO,nb;q=0.9,en;q=0.8",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError) as exc:
            errors.append(f"Side {page}: {exc}")
            break

        pages_fetched += 1
        page_items, max_page_seen = parse_finn_search_html(body)
        if page == 1:
            detected_last_page = min(max_pages, max_page_seen)
        else:
            detected_last_page = min(max_pages, max(detected_last_page, max_page_seen))

        new_on_page = 0
        for item in page_items:
            if item.external_id not in all_listings:
                all_listings[item.external_id] = item
                new_on_page += 1

        if not page_items or new_on_page == 0:
            break

        if page < detected_last_page and delay_sec > 0:
            time.sleep(delay_sec)

    meta = {
        "source": "finn",
        "pages_fetched": pages_fetched,
        "count": len(all_listings),
        "errors": errors,
    }
    return list(all_listings.values()), meta
