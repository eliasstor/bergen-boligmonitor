"""Eksport til CSV, JSON og frittstående interaktiv HTML-rapport."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from .analytics import build_dashboard_payload, query_listings
from .db import Database

STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"


def listings_to_csv_string(listings: list[dict[str, Any]]) -> str:
    columns = [
        "source",
        "external_id",
        "title",
        "address",
        "district",
        "price_nok",
        "sqm",
        "price_per_sqm",
        "bedrooms",
        "rooms",
        "property_type",
        "landlord",
        "is_shared",
        "first_seen_at",
        "last_seen_at",
        "price_change_nok",
        "url",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in listings:
        writer.writerow(row)
    return buf.getvalue()


def export_csv(db: Database, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    listings = query_listings(db, active_only=True, limit=5000)
    output_path.write_text(listings_to_csv_string(listings), encoding="utf-8-sig")
    return output_path


def export_json(db: Database, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_dashboard_payload(db)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def export_standalone_html(db: Database, output_path: Path) -> Path:
    """Bygger en helt selvstendig HTML-fil med innebygde data, CSS og JS (krever ingen server)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_dashboard_payload(db)

    html_tpl = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css_code = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
    js_code = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

    slim_payload = dict(payload)
    slim_payload["listings"] = [
        {k: v for k, v in item.items() if k != "image_url"}
        for item in payload.get("listings", [])
    ]
    safe_json = json.dumps(slim_payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    data_script = f"<script>window.__INITIAL_DATA__ = {safe_json}; window.__STATIC_MODE__ = true;</script>"

    bundled = html_tpl.replace(
        '<link rel="stylesheet" href="/static/styles.css" />',
        f"<style>\n{css_code}\n</style>",
    ).replace(
        '<script src="/static/app.js"></script>',
        f"{data_script}\n<script>\n{js_code}\n</script>",
    )
    output_path.write_text(bundled, encoding="utf-8")
    return output_path
