"""Enhetstester for Bergen Boligmonitor (kjøres med: python3 -m unittest discover -s tests)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bergen_monitor.analytics import build_dashboard_payload, compute_current_market_metrics
from bergen_monitor.collectors.finn import parse_finn_search_html
from bergen_monitor.collectors.hybel import parse_hybel_search_html
from bergen_monitor.collectors.ssb import parse_jsonstat2_flat
from bergen_monitor.config import SearchAlertFilter
from bergen_monitor.db import Database, ScrapedListing, SSBObservation
from bergen_monitor.districts import infer_district
from bergen_monitor.exporter import export_csv, export_json, export_standalone_html
from bergen_monitor.notifier import matches_filter


SAMPLE_FINN_HTML = """
<article class="sf-search-ad">
  <a class="sf-search-ad-link" href="/realestate/lettings/ad.html?finnkode=482464609"></a>
  <img alt="Bilde 1 av annonsen" src="https://images.finncdn.no/item/482464609/1" />
  <span class="text-xs s-text-subtle whitespace-normal">Utleiemegleren Bergen</span>
  <h2 class="sf-realestate-heading">Velutstyrt 3-roms leilighet med balkong</h2>
  <div class="sf-realestate-location"><span>Damsgårdsveien 105, Bergen</span></div>
  <div class="font-bold"><span>65 m²</span><span>22\xa0000\xa0kr</span></div>
  <div><span>Leilighet ∙ 2 soverom</span></div>
</article>
<a href="?location=0.22046&amp;page=1">1</a><a href="?location=0.22046&amp;page=4">4</a>
"""

SAMPLE_HYBEL_HTML = """
<a class="card card-listing card-listing-home" href="/bolig/384692/leilighet-2-roms-helleveien-265-bergen/" id="384692">
  <img class="card-img-top" src="https://example.com/pic.jpg" />
  <h2 class="card-title">Leilighet, 2 roms - 45m<sup>2</sup></h2>
  <p>Helleveien 265, Bergen</p>
  <span class="listing-price text-body">18\xa0900,-</span>
