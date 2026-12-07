"""FastAPI-applikasjon for Bergen Boligmonitor web-dashboard og API."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from ..analytics import build_dashboard_payload, get_news_items, query_listings
from ..config import MonitorConfig
from ..db import Database
from ..exporter import listings_to_csv_string
from ..pipeline import run_collection

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(config: MonitorConfig | None = None) -> FastAPI:
    cfg = config or MonitorConfig.load()
    db = Database(cfg.db_path)
    collect_lock = threading.Lock()

    app = FastAPI(
        title="Bergen Boligmonitor",
        description="Overvåking av Bergens leiemarked samt offentlige SSB-tall på boligkø og kommunale boligtjenester.",
        version="1.0.0",
    )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))

    @app.get("/api/dashboard")
    def api_dashboard() -> dict[str, Any]:
        return build_dashboard_payload(db)

    @app.get("/api/listings")
    def api_listings(
        source: str | None = Query(default=None),
        district: str | None = Query(default=None),
        max_price: int | None = Query(default=None),
        min_price: int | None = Query(default=None),
        min_bedrooms: int | None = Query(default=None),
        exclude_shared: bool = Query(default=False),
        only_new_hours: int | None = Query(default=None),
        search: str | None = Query(default=None),
        sort: str = Query(default="newest"),
        limit: int = Query(default=500, le=2000),
    ) -> dict[str, Any]:
        items = query_listings(
            db,
            active_only=True,
            source=source or None,
            district=district or None,
            max_price=max_price,
            min_price=min_price,
            min_bedrooms=min_bedrooms,
            exclude_shared=exclude_shared,
            only_new_hours=only_new_hours,
            search=search or None,
            sort=sort,
            limit=limit,
        )
        return {"count": len(items), "listings": items}

    @app.get("/api/news")
    def api_news(
        category: str | None = Query(default=None),
        search: str | None = Query(default=None),
        limit: int = Query(default=80, le=200),
    ) -> dict[str, Any]:
        items = get_news_items(db, category=category or None, search=search or None, limit=limit)
        return {"count": len(items), "news": items}

    @app.post("/api/collect")
    def api_collect(
        include_ssb: bool = Query(default=True),
        notify: bool = Query(default=False),
    ) -> JSONResponse:
        if not collect_lock.acquire(blocking=False):
            return JSONResponse(
                status_code=409,
                content={"error": "En oppdatering kjører allerede. Vent litt og prøv igjen."},
            )
        try:
            result = run_collection(cfg, include_ssb=include_ssb, notify=notify)
            return JSONResponse(content=result)
        finally:
            collect_lock.release()

    @app.get("/api/export/csv")
    def api_export_csv() -> PlainTextResponse:
        items = query_listings(db, active_only=True, limit=5000)
        csv_text = listings_to_csv_string(items)
        return PlainTextResponse(
            content="\ufeff" + csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="bergen_leiemarked.csv"'},
        )

    @app.get("/api/export/json")
    def api_export_json() -> JSONResponse:
        return JSONResponse(
            content=build_dashboard_payload(db),
            headers={"Content-Disposition": 'attachment; filename="bergen_boligmonitor.json"'},
        )

    return app


app = create_app()
