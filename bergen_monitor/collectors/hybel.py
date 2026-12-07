"""Innsamler for leieboliger i Bergen på Hybel.no."""

from __future__ import annotations

import html
import re
import time
import urllib.error
import urllib.request
from typing import Any

from ..db import ScrapedListing
from ..districts import infer_district

HYBEL_BERGEN_URL = "https://hybel.no/bolig-til-leie/Bergen/"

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


def parse_hybel_search_html(page_html: str) -> tuple[list[ScrapedListing], int]:
    """Parser annonsekort og paginering fra Hybel.no."""
    listings: list[ScrapedListing] = []
    seen_ids: set[str] = set()

    card_pattern = re.compile(
        r'<a\s+class="card card-listing[^"]*"[^>]*href="(/bolig/(\d+)/[^"]*)"[^>]*>(.*?)</a>',
        re.S | re.I,
    )
    for match in card_pattern.finditer(page_html):
        rel_url, ext_id, inner = match.group(1), match.group(2), match.group(3)
        if ext_id in seen_ids:
            continue
        seen_ids.add(ext_id)

        full_url = f"https://hybel.no{html.unescape(rel_url)}"

        title_m = re.search(r'<h2\s+class="card-title"[^>]*>(.*?)</h2>', inner, re.S | re.I)
        title = _clean_text(title_m.group(1)) if title_m else f"Hybel-annonse {ext_id}"

        addr_m = re.search(r"<p[^>]*>(.*?)</p>", inner, re.S | re.I)
        address = _clean_text(addr_m.group(1)) if addr_m else None

        price_m = re.search(r'class="listing-price[^"]*"[^>]*>(.*?)</span>', inner, re.S | re.I)
        price_nok = _parse_int(_clean_text(price_m.group(1))) if price_m else None
        if price_nok and not (1000 <= price_nok <= 200000):
            price_nok = None

        img_m = re.search(r'<img[^>]*class="card-img-top"[^>]*src="([^"]+)"', inner, re.I)
        image_url = html.unescape(img_m.group(1)) if img_m else None

        sqm: int | None = None
        sqm_m = re.search(r"(\d+)\s*m\s*(?:2|²)", title, re.I)
        if sqm_m:
            val = int(sqm_m.group(1))
            if 5 <= val <= 1000:
                sqm = val

        rooms: int | None = None
        rooms_m = re.search(r"(\d+)\s*-?\s*roms", title, re.I)
        if rooms_m:
            rooms = int(rooms_m.group(1))

        bedrooms: int | None = None
        if rooms is not None and rooms >= 2 and "bofellesskap" not in title.lower():
            bedrooms = rooms - 1

        lower = title.lower()
        is_shared = any(kw in lower for kw in ("bofellesskap", "kollektiv", "rom i "))
        if is_shared:
            property_type = "Rom i bofellesskap"
        elif "hybel" in lower:
            property_type = "Hybel"
        elif "enebolig" in lower:
            property_type = "Enebolig"
        elif "rekkehus" in lower:
            property_type = "Rekkehus"
        else:
            property_type = "Leilighet"

        district = infer_district(address, title)
        listings.append(
            ScrapedListing(
                source="hybel",
                external_id=ext_id,
                url=full_url,
                title=title,
                address=address,
                district=district,
                price_nok=price_nok,
                sqm=sqm,
                bedrooms=bedrooms,
                rooms=rooms,
                property_type=property_type,
                landlord="Hybel.no",
                image_url=image_url,
                is_shared=is_shared,
                raw={"hybel_id": ext_id},
            )
        )

    page_nums = [int(p) for p in re.findall(r"[?&]page=(\d+)", html.unescape(page_html))]
    max_page_seen = max(page_nums) if page_nums else 1
    return listings, max_page_seen


def collect_hybel_bergen(
    *,
    max_pages: int = 5,
    delay_sec: float = 0.8,
    user_agent: str = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36",
) -> tuple[list[ScrapedListing], dict[str, Any]]:
    """Henter aktive leieboliger i Bergen fra Hybel.no."""
    all_listings: dict[str, ScrapedListing] = {}
    pages_fetched = 0
    errors: list[str] = []
    detected_last_page = max_pages

    for page in range(1, max_pages + 1):
        if page > detected_last_page:
            break
        url = HYBEL_BERGEN_URL if page == 1 else f"{HYBEL_BERGEN_URL}?page={page}"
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
        page_items, max_page_seen = parse_hybel_search_html(body)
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
        "source": "hybel",
        "pages_fetched": pages_fetched,
        "count": len(all_listings),
        "errors": errors,
    }
    return list(all_listings.values()), meta