</a>
<a href="?page=2">Neste</a>
"""


class TestBergenBoligmonitor(unittest.TestCase):
    def test_infer_district(self) -> None:
        self.assertEqual(infer_district("Damsgårdsveien 105, Bergen"), "Årstad")
        self.assertEqual(infer_district("Skottegaten 12, 5005 Bergen"), "Bergenhus")
        self.assertEqual(infer_district("Hallheimslien 39A, Olsvik"), "Laksevåg")
        self.assertEqual(infer_district("Nesttunvegen 5, 5221 Nesttun"), "Fana")
        self.assertEqual(infer_district("Sandsliåsen 14, Bergen"), "Ytrebygda")
        self.assertEqual(infer_district("Ulsetåsen 8, 5115 Åsane"), "Åsane")
        self.assertEqual(infer_district("Indre Arna sentrum"), "Arna")
        self.assertEqual(infer_district("Oasen 3, Fyllingsdalen"), "Fyllingsdalen")

    def test_parse_finn_html(self) -> None:
        items, max_page = parse_finn_search_html(SAMPLE_FINN_HTML)
        self.assertEqual(len(items), 1)
        self.assertEqual(max_page, 4)
        ad = items[0]
        self.assertEqual(ad.external_id, "482464609")
        self.assertEqual(ad.price_nok, 22000)
        self.assertEqual(ad.sqm, 65)
        self.assertEqual(ad.bedrooms, 2)
        self.assertEqual(ad.rooms, 3)
        self.assertEqual(ad.district, "Årstad")
        self.assertEqual(ad.landlord, "Utleiemegleren Bergen")
        self.assertFalse(ad.is_shared)

    def test_parse_hybel_html(self) -> None:
        items, max_page = parse_hybel_search_html(SAMPLE_HYBEL_HTML)
        self.assertEqual(len(items), 1)
        self.assertEqual(max_page, 2)
        ad = items[0]
        self.assertEqual(ad.external_id, "384692")
        self.assertEqual(ad.price_nok, 18900)
        self.assertEqual(ad.sqm, 45)
        self.assertEqual(ad.rooms, 2)
        self.assertEqual(ad.district, "Bergenhus")
        self.assertFalse(ad.is_shared)

    def test_parse_jsonstat2(self) -> None:
        sample = {
            "id": ["KOKkommuneregion0000", "ContentsCode", "Tid"],
            "size": [1, 1, 2],
            "dimension": {
                "KOKkommuneregion0000": {"category": {"index": {"4601": 0}, "label": {"4601": "Bergen"}}},
                "ContentsCode": {"category": {"index": {"KOSnyehustventel0000": 0}, "label": {"KOSnyehustventel0000": "Nye husstander på venteliste"}}},
                "Tid": {"category": {"index": {"2024": 0, "2025": 1}, "label": {"2024": "2024", "2025": "2025"}}},
            },
            "value": [337, 163],
        }
        rows = parse_jsonstat2_flat(sample)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["Tid"], "2024")
        self.assertEqual(rows[0]["value"], 337)
        self.assertEqual(rows[1]["value"], 163)

    def test_database_lifecycle_and_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db = Database(tmp_path / "test.db")

            listing1 = ScrapedListing(
                source="finn",
                external_id="1001",
                url="https://www.finn.no/realestate/lettings/ad.html?finnkode=1001",
                title="Fin 2-roms i Sandviken",
                address="Sandviksveien 10, Bergen",
                district="Bergenhus",
                price_nok=16000,
                sqm=48,
                bedrooms=1,
                rooms=2,
                property_type="Leilighet",
                landlord="Privat",
            )
            listing2 = ScrapedListing(
                source="finn",
                external_id="1002",
                url="https://www.finn.no/realestate/lettings/ad.html?finnkode=1002",
                title="Rom i bofellesskap på Kronstad",
                address="Kronstadveien 4, Bergen",
                district="Årstad",
                price_nok=7200,
                sqm=14,
                bedrooms=1,
                rooms=1,
                property_type="Rom i bofellesskap",
                landlord="Privat",
                is_shared=True,
            )

            res1 = db.upsert_listings_for_source("finn", [listing1, listing2])
            self.assertEqual(len(res1["new_items"]), 2)
            self.assertEqual(res1["removed_count"], 0)

            # Prisnedsettelse på listing1, listing2 fjernes
            listing1.price_nok = 15000
            res2 = db.upsert_listings_for_source("finn", [listing1])
            self.assertEqual(len(res2["new_items"]), 0)
            self.assertEqual(res2["removed_count"], 1)
            self.assertEqual(len(res2["price_changes"]), 1)
            self.assertEqual(res2["price_changes"][0]["delta"], -1000)

            db.upsert_ssb_observations(
                [
                    SSBObservation(
                        table_id="13142",
                        category="boligko",
                        metric_code="KOSnyehustventel0000",
                        metric_label="Nye husstander på venteliste",
                        region_code="4601",
                        region_label="Bergen",
                        year=2025,
                        value=163.0,
                        unit="antall",
                    )
                ]
            )

            metrics = compute_current_market_metrics(db)
            self.assertEqual(metrics["active_listings"], 1)
            self.assertEqual(metrics["median_price_whole"], 15000)
            self.assertEqual(metrics["price_drops_count"], 1)

            payload = build_dashboard_payload(db)
            self.assertEqual(payload["ssb"]["latest_kpis"]["venteliste_nye"]["value"], 163.0)

            csv_p = export_csv(db, tmp_path / "out.csv")
            json_p = export_json(db, tmp_path / "out.json")
            html_p = export_standalone_html(db, tmp_path / "dashboard.html")
            self.assertTrue(csv_p.exists() and csv_p.stat().st_size > 20)
            self.assertTrue(json_p.exists() and json_p.stat().st_size > 50)
            self.assertIn("__INITIAL_DATA__", html_p.read_text(encoding="utf-8"))

    def test_alert_filter_matching(self) -> None:
        flt = SearchAlertFilter(
            name="Test",
            max_price=17000,
            min_bedrooms=1,
            districts=["Bergenhus", "Årstad"],
            exclude_shared=True,
        )
        good = {"price_nok": 16500, "bedrooms": 2, "district": "Bergenhus", "is_shared": False, "title": "Fin"}
        too_expensive = {**good, "price_nok": 19500}
        shared = {**good, "is_shared": True}
        self.assertTrue(matches_filter(good, flt))
        self.assertFalse(matches_filter(too_expensive, flt))
        self.assertFalse(matches_filter(shared, flt))

    def test_parse_rss_news_and_store(self) -> None:
        from bergen_monitor.analytics import get_news_items
        from bergen_monitor.collectors.news import parse_rss_xml

        sample_rss = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Rekordh\xc3\xb8ye leiepriser i Bergen - Bergens Tidende</title>
            <link>https://example.com/news/1</link>
            <pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate>
            <source url="https://www.bt.no">Bergens Tidende</source>
          </item>
          <item>
            <title>Flere st\xc3\xa5r i boligk\xc3\xb8 for kommunal bolig i Bergen - NRK</title>
            <link>https://example.com/news/2</link>
            <pubDate>Sun, 06 Dec 2026 10:00:00 GMT</pubDate>
            <source url="https://www.nrk.no">NRK</source>
          </item>
        </channel></rss>"""

        articles = parse_rss_xml(sample_rss, default_publisher="Test", default_category="boligmarked")
        self.assertEqual(len(articles), 2)
        self.assertEqual(articles[0].title, "Rekordhøye leiepriser i Bergen")
        self.assertEqual(articles[0].publisher, "Bergens Tidende")
        self.assertEqual(articles[0].category, "leiemarked")
        self.assertEqual(articles[1].category, "kommunal_bolig")

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "news.db")
            self.assertEqual(db.upsert_news_items(articles), 2)
            stored = get_news_items(db, category="kommunal_bolig")
            self.assertEqual(len(stored), 1)
            self.assertEqual(stored[0]["publisher"], "NRK")

    def test_deals_and_weekly_digest(self) -> None:
        from bergen_monitor.analytics import compute_deals_and_dom
        from bergen_monitor.digest import generate_weekly_digest

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "deals.db")
            items = [
                ScrapedListing("finn", "1", "https://example.com/1", "Bolig 1", "Sandviken", "Bergenhus", 18000, 45, 1, 2, "Leilighet", "Privat"),
                ScrapedListing("finn", "2", "https://example.com/2", "Bolig 2", "Nordnes", "Bergenhus", 19000, 48, 1, 2, "Leilighet", "Privat"),
                ScrapedListing("finn", "3", "https://example.com/3", "Bolig 3", "Sentrum", "Bergenhus", 20000, 50, 2, 3, "Leilighet", "Privat"),
                ScrapedListing("finn", "4", "https://example.com/4", "Kupp i Sandviken", "Sandviken", "Bergenhus", 12000, 60, 2, 3, "Leilighet", "Privat"),
            ]
            db.upsert_listings_for_source("finn", items)
            deals = compute_deals_and_dom(db)
            self.assertGreaterEqual(len(deals["undervalued"]), 1)
            self.assertEqual(deals["undervalued"][0]["title"], "Kupp i Sandviken")

            digest = generate_weekly_digest(db)
            self.assertIn("Bergen Boligmonitor – Ukerapport", digest["markdown"])
            self.assertIn("Kupp i Sandviken", digest["markdown"])


if __name__ == "__main__":
    unittest.main()
