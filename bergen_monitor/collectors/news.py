"""Innsamler for relevante nyhetssaker om Bergens leiemarked og kommunale boligtjenester (RSS)."""

from __future__ import annotations

import html
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")

HOUSING_KEYWORDS = (
    "leiemarked",
    "leiebolig",
    "leiepris",
    "husleie",
    "utleie",
    "boligkø",
    "kommunal bolig",
    "kommunale bolig",
    "bostøtte",
    "midlertidig botilbud",
    "boligpris",
    "boligmarked",
    "studentbolig",
    "hybel",
    "startlån",
    "husbanken",
    "boligbygging",
    "utleier",
    "leietaker",
    "bostedsløs",
    "hospits",
    "akuttovernatting",
    "natthjem",
)


@dataclass
class NewsArticle:
    url: str
    title: str
    publisher: str
    category: str  # 'leiemarked' | 'kommunal_bolig' | 'boligmarked'
    published_at: str | None
    summary: str | None = None


def _clean_text(text: str | None) -> str:
    if not text:
        return ""
    stripped = _TAG_RE.sub(" ", html.unescape(text)).replace("\xa0", " ")
    return _SPACE_RE.sub(" ", stripped).strip()


def _parse_pubdate(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def _categorize(title: str, default_category: str) -> str:
    if default_category == "politikk":
        return "politikk"
    lower = title.lower()
    if any(kw in lower for kw in ("kommunal", "boligkø", "bostøtte", "midlertidig", "startlån", "husbanken", "vanskeligstilte", "småhus", "natthjem", "bostedsløs", "hospits", "akuttovernatting")):
        return "kommunal_bolig"
    if any(kw in lower for kw in ("leiemarked", "leiebolig", "leiepris", "husleie", "utleie", "hybel", "leietaker", "studentbolig")):
        return "leiemarked"
    return default_category


def parse_rss_xml(
    xml_bytes: bytes,
    *,
    default_publisher: str,
    default_category: str,
    require_keyword_match: bool = False,
) -> list[NewsArticle]:
    """Parser en RSS 2.0-feed til NewsArticle-objekter."""
    root = ET.fromstring(xml_bytes)
    articles: list[NewsArticle] = []

    for item in root.findall(".//item"):
        raw_title = _clean_text(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        if not raw_title or not link:
            continue

        source_el = item.find("source")
        publisher = _clean_text(source_el.text) if source_el is not None and source_el.text else default_publisher

        # Google News legger ofte til " - Mediehus" på slutten av tittelen
        title = raw_title
        if publisher and title.endswith(f" - {publisher}"):
            title = title[: -(len(publisher) + 3)].strip()

        raw_desc = _clean_text(item.findtext("description"))
        # Google News description er ofte bare en kopi av tittelen + kildenavn
        summary = None
        if raw_desc and len(raw_desc) > len(title) + 25 and publisher.lower() != raw_desc.lower():
            summary = raw_desc[:260].rstrip() + ("…" if len(raw_desc) > 260 else "")

        if require_keyword_match:
            haystack = f"{title} {summary or ''}".lower()
            if not any(kw in haystack for kw in HOUSING_KEYWORDS):
                continue

        published_at = _parse_pubdate(item.findtext("pubDate"))
        category = _categorize(title, default_category)

        articles.append(
            NewsArticle(
                url=link,
                title=title,
                publisher=publisher or default_publisher,
                category=category,
                published_at=published_at,
                summary=summary,
            )
        )
    return articles


def _google_news_rss(query: str) -> str:
    return (
        "https://news.google.com/rss/search"
        f"?q={urllib.parse.quote(query)}&hl=no&gl=NO&ceid=NO:no"
    )


def collect_bergen_housing_news(
    *,
    delay_sec: float = 0.3,
    user_agent: str = "BergenBoligMonitor/1.0 (nyhetsfeed)",
    max_items: int = 80,
) -> tuple[list[NewsArticle], dict[str, Any]]:
    """Henter relevante nyheter om leiemarked, boligkø og kommunale boliger i Bergen."""
    sources: list[dict[str, Any]] = [
        {
            "name": "Google News (leiemarked Bergen)",
            "url": _google_news_rss('Bergen (leiemarked OR leiebolig OR husleie OR leiepriser OR studentbolig)'),
            "publisher": "Nyheter",
            "category": "leiemarked",
            "filter_kw": False,
        },
        {
            "name": "Google News (kommunal bolig & kø Bergen)",
            "url": _google_news_rss('"Bergen kommune" ("kommunal bolig" OR boligkø OR bostøtte OR "midlertidig botilbud" OR startlån)'),
            "publisher": "Nyheter",
            "category": "kommunal_bolig",
            "filter_kw": False,
        },
        {
            "name": "Google News (boligmarked Bergen)",
            "url": _google_news_rss('Bergen (boligmarked OR boligbygging OR "boligpriser Bergen")'),
            "publisher": "Nyheter",
            "category": "boligmarked",
            "filter_kw": False,
        },
        {
            "name": "Bergen kommune (politiske saker & bolig)",
            "url": _google_news_rss('site:bergen.kommune.no (byrådet OR bystyret OR "kommunale boliger" OR "kommunal bolig" OR boligprosjekt OR reguleringsplan OR boligpolitikk)'),
            "publisher": "Bergen kommune",
            "category": "politikk",
            "filter_kw": False,
        },
        {
            "name": "NRK Vestland",
            "url": "https://www.nrk.no/vestland/siste.rss",
            "publisher": "NRK Vestland",
            "category": "boligmarked",
            "filter_kw": True,
        },
        {
            "name": "Bergens Tidende",
            "url": "https://www.bt.no/rss",
            "publisher": "Bergens Tidende",
            "category": "boligmarked",
            "filter_kw": True,
        },
    ]

    by_key: dict[str, NewsArticle] = {}
    errors: list[str] = []
    sources_ok: list[str] = []

    for src in sources:
        req = urllib.request.Request(src["url"], headers={"User-Agent": user_agent})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_bytes = resp.read()
            parsed = parse_rss_xml(
                xml_bytes,
                default_publisher=src["publisher"],
                default_category=src["category"],
                require_keyword_match=src["filter_kw"],
            )
            for art in parsed:
                norm_key = re.sub(r"\W+", "", art.title.lower())[:72]
                if norm_key not in by_key:
                    by_key[norm_key] = art
            sources_ok.append(src["name"])
        except (urllib.error.URLError, TimeoutError, ET.ParseError) as exc:
            errors.append(f"{src['name']}: {exc}")
        if delay_sec > 0:
            time.sleep(delay_sec)

    articles = sorted(
        by_key.values(),
        key=lambda a: a.published_at or "",
        reverse=True,
    )[: max(max_items, 110)]

    meta = {
        "source": "news",
        "sources_ok": sources_ok,
        "count": len(articles),
        "errors": errors,
    }
    return articles, meta
